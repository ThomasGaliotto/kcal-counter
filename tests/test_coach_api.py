"""Coach API: level, availability, races with their verdict (historized)."""

from datetime import date, timedelta

from server import db as dbmod
from server.coach import importer, store


def add_runs(weeks=12, km=12.0):
    monday = date.today() - timedelta(days=date.today().weekday())
    with dbmod.db() as conn:
        for w in range(1, weeks + 1):
            day = monday - timedelta(weeks=w) + timedelta(days=5)
            store.upsert(conn, 1, importer.from_strava({
                "id": w, "sport_type": "TrailRun", "start_date_local": f"{day}T08:00:00Z", "moving_time": 5400,
                "distance": km * 1000, "total_elevation_gain": 400}))


def race(**extra):
    return {"name": "Trail Ethias", "sport": "trail", "day": (date.today() + timedelta(weeks=15)).isoformat(),
            "distance_km": 45, "elevation_m": 1300, "priority": "A", **extra}


def test_level_without_history(client):
    lv = client.get("/api/coach/level").json()["level"]
    assert lv["trail"]["confidence"] == "basse" and lv["mtb"]["weekly_volume"] == 0


def test_level_with_history(client):
    add_runs()
    t = client.get("/api/coach/level").json()["level"]["trail"]
    assert t["weekly_volume"] == 16 and t["long_outing"] == 16 and t["confidence"] == "haute"


def test_create_race_gives_a_verdict_and_keeps_history(client):
    add_runs()
    ev = client.post("/api/coach/events", json=race()).json()["event"]
    assert ev["verdict"]["level"] in ("realiste", "risque", "deconseille") and ev["verdict"]["reasons"]
    assert any("Disponibilités non renseignées" in r for r in ev["verdict"]["reasons"])
    client.put("/api/coach/availability", json={"trail": 4, "mtb": None})
    after = client.get("/api/coach/events").json()["events"][0]["verdict"]
    assert after["ceiling"] == round(4 * (16 / 1.5), 1)  # 4 h × km-effort per hour measured on the history
    client.get("/api/coach/events")  # nothing new: no new verdict row
    with dbmod.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM coach_verdicts").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM coach_bilans").fetchone()[0] == 2  # trail and mtb, once


def test_past_race_refused(client):
    r = client.post("/api/coach/events", json=race(day=date.today().isoformat()))
    assert r.status_code == 400


def test_update_and_delete_race(client):
    eid = client.post("/api/coach/events", json=race()).json()["event"]["id"]
    ev = client.put(f"/api/coach/events/{eid}", json=race(distance_km=24, elevation_m=750)).json()["event"]
    assert ev["distance_m"] == 24000 and ev["verdict"]["demand"] == 31.5
    assert client.put("/api/coach/events/999", json=race()).status_code == 404
    client.delete(f"/api/coach/events/{eid}")
    assert client.get("/api/coach/events").json()["events"] == []


def test_invalid_race(client):
    assert client.post("/api/coach/events", json=race(sport="swim")).status_code == 422
    assert client.post("/api/coach/events", json=race(distance_km=0)).status_code == 422
