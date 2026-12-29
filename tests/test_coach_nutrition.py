"""Coach, brique 4: nutrition tied to training (SPEC-coach-brique-4.md, section 10). A fictitious person of 70 kg."""

from datetime import date, timedelta

import pytest

from server import db as dbmod
from server.coach import importer, nutrition as nu, store

from .conftest import add_meal, cache_energy

W = 70
TODAY = date.today()


# ---------- acceptance table ----------
def test_bike_two_hours_at_180_w():
    g = nu.gross_kcal("mtb", 120, W, power_w=180)
    assert round(nu.planned_add("strava", g, W, 120)) == 1296
    assert round(nu.planned_add("garmin", g, W, 120)) == 1156


def test_trail_15_km_effort_in_1_h_45():
    g = nu.gross_kcal("trail", 105, W, km_effort=15)
    assert round(nu.planned_add("strava", g, W, 105)) == 1050
    assert abs(nu.planned_add("garmin", g, W, 105) - 928) <= 1


def test_fixed_goal_only_when_it_excludes_sport():
    g = nu.gross_kcal("mtb", 60, W, power_w=200)
    assert nu.planned_add("none", g, W, 60) == 0
    assert nu.planned_add("none", g, W, 60, fixed_excludes_sport=True) == g - W


@pytest.mark.parametrize("sessions,lo,hi", [
    ([], 210, 350),
    ([{"sport": "trail", "minutes": 60, "intensity": "modere"}], 350, 490),
    ([{"sport": "mtb", "minutes": 150, "intensity": "facile", "categorie": "longue"}], 420, 700),
])
def test_carbs_per_day(sessions, lo, hi):
    c = nu.carbs(nu.day_kind(sessions), W)
    assert (c["min_g"], c["max_g"]) == (lo, hi) and c["target_g"] == lo  # the bottom of the range first


def test_carbs_during():
    assert nu.during(40) is None and nu.during(60) is None and nu.during(60, "dur")["max_gh"] == 30
    assert (nu.during(90)["min_gh"], nu.during(90)["max_gh"]) == (30, 60)
    assert nu.during(200)["max_gh"] == 90


def test_message_like_the_spec():
    tomorrow = [{"sport": "mtb", "minutes": 120, "intensity": "facile", "categorie": "longue", "role": "cle"}]
    m = nu.messages([], tomorrow, W, True, True)
    assert m == ["Demain: 2 h de vélo. Vise 420 g de glucides sur la journée, puis 30 à 60 g par heure pendant la sortie."]
    assert nu.messages([], tomorrow, W, False, True) == []  # numbers removed: no figure at all
    assert "glucides" not in nu.messages([], tomorrow, W, True, False)[0]  # diabetes: no carbs advice


# ---------- safeguards ----------
def test_deficit_cap():
    assert nu.balance(-800, 4000, None) == (-500, nu.balance(-800, 4000, None)[1])
    assert nu.balance(-800, 2000, None)[0] == -300  # 15 % of 2 000
    assert nu.balance(-200, 2000, None) == (-200, None)
    assert nu.balance(-400, 3000, "Séance clé ou longue demain: pas de déficit aujourd'hui.")[0] == 0
    assert nu.balance(300, 3000, "x") == (300, None)  # a surplus stays


def test_protected_days():
    long_ = [{"sport": "trail", "minutes": 150, "categorie": "longue", "role": "cle"}]
    assert "demain" in nu.protected([], long_, "base", False)
    assert nu.protected(long_, [], "base", False)
    assert nu.protected([], [], "affutage", False) and nu.protected([], [], "recuperation", False)
    assert nu.protected([], [], "base", True)
    assert nu.protected([], [], "base", False) is None


def _days(eaten, burned=2800, complete=True, n=7):
    return [{"day": TODAY - timedelta(days=k), "eaten": eaten, "burned": burned, "complete": complete}
            for k in range(1, n + 1)]


def test_low_energy_needs_complete_days():
    assert nu.low_energy(_days(1800), TODAY)               # 1 000 under for days
    assert not nu.low_energy(_days(2600), TODAY)
    assert not nu.low_energy(_days(0, complete=False), TODAY)  # three days without entries: no alert
    few = _days(1800)[:4] + [{**d, "complete": False} for d in _days(1800)[4:]]
    assert not nu.low_energy(few, TODAY)                   # 4 complete days out of 7: nothing concluded


