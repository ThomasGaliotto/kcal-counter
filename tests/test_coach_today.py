"""Coach, brique 3: session of the day (SPEC-coach-brique-3.md, section 10)."""

from datetime import date, timedelta

import pytest

from server.coach import library, today as td, weather

TODAY = date(2027, 2, 10)  # a Wednesday
DRY = {"available": True, "feels_c": 8, "rain_mmh": 0, "gust_kmh": 20, "thunder": False, "ice": False,
       "alert": False, "night": False}
RAIN = {**DRY, "rain_mmh": 6}
STORM = {**DRY, "thunder": True}


def planned(i, typ, minutes, day=TODAY, role=None, elev=None):
    return {"id": i, "session_type": typ, "minutes": minutes, "elevation_m": elev, "status": "prevue", "day": day,
            "role": role or ("cle" if library.get(typ)["legs_hard"] else "soutien")}


def ctx(phase="specifique", sport="trail", today_s=(), week=(), legs=None, **kw):
    plan = {"phase": phase, "sport": sport, "today": list(today_s), "week": list(week) + list(today_s)} if phase else None
    return {"today": TODAY, "hour": 12, "plan": plan, "main_sport": sport, "last_legs_hard": legs,
            "load_ratio": None, "sleep_h": None, "weather": DRY, "week_done": {}, "hard_7d": False,
            "long_cap": 120, **kw}


def inp(minutes=60, form=4, **kw):
    return {"minutes": minutes, "form": form, "equipment": {}, **kw}


def test_hills_in_the_specific_trail_phase():
    r = td.decide(inp(), ctx(today_s=[planned(1, "trail_cotes", 60, elev=250)], legs=TODAY - timedelta(days=3)))
    assert r["main"]["type"] == "trail_cotes" and r["main"]["where"] == "exterieur" and r["main"]["minutes"] == 60
    assert r["alternative"]["categorie"] == "renfo"
    assert "Tu es en phase spécifique trail." in r["reasons"] and "Tes jambes ont eu 3 jours sans séance dure." in r["reasons"]


def test_heavy_rain_with_home_trainer():
    c = ctx(phase="specifique", sport="mtb", today_s=[planned(1, "mtb_intervalles", 60)], weather=RAIN)
    r = td.decide(inp(equipment={"home_trainer": True}), c)
    assert r["main"]["type"] == "mtb_intervalles" and r["main"]["where"] == "interieur"
    assert r["main"]["name"].endswith("sur home trainer") and r["alternative"]["categorie"] == "renfo"


def test_hard_descent_yesterday():
    c = ctx(today_s=[planned(1, "trail_cotes", 60)], legs=TODAY - timedelta(days=1))
    r = td.decide(inp(), c)
    t = library.get(r["main"]["type"])
    assert not t["legs_hard"] and "jambes_impact" not in t["zones_musculaires"]
    assert r["main"]["type"] in ("mtb_endurance", "mtb_recup", "renfo_gainage")


def test_form_2_is_recovery():
    r = td.decide(inp(form=2), ctx(today_s=[planned(1, "trail_cotes", 60)]))
    assert r["level"] == "rouge" and r["main"]["categorie"] in ("recup", "mobilite")


def test_15_minutes():
    r = td.decide(inp(minutes=15, form=5), ctx(today_s=[planned(1, "trail_cotes", 60)]))
    assert r["main"]["type"] in ("mobilite", "renfo_leger") and r["main"]["minutes"] == 15


def test_long_outing_capped_by_the_plan():
    c = ctx(phase="base", today_s=[planned(1, "trail_longue", 120)])
    r = td.decide(inp(minutes=180, form=5), c)
    assert r["main"]["type"] == "trail_longue" and r["main"]["minutes"] == 120
    assert any("limitée à 2 h" in x for x in r["reasons"])
    r = td.decide(inp(minutes=180, form=5), ctx(phase=None))  # without plan: the cap given by the level
    assert r["main"]["minutes"] <= 120


def test_storm_without_home_trainer():
    r = td.decide(inp(), ctx(today_s=[planned(1, "trail_cotes", 60)], weather=STORM))
    assert r["main"]["sport"] in ("renfo", "mobilite") and "Orage: pas de sortie dehors." in r["weather"]


def test_fever_is_rest_without_alternative():
    r = td.decide(inp(sick=True), ctx(today_s=[planned(1, "trail_cotes", 60)]))
    assert r["main"]["type"] == "repos" and r["alternative"] is None


def test_chest_pain_stops_everything():
    r = td.decide(inp(alarm=True), ctx())
    assert r["main"] is None and r["alternative"] is None and "112" in r["advice"]


