"""Coach, step 2: Strava activities -> `activities`, idempotent import, duplicates between sources.
Strava is simulated (httpx.MockTransport): nothing leaves the machine."""

from datetime import date, datetime

import httpx
import pytest

from server import db as dbmod
from server import energy
from server.coach import importer, routes, store

TODAY = date(2026, 12, 29)  # a Tuesday


def strava(id, sport_type="Run", start="2026-12-20T09:00:00Z", moving=3600, **extra):
    """A summary as GET /athlete/activities returns it (fields checked on a real answer)."""
    return {"id": id, "name": f"Activité {id}", "sport_type": sport_type, "type": sport_type,
            "start_date_local": start, "moving_time": moving, "elapsed_time": moving + 120,
            "distance": 10000.0, "total_elevation_gain": 250.0, "has_heartrate": False, "trainer": False, **extra}


def client_for(pages: list[list[dict]], calls: list | None = None):
    def handler(request):
        if calls is not None:
            calls.append(dict(request.url.params))
        page = int(request.url.params["page"])
        return httpx.Response(200, json=pages[page - 1] if page <= len(pages) else [])
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def strava_user(conn_user, monkeypatch):
    user, set_user = conn_user
    set_user(strava_refresh="r", strava_access="a", strava_expires=9999999999)
    monkeypatch.setattr(energy, "_strava_access_token", lambda u: "token")
    return user


def rows():
    with dbmod.db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM activities ORDER BY source_id").fetchall()]


# ---------- conversion ----------
@pytest.mark.parametrize("sport_type, fam", [
    ("Run", "trail"), ("TrailRun", "trail"), ("VirtualRun", "trail"),
    ("Ride", "mtb"), ("MountainBikeRide", "mtb"), ("GravelRide", "mtb"), ("VirtualRide", "mtb"),
    ("EBikeRide", "autre"), ("Hike", "autre"), ("WeightTraining", "autre"), ("Workout", "autre"), ("", "autre"),
])
def test_sport_families(sport_type, fam):
    assert importer.family(sport_type) == fam


def test_from_strava_fields():
    a = importer.from_strava(strava(7, "VirtualRide", has_heartrate=True, average_heartrate=141.5,
                                    average_watts=182.0, device_watts=True))
    assert a == {"source": "strava", "source_id": "7", "name": "Activité 7", "sport_type": "VirtualRide",
                 "sport": "mtb", "start": "2026-12-20T09:00:00", "duration_s": 3600, "distance_m": 10000.0,
                 "elevation_m": 250.0, "hr_avg": 141.5, "power_avg": 182.0, "indoor": True}


def test_estimated_power_and_hidden_heart_rate_are_ignored():
    a = importer.from_strava(strava(8, "Ride", average_watts=150.0, device_watts=False, average_heartrate=130.0))
    assert a["power_avg"] is None and a["hr_avg"] is None


def test_trainer_is_indoor():
    assert importer.from_strava(strava(9, "Ride", trainer=True))["indoor"] is True


@pytest.mark.parametrize("bad", [{"id": 1}, strava(2, moving=0) | {"elapsed_time": 0}, strava(3, start="hier")])
def test_unreadable_activity(bad):
    with pytest.raises(ValueError):
        importer.from_strava(bad)


def test_window_is_twelve_full_weeks_plus_this_one():
    assert importer.window_start(TODAY) == date(2026, 10, 5)  # a Monday, 12 weeks before this week's
    assert importer.window_start(date(2026, 12, 28)) == date(2026, 10, 5)


# ---------- import ----------
def test_import_paginates_and_counts(strava_user):
    page1 = [strava(i, start=f"2026-11-{1 + i % 28:02d}T08:00:00Z") for i in range(importer.PAGE)]
    page2 = [strava(1000, "Ride"), {"id": 1001}]  # the second one can't be read
    calls = []
    result = routes.import_strava(strava_user(), TODAY, client_for([page1, page2], calls))
    assert [c["page"] for c in calls] == ["1", "2"]
    assert calls[0]["after"] == str(int(datetime(2026, 10, 5).astimezone().timestamp()))
    assert result == {"imported": 201, "updated": 0, "duplicates": 0, "errors": 1, "since": "2026-10-05"}
    assert len(rows()) == 201


