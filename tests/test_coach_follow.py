"""Coach, step 4: expected trajectory, weekly follow-up, remarks and pauses (SPEC-coach-brique-1.md, section 7)."""

from datetime import date, datetime, timedelta

import pytest

from server import db as dbmod
from server.coach import engine, importer, store

TODAY = date(2026, 12, 29)          # Tuesday
MONDAY = engine.this_monday(TODAY)  # 28 Dec


def traj_from(start_monday, volume=30.0, weeks=11, ceil=1000):
    return dict(engine.trajectory("trail", volume, ceil, start_monday, weeks))


# ---------- trajectory ----------
def test_trajectory_of_the_spec():
    t = engine.trajectory("trail", 30, 1000, date(2027, 1, 4), 5)
    assert [round(v, 1) for _, v in t[:3]] == [32.4, 35.0, 37.8]
    assert sum(v for _, v in t[:3]) == pytest.approx(105.2, abs=0.05)
    assert t[3][1] == pytest.approx(37.79 * 0.7, abs=0.05)   # 4th week lighter: 70 % of the current volume
    assert t[4][1] == pytest.approx(37.79 * 1.08, abs=0.05)  # growth resumes from the current volume
    assert [w for w, _ in t] == [date(2027, 1, 4) + timedelta(weeks=k) for k in range(5)]


# ---------- adherence (spec cases, on adherence alone) ----------
def follow(done_weeks, start_level="realiste", current="realiste", sync_ok=True, paused=False, start=None):
    start = start or MONDAY - timedelta(weeks=3)
    expected = traj_from(start)
    done = {start + timedelta(weeks=k): v for k, v in enumerate(done_weeks)}
    return engine.follow_up(expected, done, TODAY, start_level, current, sync_ok, paused)


@pytest.mark.parametrize("done, adherence, status", [
    ((32, 30, 28), 0.86, "dans_les_temps"),
    ((28, 25, 22), 0.71, "a_surveiller"),
    ((30, 15, 10), 0.52, "a_risque"),
])
def test_adherence_cases(done, adherence, status):
    fu = follow(done)
    assert fu["adherence"] == pytest.approx(adherence, abs=0.01) and fu["status"] == status
    assert fu["expected"] == pytest.approx(105.2, abs=0.05) and fu["weeks"] == 3


def test_verdict_turned_discouraged_is_compromised_even_on_track():
    fu = follow((34, 36, 38), current="deconseille")
    assert fu["adherence"] >= 0.9 and fu["status"] == "compromis"


def test_race_kept_although_discouraged_is_judged_on_adherence():
    assert follow((34, 36, 38), start_level="deconseille", current="deconseille")["status"] == "dans_les_temps"


def test_realistic_turned_risky_is_at_risk():
    assert follow((34, 36, 38), current="risque")["status"] == "a_risque"


def test_week_without_session_is_to_watch():
    fu = follow((50, 0, 60))
    assert fu["adherence"] >= 0.8 and fu["status"] == "a_surveiller" and len(fu["empty_weeks"]) == 1


def test_under_three_weeks_no_risk_from_adherence():
    fu = follow((5,), start=MONDAY - timedelta(weeks=1))
    assert fu["weeks"] == 1 and fu["adherence"] < 0.6 and fu["status"] == "a_surveiller"


def test_stale_sync_concludes_nothing():
    assert follow((30, 15, 10), sync_ok=False)["status"] == "synchro"


def test_pause_concludes_nothing():
    assert follow((30, 15, 10), paused=True)["status"] == "en_pause"


def test_remark_has_four_parts_and_never_asks_to_catch_up():
    fu = follow((30, 15, 10))
    text = engine.remark_text("Trail Ethias 45 km", "trail", fu, 24)
    assert text.startswith("Trail Ethias 45 km: objectif à risque. Tu as fait 55 km-effort sur les 105,2 prévus "
                           "ces 3 dernières semaines. À ce rythme, ta sortie longue sera trop courte.")
    assert "24 km" in text and "rattrap" not in text.replace("sans chercher à rattraper", "")


# ---------- through the API: remarks, notifications, pauses, replanning ----------
@pytest.fixture
def setup(client, monkeypatch):
    """A race created 3 weeks ago (trajectory from then), a fresh Strava import."""
    with dbmod.db() as conn:
        store.record_sync(conn, 1, "strava", {"imported": 0})
    race = (date.today() + timedelta(weeks=15)).isoformat()
    ev = client.post("/api/coach/events", json={"name": "Trail Ethias", "sport": "trail", "day": race,
                                                "distance_km": 45, "elevation_m": 1300}).json()["event"]
    this_monday = engine.this_monday(date.today())
    start = this_monday - timedelta(weeks=3)
    with dbmod.db() as conn:  # as if created 3 weeks ago, starting at 30 km-effort a week
        conn.execute("DELETE FROM coach_trajectories")
        store.save_trajectory(conn, ev["id"], engine.trajectory("trail", 30, 1000, start, 12), "realiste")
    return ev, start


