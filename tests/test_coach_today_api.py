"""Coach, brique 3: session-of-the-day API (log, choice, feedback, profile); weather and Garmin mocked."""

from datetime import date, timedelta

import pytest

from server import db as dbmod
from server.coach import daily, importer, store, weather

from .test_coach_api import add_runs, race

RAIN = {"available": True, "temp_c": 9, "feels_c": 7, "rain_mmh": 6, "gust_kmh": 20, "code": 63, "text": "pluie",
        "thunder": False, "ice": False, "alert": False, "night": False}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    calls = []
    monkeypatch.setattr(weather, "current", lambda lat, lon, client=None: calls.append((lat, lon)) or RAIN)
    monkeypatch.setattr(daily, "sleep_hours", lambda uid, day: 7.5)
    return calls


def test_profile_keeps_only_an_approximate_position(client):
    p = client.put("/api/coach/profile", json={"home_trainer": True, "lat": 50.4567, "lon": 4.8712}).json()
    assert p["home_trainer"] and (p["lat"], p["lon"]) == (50.5, 4.9)
    assert client.put("/api/coach/profile", json={"lat": 120}).status_code == 422


def test_today_without_history(client, offline):
    t = client.get("/api/coach/today").json()
    assert t["reco"] is None and t["defaults"]["form"] == 3 and t["defaults"]["minutes"] > 0
    r = client.post("/api/coach/today", json={"minutes": 45}).json()
    assert r["main"] and r["text"] and r["level"] in ("vert", "orange", "rouge")
    assert offline == []  # no position: no weather call
    assert any("ajoute ta position approximative" in n for n in r["weather"])


def test_log_never_holds_the_position(client, offline):
    add_runs()
    client.put("/api/coach/profile", json={"lat": 50.45, "lon": 4.87})
    r = client.post("/api/coach/today", json={"minutes": 60, "form": 4}).json()
    assert offline == [(50.5, 4.9)] and r["conditions"]["text"] == "pluie"
    with dbmod.db() as conn:
        row = conn.execute("SELECT * FROM coach_recos").fetchone()
    blob = " ".join(str(v) for v in dict(row).values())
    assert "50.5" not in blob and "4.9" not in blob and row["rules_version"] == "v1"


def test_proposal_replaced_until_chosen_then_autre(client):
    add_runs()
    a = client.post("/api/coach/today", json={"minutes": 60}).json()
    b = client.post("/api/coach/today", json={"minutes": 40}).json()
    assert a["id"] == b["id"] and b["inputs"]["minutes"] == 40
    c = client.post(f"/api/coach/today/{b['id']}/choice", json={"choice": "autre"}).json()
    assert c["id"] != b["id"]
    cats = {x["categorie"] for x in (b["main"], b["alternative"]) if x and x["categorie"] != "repos"}
    assert c["main"]["categorie"] not in cats
    assert client.get("/api/coach/today").json()["reco"]["id"] == c["id"]
    assert client.post("/api/coach/today/999/choice", json={"choice": "main"}).status_code == 404
    assert client.post(f"/api/coach/today/{c['id']}/choice", json={"choice": "x"}).status_code == 422


def test_sick_is_rest(client):
    r = client.post("/api/coach/today", json={"minutes": 60, "sick": True}).json()
    assert r["main"]["type"] == "repos" and r["alternative"] is None


def test_feedback_sets_the_activity_rpe(client):
    add_runs()
    r = client.post("/api/coach/today", json={"minutes": 60, "form": 4}).json()
    client.post(f"/api/coach/today/{r['id']}/choice", json={"choice": "main"})
    sport = r["main"]["sport"]
    assert client.get("/api/coach/today").json()["feedback_due"] is None  # no activity yet
    strava = {"TrailRun": "trail", "Ride": "mtb"}
    kind = next((k for k, v in strava.items() if v == sport), "WeightTraining")
    with dbmod.db() as conn:
        store.upsert(conn, 1, importer.from_strava({
            "id": 500, "sport_type": "MountainBikeRide" if sport == "mtb" else kind,
            "start_date_local": f"{date.today()}T18:00:00Z", "moving_time": 3600, "distance": 9000,
            "total_elevation_gain": 100}))
    due = client.get("/api/coach/today").json()["feedback_due"]
    assert sport in ("trail", "mtb")
    assert due and due["id"] == r["id"]
    res = client.post(f"/api/coach/today/{r['id']}/feedback", json={"rpe": 8, "pain_zone": "genou"}).json()
    assert res["feedback_due"] is None
    with dbmod.db() as conn:
        assert conn.execute("SELECT rpe FROM activities WHERE id = ?", (due["activity"]["id"],)).fetchone()[0] == 8
    assert client.get("/api/coach/today").json()["defaults"]["pain_zone"] == "genou"
    j = client.get("/api/coach/journal").json()
    assert j["followed"] == 1 and j["rpe_gap"] is not None


def test_plan_session_of_the_day(client):
    add_runs()
    client.post("/api/coach/events", json=race())
    client.get("/api/coach/plan")
    r = client.post("/api/coach/today", json={"minutes": 240, "form": 5, "home_trainer": True}).json()
    assert r["main"] and r["inputs"]["phase"]


def test_parse_free_text(client, monkeypatch):
    import server.app as appmod

    async def fake_chat(message, schema):
        assert "50." not in message["content"]  # only the sentence
        return {"minutes": 60, "form": None, "sick": False, "alarm": False, "pain_zone": "genou",
                "pain_strong": False, "legs_heavy": True, "home_trainer": None}
    monkeypatch.setattr(appmod, "_chat", fake_chat)
    p = client.post("/api/coach/today/parse", json={"text": "1 h, jambes lourdes, un peu mal au genou"}).json()
    assert p == {"minutes": 60, "form": 2, "sick": False, "alarm": False, "pain_zone": "genou",
                 "pain_strong": False, "home_trainer": None}


def test_coach_off_changes_no_goal(client):
    before = client.get("/api/me").json() if client.get("/api/me").status_code == 200 else None
    client.post("/api/coach/today", json={"minutes": 60})
    after = client.get("/api/me").json() if before is not None else None
    assert before == after