def test_reimport_adds_nothing_and_keeps_rpe(strava_user):
    page = [strava(1), strava(2, "Ride")]
    routes.import_strava(strava_user(), TODAY, client_for([page]))
    with dbmod.db() as conn:
        conn.execute("UPDATE activities SET rpe = 6 WHERE source_id = '1'")
    page[0]["name"] = "Renommée"
    result = routes.import_strava(strava_user(), TODAY, client_for([page]))
    assert result["imported"] == 0 and result["updated"] == 2
    r = rows()
    assert len(r) == 2 and r[0]["name"] == "Renommée" and r[0]["rpe"] == 6


def test_import_records_sync(strava_user):
    routes.import_strava(strava_user(), TODAY, client_for([[strava(1)]]))
    with dbmod.db() as conn:
        s = store.sync_status(conn, 1)["strava"]
    assert s["last_ok"] and s["last_error"] is None and s["result"]["imported"] == 1


def test_api_import_needs_strava(client, conn_user):
    assert client.post("/api/coach/import").status_code == 400


def test_api_import_strava_down(client, strava_user, monkeypatch):
    def down(*a, **k):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(importer, "fetch_strava", down)
    assert client.post("/api/coach/import").status_code == 502
    s = client.get("/api/coach/activities").json()["sync"]["strava"]
    assert s["last_error"] and s["last_ok"] is None


def test_api_activities(client, strava_user, monkeypatch):
    monkeypatch.setattr(importer, "fetch_strava", lambda *a, **k: [
        strava(1, start=f"{date.today().isoformat()}T07:00:00Z")])
    assert client.post("/api/coach/import").json()["imported"] == 1
    data = client.get("/api/coach/activities").json()
    assert data["strava_connected"] and [a["source_id"] for a in data["activities"]] == ["1"]


# ---------- duplicates between sources ----------
def act(id, source, start, duration=3600, sport="mtb", hr=None, power=None):
    return {"id": id, "source": source, "sport": sport, "start": start, "duration_s": duration,
            "hr_avg": hr, "power_avg": power}


def test_same_ride_from_two_sources_counts_once():
    a = act(1, "strava", "2026-12-20T09:00:00", hr=140)
    b = act(2, "garmin", "2026-12-20T09:03:00", 3500, power=190)
    assert importer.duplicates([a, b]) == {1: 2}  # the copy with power is kept


@pytest.mark.parametrize("other", [
    act(2, "garmin", "2026-12-20T09:06:00"),                   # starts 6 min apart
    act(2, "garmin", "2026-12-20T09:01:00", 3000),             # durations 17 % apart
    act(2, "garmin", "2026-12-20T09:01:00", sport="trail"),    # another sport
    act(2, "strava", "2026-12-20T09:01:00"),                   # same source: two real sessions
])
def test_not_duplicates(other):
    assert importer.duplicates([act(1, "strava", "2026-12-20T09:00:00"), other]) == {}


def test_equal_richness_keeps_the_first():
    assert importer.duplicates([act(1, "strava", "2026-12-20T09:00:00"),
                                act(2, "garmin", "2026-12-20T09:02:00")]) == {2: 1}


def test_duplicates_are_marked_in_the_database(strava_user):
    routes.import_strava(strava_user(), TODAY, client_for([[strava(1, "Ride", has_heartrate=True, average_heartrate=135)]]))
    with dbmod.db() as conn:
        store.upsert(conn, 1, {**importer.from_strava(strava(99, "Ride", start="2026-12-20T09:02:00Z", moving=3500)),
                               "source": "garmin"})
        assert store.mark_duplicates(conn, 1, "2026-10-05") == 1
    r = {x["source"]: x for x in rows()}
    assert r["garmin"]["duplicate_of"] == r["strava"]["id"] and r["strava"]["duplicate_of"] is None