def test_knee_pain_no_legs():
    r = td.decide(inp(pain={"zone": "genou", "strong": True}), ctx(today_s=[planned(1, "trail_cotes", 60)]))
    for s in (r["main"], r["alternative"]):
        if s and s["type"] != "repos":
            assert not {"jambes_impact", "jambes_force"} & set(library.get(s["type"])["zones_musculaires"])
    assert "professionnel de santé" in r["advice"]


def test_weather_unknown_gives_indoor_and_outdoor():
    c = ctx(today_s=[planned(1, "trail_cotes", 60)], weather=None)
    r = td.decide(inp(equipment={"treadmill": True}), c)
    assert r["main"]["where"] == "exterieur" and r["indoor_version"]["where"] == "interieur"
    assert r["indoor_version"]["type"] == "trail_cotes" or r["indoor_version"]["sport"] in ("renfo", "mobilite")
    r = td.decide(inp(), c)  # no treadmill: the indoor version is strength or mobility
    assert r["indoor_version"]["sport"] in ("renfo", "mobilite")
    assert any("Météo indisponible" in n for n in r["weather"])


def test_same_inputs_same_session():
    c = ctx(today_s=[planned(1, "trail_cotes", 60)], legs=TODAY - timedelta(days=3))
    assert td.decide(inp(), c) == td.decide(inp(), c)


def test_shortened_planned_session_and_alternative_category():
    r = td.decide(inp(minutes=50), ctx(today_s=[planned(1, "trail_cotes", 70)]))
    assert r["main"]["minutes"] == 50 and any("raccourcie" in x for x in r["reasons"])
    assert r["alternative"]["categorie"] != r["main"]["categorie"]


def test_orange_levels():
    c = ctx(today_s=[planned(1, "trail_cotes", 60)])
    for kw in ({"sleep_h": 5.5}, {"load_ratio": 1.4}):
        r = td.decide(inp(), {**c, **kw})
        assert r["level"] == "orange"
        assert library.get(r["main"]["type"])["intensite"] == "facile" or r["main"]["type"] == "renfo_gainage"
    r = td.decide(inp(form=3), {**c, "last_legs_hard": TODAY - timedelta(days=1)})
    assert r["level"] == "orange"
    assert td.decide(inp(), {**c, "sleep_h": 4.5})["level"] == "rouge"
    assert td.decide(inp(), {**c, "load_ratio": 1.6})["level"] == "rouge"


def test_wind_and_night():
    c = ctx(phase="specifique", sport="mtb", today_s=[planned(1, "mtb_montee", 60)], weather={**DRY, "gust_kmh": 70})
    r = td.decide(inp(), c)
    assert r["main"]["sport"] != "mtb" or r["main"]["where"] == "interieur"
    c = ctx(today_s=[planned(1, "trail_seuil", 60)], weather={**DRY, "night": True})
    assert td.decide(inp(), c)["main"]["sport"] in ("renfo", "mobilite")
    assert td.decide(inp(equipment={"light": True}), c)["main"]["type"] == "trail_seuil"


def test_other_session_of_the_week():
    week = [planned(2, "trail_seuil", 50, day=TODAY + timedelta(days=2))]
    r = td.decide(inp(), ctx(today_s=[planned(1, "trail_longue", 150)], week=week))
    assert r["main"]["type"] == "trail_seuil" and any("avancée" in x for x in r["reasons"])


def test_simplified_mode_one_hard_session_a_week():
    r = td.decide(inp(), ctx(phase=None))
    assert library.get(r["main"]["type"])["intensite"] == "dur"
    r = td.decide(inp(), ctx(phase=None, hard_7d=True))
    assert library.get(r["main"]["type"])["intensite"] != "dur"


def test_text_answer():
    r = td.decide(inp(), ctx(today_s=[planned(1, "trail_cotes", 60)], legs=TODAY - timedelta(days=3)))
    s = td.text(r)
    assert s.startswith("Côtes, 1 h.") and "Pourquoi: Tu es en phase spécifique trail." in s and "Sinon: renfo" in s


# ---------- weather (Open-Meteo answer -> conditions) ----------
def test_weather_parsing():
    raw = {"current": {"temperature_2m": 1.0, "apparent_temperature": -3.2, "precipitation": 0.4,
                       "weather_code": 66, "wind_gusts_10m": 45.0, "is_day": 0}}
    w = weather.parse(raw)
    assert w["ice"] and w["night"] and not w["thunder"] and w["feels_c"] == -3.2 and w["available"]
    w = weather.parse({"current": {**raw["current"], "weather_code": 95, "is_day": 1}})
    assert w["thunder"] and not w["night"]
    assert weather.parse({}) is None


def test_weather_position_is_rounded():
    assert weather.approx(50.4567, 4.8712) == (50.5, 4.9)
