"""The day's calorie goal and macros, in the three expenditure modes.

The first tests freeze the calculation as it was before server/targets.py (Récap through /api/week, and the
Jour screen's formula from web/app.js copied below); the next ones check targets.py gives the same numbers.
"""

import math
from datetime import date, timedelta

import pytest

from server import targets
from server.metabolism import daily_base

from .conftest import add_meal, cache_energy

DAY = date.today() - timedelta(days=2)  # a past day: its expenditure is final
PROFILE = {"sex": "m", "birth_year": 1990, "height_cm": 180, "weight_kg": 75, "life_factor": 1.3, "calibrate": 0}
STRAVA = {"activities": [{"name": "Sortie vélo", "type": "Ride", "kcal": 612.4, "distance_km": 40, "minutes": 95,
                          "start": f"{DAY.isoformat()}T10:00:00", "url": "https://www.strava.com/activities/1"}]}
GARMIN = {"total": 2734.0, "resting": 1702.0, "active": 640.0, "activities": []}


def js_round(x):
    return math.floor(x + 0.5)


# ---- web/app.js before targets.py (loadDay, energyModel, macroGoals, proteinGoal), copied as is ----
def legacy_jour_goal(me, energy, f=1.0):
    """kcal_goal = model ? Math.max(0, Math.round(model.projected + me.balance_goal)) : me.kcal_goal"""
    if not energy or energy.get("burned") is None:
        return me["kcal_goal"]
    resting = energy.get("resting") or 0
    if energy["source"] == "garmin":
        projected = energy["burned"] + resting * (1 - f)
    else:
        projected = resting + (energy.get("active") or 0)
    return max(0, js_round(projected + me["balance_goal"])), projected


def legacy_macros(me, kcal):
    p = me["protein_goal"] or 100
    fat_auto = js_round(kcal * 0.3 / 9)
    fat = me["fat_goal"] or fat_auto
    carbs_auto = max(0, js_round((kcal - p * 4 - fat * 9) / 4))
    return {"protein_g": p, "carbs_g": me["carbs_goal"] or carbs_auto, "fat_g": fat}


def setup_mode(set_user, mode, balance=-400):
    set_user(energy_source=mode, balance_goal=balance, kcal_goal=1850, **PROFILE)
    if mode == "strava":
        cache_energy(DAY, "strava", STRAVA)
    elif mode == "garmin":
        cache_energy(DAY, "garmin", GARMIN)
    add_meal(DAY, 1900)


def week_day(client, day=DAY):
    w = client.get("/api/week", params={"end": (day + timedelta(days=1)).isoformat()}).json()
    return next(d for d in w["days"] if d["day"] == day.isoformat())


# ---------- the calculation as it is ----------
def test_recap_goal_fixed(client, conn_user):
    _, set_user = conn_user
    setup_mode(set_user, "none")
    assert week_day(client)["goal"] == 1850


def test_recap_goal_strava(client, conn_user):
    user, set_user = conn_user
    setup_mode(set_user, "strava")
    base, _ = daily_base(user())
    assert week_day(client)["goal"] == round(base + 612.4 - 400)


def test_recap_goal_garmin(client, conn_user):
    _, set_user = conn_user
    setup_mode(set_user, "garmin")
    assert week_day(client)["goal"] == round(2734 - 400)


@pytest.mark.parametrize("mode", ["none", "strava", "garmin"])
def test_jour_and_recap_agree_on_a_past_day(client, conn_user, mode):
    user, set_user = conn_user
    setup_mode(set_user, mode)
    energy = client.get("/api/energy", params={"day": DAY.isoformat()}).json()
    me = dict(user())
    jour = legacy_jour_goal(me, energy)
    jour = jour[0] if isinstance(jour, tuple) else jour
    assert abs(jour - week_day(client)["goal"]) <= 1  # same goal, give or take the rounding


# ---------- targets.py gives the same numbers ----------
@pytest.mark.parametrize("mode", ["none", "strava", "garmin"])
@pytest.mark.parametrize("manual", [{}, {"protein_goal": 140}, {"carbs_goal": 260, "fat_goal": 70}])
def test_targets_match_the_jour_screen(client, conn_user, mode, manual):
    user, set_user = conn_user
    setup_mode(set_user, mode)
    set_user(**manual)
    me = dict(user())
    energy = client.get("/api/energy", params={"day": DAY.isoformat()}).json()
    legacy = legacy_jour_goal(me, energy)
    goal, projected = legacy if isinstance(legacy, tuple) else (legacy, None)
    params = {"day": DAY.isoformat(), **({"expenditure": projected} if projected is not None else {})}
    t = client.get("/api/targets", params=params).json()
    assert t["kcal_goal"] == goal
    assert t["balance"] == -400 and t["planned_kcal"] == 0 and t["reasons"] == []
    assert {k: t[k] for k in ("protein_g", "carbs_g", "fat_g")} == legacy_macros(me, goal)


def test_targets_garmin_today_projection(client, conn_user):
    """Today with Garmin: the Jour screen adds the rest of the basal rate until midnight."""
    user, set_user = conn_user
    set_user(energy_source="garmin", balance_goal=-300)
    me = dict(user())
    energy = {"source": "garmin", "burned": 1500, "resting": 1700}
    goal, projected = legacy_jour_goal(me, energy, f=0.5)
    assert client.get("/api/targets", params={"expenditure": projected}).json()["kcal_goal"] == goal == 2050


def test_targets_without_expenditure_fall_back_to_fixed_goal(client, conn_user):
    _, set_user = conn_user
    set_user(energy_source="strava", kcal_goal=1700)
    assert client.get("/api/targets").json()["kcal_goal"] == 1700


def test_goal_never_below_zero(client, conn_user):
    _, set_user = conn_user
    set_user(energy_source="garmin", balance_goal=-1000)
    assert client.get("/api/targets", params={"expenditure": 600}).json()["kcal_goal"] == 0


@pytest.mark.parametrize("kcal", range(1500, 1531))
def test_macro_rounding_like_the_web_app(conn_user, kcal):
    user, _ = conn_user
    me = dict(user())
    m = targets.macros(me, kcal)
    assert {k: m[k] for k in ("protein_g", "carbs_g", "fat_g")} == legacy_macros(me, kcal)