def test_very_low_and_rapid_loss():
    assert nu.very_low(_days(1000), 1600, TODAY) and not nu.very_low(_days(2000), 1600, TODAY)
    w = [(TODAY - timedelta(days=21), 80.0), (TODAY - timedelta(days=10), 78.5), (TODAY, 77.0)]
    assert nu.rapid_loss(w, TODAY)                         # 1 kg a week at 80 kg
    assert not nu.rapid_loss([(TODAY - timedelta(days=21), 80.0), (TODAY - timedelta(days=10), 79.8), (TODAY, 79.6)], TODAY)


def test_fat_goes_down_for_the_carbs_not_under_20_percent():
    m, note = nu.macros_for_carbs(2800, 140, 93, 420, None, None)
    assert m["carbs_auto_g"] == 420 and m["fat_g"] == 62 and note is None
    m, _ = nu.macros_for_carbs(1800, 140, 60, 700, None, None)
    assert m["fat_g"] == 40  # 20 % of 1 800 kcal
    _, note = nu.macros_for_carbs(2400, 140, 80, 420, 300, None)
    assert "sous le repère" in note


def test_fuel_plan():
    p = nu.fuel_plan(4 * 3600, 500, [90, 180])
    assert p["carbs_gh"] == 60 and p["carbs_total_g"] == 240 and p["water_total_ml"] == 2000
    assert len(p["slices"]) == 8 and p["slices"][0] == {"from_min": 0, "to_min": 30, "carbs_g": 30, "water_ml": 250}
    assert [l["carbs_g"] for l in p["legs"]] == [90, 90, 60]
    assert nu.fuel_plan(3600, 1200)["water_ml_h"] == 800  # never pushed beyond 800 ml/h
    assert nu.fuel_plan(4 * 3600, carbs=False)["carbs_gh"] == 0


# ---------- with the database ----------
PROFILE = {"sex": "m", "birth_year": 1990, "height_cm": 178, "weight_kg": 70, "life_factor": 1.3, "calibrate": 0,
           "show_coach": 1, "energy_source": "strava", "balance_goal": -400}


def plan_today(sessions):
    """An active plan holding the given sessions [(day, type, sport, minutes, role)]."""
    with dbmod.db() as conn:
        store.save_plan(conn, 1, "creation", "test", "active", TODAY.isoformat(), {},
                        [{"event_id": None, "type": "base", "start": TODAY - timedelta(days=30),
                          "end": TODAY + timedelta(days=60), "sport": "mtb"}],
                        [{"day": d, "session_type": t, "sport": s, "minutes": m, "role": r} for d, t, s, m, r in sessions],
                        "v1")


@pytest.fixture
def coach_user(conn_user):
    user, set_user = conn_user
    set_user(**PROFILE)
    cache_energy(TODAY, "strava", {"activities": []})
    return user, set_user


def targets(client, expenditure=2600):
    return client.get("/api/targets", params={"expenditure": expenditure}).json()


def test_coach_off_changes_nothing(client, conn_user):
    _, set_user = conn_user
    set_user(**{**PROFILE, "show_coach": 0})
    plan_today([(TODAY, "mtb_endurance", "mtb", 90, "soutien")])
    t = targets(client)
    assert t["planned_kcal"] == 0 and t["balance"] == -400 and "coach" not in t


def test_planned_session_counted_once(client, coach_user):
    plan_today([(TODAY, "mtb_endurance", "mtb", 120, "soutien")])
    t = targets(client)
    assert t["planned_kcal"] == round(nu.gross_kcal("mtb", 120, W, "facile")) and t["coach"]
    assert t["kcal_goal"] == round(2600 + t["planned_kcal"] + t["balance"])
    # the ride is imported: the expenditure source brings it, the plan adds nothing more
    cache_energy(TODAY, "strava", {"activities": [{"name": "Vélo", "type": "Ride", "kcal": 900, "minutes": 120,
                                                   "start": f"{TODAY}T09:00:00", "url": None}]})
    assert targets(client, 3500)["planned_kcal"] == 0


def test_session_cancelled_in_the_evening(client, coach_user):
    from server.coach import daily
    plan_today([(TODAY, "mtb_endurance", "mtb", 90, "soutien")])
    before = targets(client)
    add_meal(TODAY, 2500)
    with dbmod.db() as conn:
        conn.execute("INSERT INTO coach_recos (user_id, day, created_at, inputs, level, main, reasons, choice, "
                     "rules_version) VALUES (1, ?, ?, '{}', 'vert', NULL, '{}', 'repos', 'v1')",
                     (TODAY.isoformat(), f"{TODAY}T20:00:00"))
        assert daily.latest(conn, 1, TODAY)["choice"] == "repos"
    after = targets(client)
    assert before["planned_kcal"] > 0 and after["planned_kcal"] == 0 and after["kcal_goal"] >= 0
    assert not any("compens" in m.lower() for m in after["messages"] + after["reasons"])