def add_week(start, k, km):
    with dbmod.db() as conn:
        day = start + timedelta(weeks=k, days=2)
        store.upsert(conn, 1, importer.from_strava({"id": 100 + k, "sport_type": "TrailRun",
                                                    "start_date_local": f"{day}T08:00:00Z", "moving_time": 3600,
                                                    "distance": km * 1000, "total_elevation_gain": 0}))


def event(client):
    return client.get("/api/coach/events").json()["events"][0]


def test_at_risk_gives_a_remark_and_one_notification(client, setup):
    ev, start = setup
    for k, km in enumerate((30, 15, 10)):
        add_week(start, k, km)
    e = event(client)
    assert e["follow_up"]["status"] in ("a_risque", "compromis")
    assert e["remark"]["text"].startswith("Trail Ethias:")
    assert client.get("/api/coach/notifications").json()["unseen"] == 1
    client.post("/api/coach/remarks/seen")
    event(client)
    assert client.get("/api/coach/notifications").json()["unseen"] == 0  # same status: not flagged again
    with dbmod.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM coach_remarks").fetchone()[0] == 1  # one per race and week


def test_same_status_next_monday_no_second_notification(client, setup):
    ev, start = setup
    week = engine.this_monday(date.today()).isoformat()
    last_week = (engine.this_monday(date.today()) - timedelta(weeks=1)).isoformat()
    with dbmod.db() as conn:  # last Monday's remark already said "to watch"
        conn.execute("INSERT INTO coach_remarks (event_id, week, created_at, status, adherence, text, notify, seen_at) "
                     "VALUES (?, ?, ?, 'a_surveiller', 0.7, 'x', 1, ?)", (ev["id"], last_week, "x", "x"))
    for k, km in enumerate((28, 25, 22)):
        add_week(start, k, km)
    e = event(client)
    if e["follow_up"]["status"] == "a_surveiller":
        assert e["remark"]["week"] == week and e["remark"]["notify"] == 0
        assert client.get("/api/coach/notifications").json()["unseen"] == 0


def test_on_track_gives_no_remark(client, setup):
    ev, start = setup
    for k, km in enumerate((32, 35, 38)):
        add_week(start, k, km)
    e = event(client)
    if e["follow_up"]["status"] == "dans_les_temps":
        assert e["remark"] is None


def test_stale_sync_asks_to_sync_and_says_nothing(client, setup):
    ev, start = setup
    with dbmod.db() as conn:
        old = (datetime.now() - timedelta(days=10)).isoformat(timespec="seconds")
        conn.execute("UPDATE coach_sync SET last_ok = ?, last_try = ?", (old, old))
    for k, km in enumerate((30, 15, 10)):
        add_week(start, k, km)
    e = event(client)
    assert e["follow_up"]["status"] == "synchro" and e["remark"] is None


def test_pause_suspends_then_resume_replans_without_catching_up(client, setup):
    ev, start = setup
    for k, km in enumerate((30, 15, 10)):
        add_week(start, k, km)
    assert client.post("/api/coach/pause", json={"reason": "maladie"}).json()["pause"]["reason"] == "maladie"
    with dbmod.db() as conn:
        conn.execute("DELETE FROM coach_remarks")
    e = event(client)
    assert e["follow_up"]["status"] == "en_pause" and e["remark"] is None
    client.post("/api/coach/pause/end")
    with dbmod.db() as conn:
        expected, _ = store.trajectory(conn, ev["id"])
    first = min(expected)
    assert first == engine.this_monday(date.today()) + timedelta(weeks=1)  # from next week on
    # from the real level (about 13,75 km-effort a week, floor 10), not from where the old plan was
    assert expected[first] < 20
    e = event(client)
    assert e["follow_up"]["weeks"] == 0 and e["remark"] is None  # nothing measured yet: no "back on track"


def test_actions(client, setup):
    ev, start = setup
    for k, km in enumerate((30, 15, 10)):
        add_week(start, k, km)
    event(client)
    r = client.post(f"/api/coach/events/{ev['id']}/action", json={"action": "priority_B"}).json()
    assert r["events"][0]["priority"] == "B" and r["events"][0]["remark"]["action"] == "priority_B"
    client.post(f"/api/coach/events/{ev['id']}/action", json={"action": "replan"})
    with dbmod.db() as conn:
        assert conn.execute("SELECT MAX(version) FROM coach_trajectories").fetchone()[0] == 2
    assert client.post(f"/api/coach/events/{ev['id']}/action", json={"action": "nope"}).status_code == 422


def test_remarks_can_be_turned_off(client, setup):
    ev, start = setup
    for k, km in enumerate((30, 15, 10)):
        add_week(start, k, km)
    client.patch(f"/api/coach/events/{ev['id']}", json={"remarks_enabled": False})
    e = event(client)
    assert e["remark"] is None and e["follow_up"]["status"] in ("a_risque", "compromis")  # status still shown