def test_no_deficit_the_day_before_a_long_outing(client, coach_user):
    plan_today([(TODAY + timedelta(days=1), "mtb_longue", "mtb", 180, "cle")])
    t = targets(client)
    assert t["balance"] == 0 and any("demain" in r for r in t["reasons"])
    assert any(m.startswith("Demain: 3 h de vélo.") for m in t["messages"])


def test_deficit_capped_and_eta(client, coach_user):
    _, set_user = coach_user
    set_user(balance_goal=-900, goal_type="lose", goal_weight=65)
    t = targets(client, 2600)
    assert t["balance"] == -390 and any("Déficit limité à 390" in r for r in t["reasons"])  # 15 % of 2 600
    assert any("poids visé vers le" in r for r in t["reasons"])
    with dbmod.db() as conn:
        assert conn.execute("SELECT balance_goal FROM users").fetchone()[0] == -900  # never written


def test_seventeen_years_old_no_deficit(client, coach_user):
    _, set_user = coach_user
    set_user(birth_year=TODAY.year - 17)
    t = targets(client)
    assert t["balance"] == 0 and t["hide_numbers"] and t["messages"] == []


def test_never_under_the_resting_metabolism(client, coach_user):
    from server.metabolism import bmr
    user, _ = coach_user
    t = targets(client, 1200)
    assert t["kcal_goal"] >= round(bmr(user()))


def test_week_and_jour_agree(client, coach_user):
    day = TODAY - timedelta(days=2)
    cache_energy(day, "strava", {"activities": [{"name": "Vélo", "type": "Ride", "kcal": 700, "minutes": 100,
                                                 "start": f"{day}T09:00:00", "url": None}]})
    plan_today([(day + timedelta(days=1), "mtb_longue", "mtb", 180, "cle")])
    w = client.get("/api/week", params={"end": (day + timedelta(days=1)).isoformat()}).json()
    goal = next(d for d in w["days"] if d["day"] == day.isoformat())["goal"]
    energy = client.get("/api/energy", params={"day": day.isoformat()}).json()
    t = client.get("/api/targets", params={"day": day.isoformat(), "expenditure": energy["burned"]}).json()
    assert abs(t["kcal_goal"] - goal) <= 1 and t["balance"] == 0


def test_past_day_kept_as_judged(client, coach_user):
    _, set_user = coach_user
    targets(client)
    with dbmod.db() as conn:
        conn.execute("UPDATE coach_nutrition SET day = ?", ((TODAY - timedelta(days=1)).isoformat(),))
    set_user(balance_goal=-100)
    t = client.get("/api/targets", params={"day": (TODAY - timedelta(days=1)).isoformat(), "expenditure": 2600}).json()
    assert t["balance"] == -390


def test_carbs_raise_the_carb_goal(client, coach_user):
    plan_today([(TODAY, "mtb_longue", "mtb", 180, "cle")])
    t = targets(client, 2600)
    assert t["carbs"]["target_g"] == 420 and t["carbs_g"] >= 420


def test_diabetes_no_carbs_and_consent(client, coach_user):
    assert client.put("/api/coach/nutrition/profile", json={"diabetes": True}).status_code == 422
    p = client.put("/api/coach/nutrition/profile", json={"consent": True, "diabetes": True}).json()
    assert p["diabetes"] and p["consent_at"]
    plan_today([(TODAY, "mtb_longue", "mtb", 180, "cle")])
    t = targets(client)
    assert t["carbs"] is None and any("médecin" in r for r in t["reasons"])
    assert client.get("/api/coach/nutrition/export").json()["profile"]["diabetes"]
    client.put("/api/coach/nutrition/profile", json={"consent": False, "diabetes": True})  # refused, nothing kept
    client.put("/api/coach/nutrition/profile", json={})
    assert not client.get("/api/coach/nutrition/profile").json()["diabetes"]
    client.delete("/api/coach/nutrition")
    assert client.get("/api/coach/nutrition/export").json()["days"] == []


def test_low_intake_lightens_the_session(client, coach_user, monkeypatch):
    from server.coach import daily, weather
    monkeypatch.setattr(weather, "current", lambda *a, **k: None)
    monkeypatch.setattr(daily, "sleep_hours", lambda *a: None)
    for k in range(1, 8):
        d = TODAY - timedelta(days=k)
        cache_energy(d, "strava", {"activities": []})
        for h in ("08:00", "12:30", "19:30"):
            with dbmod.db() as conn:
                conn.execute("INSERT INTO meals (user_id, eaten_at, day, title, items, kcal) VALUES (1, ?, ?, 'R', '[]', 400)",
                             (f"{d}T{h}:00", d.isoformat()))
    r = client.post("/api/coach/today", json={"minutes": 60, "form": 5}).json()
    assert r["level"] == "orange" and any("Séance allégée" in x for x in r["reasons"])


def test_fuel_plan_api(client, coach_user):
    ev = client.post("/api/coach/events", json={"name": "Trail", "sport": "trail", "distance_km": 30, "elevation_m": 1200,
                                                "day": (TODAY + timedelta(weeks=12)).isoformat(), "priority": "A",
                                                "target_time_s": 4 * 3600}).json()["event"]
    f = client.get(f"/api/coach/events/{ev['id']}/fuel").json()
    assert f["duration_s"] == 4 * 3600 and f["carbs_gh"] == 60 and f["tests"] == []
    f = client.put(f"/api/coach/events/{ev['id']}/fuel", json={"water_ml_h": 600, "aid_min": [60, 150]}).json()
    assert f["water_ml_h"] == 600 and len(f["legs"]) == 3
    with dbmod.db() as conn:
        store.upsert(conn, 1, importer.from_strava({"id": 9, "sport_type": "TrailRun", "moving_time": 9000,
                                                     "start_date_local": f"{TODAY - timedelta(days=3)}T08:00:00Z",
                                                     "distance": 20000, "total_elevation_gain": 600}))
    aid = client.get(f"/api/coach/events/{ev['id']}/fuel").json()["long_outings"][0]["id"]
    f = client.post(f"/api/coach/events/{ev['id']}/fuel/tests", json={"activity_id": aid}).json()
    assert f["tests"] == [aid] and f["aid_min"] == [60, 150]
    assert client.get("/api/coach/events/999/fuel").status_code == 404


def test_chosen_session_replaces_the_plan(client, coach_user):
    import json
    plan_today([(TODAY, "trail_seuil", "trail", 50, "cle")])
    s = {"type": "mtb_endurance", "name": "Endurance à vélo", "sport": "mtb", "categorie": "endurance", "minutes": 90,
         "where": "exterieur", "elevation_m": None, "planned_id": None,
           "structure": "En aisance.", "intensity": "facile", "zones": []}
    with dbmod.db() as conn:
        conn.execute("INSERT INTO coach_recos (user_id, day, created_at, inputs, level, main, reasons, choice, "
                     "rules_version) VALUES (1, ?, ?, '{}', 'vert', ?, '{}', 'main', 'v1')",
                     (TODAY.isoformat(), f"{TODAY}T08:00:00", json.dumps(s)))
    t = targets(client)
    assert t["planned"][0]["sport"] == "mtb" and t["messages"][0].startswith("Aujourd'hui: 1 h 30 de vélo.")


def test_changing_mind_updates_the_advice(client, coach_user):
    import json
    plan_today([(TODAY, "trail_seuil", "trail", 50, "cle")])
    ride = {"type": "mtb_endurance", "name": "Endurance à vélo", "sport": "mtb", "categorie": "endurance", "minutes": 90,
            "where": "exterieur", "elevation_m": None, "planned_id": None,
            "structure": "En aisance.", "intensity": "facile", "zones": []}
    run = {"type": "trail_recup", "name": "Footing de récupération", "sport": "trail", "categorie": "recuperation",
           "minutes": 40, "where": "exterieur", "elevation_m": None, "planned_id": None,
           "structure": "En aisance.", "intensity": "facile", "zones": []}
    reasons = json.dumps({"reasons": [], "weather": None, "advice": [], "indoor_version": None})
    with dbmod.db() as conn:
        rid = conn.execute("INSERT INTO coach_recos (user_id, day, created_at, inputs, level, main, alternative, reasons, "
                           "rules_version) VALUES (1, ?, ?, '{}', 'vert', ?, ?, ?, 'v1')",
                           (TODAY.isoformat(), f"{TODAY}T08:00:00", json.dumps(ride), json.dumps(run), reasons)).lastrowid
    seen = []
    for choice in ("main", "alternative", "repos", "main"):
        r = client.post(f"/api/coach/today/{rid}/choice", json={"choice": choice})
        assert r.status_code == 200, r.text
        t = targets(client)
        seen.append((choice, [p["sport"] for p in t["planned"]], t["planned_kcal"]))
    assert seen[0][1] == ["mtb"] and seen[1][1] == ["trail"] and seen[2][1:] == ([], 0)
    assert seen[3] == ("main", ["mtb"], seen[0][2]) and seen[0][2] != seen[1][2]
