"""The day's targets: calorie balance, planned sport, macros. One place for the Jour screen and the Récap.

    kcal goal = fixed goal (no expenditure source)
              = expenditure + planned_kcal + balance, never below 0 (Strava or Garmin)

- expenditure: the day's burned calories. The Jour screen passes its live projection to midnight;
  the Récap uses the measured or cached expenditure of each day.
- balance: the target balance (users.balance_goal) and planned_kcal: sport planned but not done yet.
  Without the coach: balance_goal and 0. With the coach (server/coach/nutriday.py, docs/coach/SPEC-coach-brique-4.md):
  the planned session of today until its activity is imported, the deficit at most 500 kcal or 15 % of the
  expenditure (none on protected days), never under the resting metabolism, carbs for the session. It never writes
  users.balance_goal; the targets of each day are kept (coach_nutrition) so past days stay judged as they were.
- Macros: protein from the weight goal or set by hand (100 g without either); fat 30 % of the calories;
  carbs what's left once protein and fat are counted. A value set by hand in grams wins.
"""

import json
import math
from datetime import date

from fastapi import APIRouter, Depends

from .auth import current_user
from .db import db

router = APIRouter(prefix="/api")

FAT_SHARE = 0.3
DEFAULT_PROTEIN = 100


def js_round(x: float) -> int:
    """Math.round of the web app (halves go up), not Python's round (halves go to the even number)."""
    return math.floor(x + 0.5)


def day_targets(user, day: date) -> dict:
    """Balance and planned sport of a day, with the reasons of any adjustment (none without the coach)."""
    t = {"day": day.isoformat(), "balance": user["balance_goal"], "planned_kcal": 0, "reasons": []}
    if not user["show_coach"]:
        return t
    from .coach import nutriday
    with db() as conn:
        c = nutriday.day(conn, user, day)
    if c["kept"] and day < date.today():  # judged as it was that day
        k = c["kept"]
        return {**t, "balance": k["balance"], "reasons": json.loads(k["reasons"]), "coach": {**c, "kept_day": True}}
    return {**t, "planned_kcal": c["planned_kcal"], "reasons": list(c["reasons"]), "coach": c}


def resolve(user, t: dict, expenditure: float | None) -> dict:
    """The day's goal and the balance actually used (the coach's safeguards applied); goal None when it depends on
    an expenditure that isn't known."""
    c = t.get("coach")
    if user["energy_source"] == "none":
        return {**t, "kcal_goal": user["kcal_goal"] + t["planned_kcal"]}
    if expenditure is None:
        return {**t, "kcal_goal": None}
    bal, reasons = t["balance"], list(t["reasons"])
    if c and not c.get("kept_day"):
        from .coach import nutrition as nu
        bal, why = nu.balance(bal, expenditure, c["no_deficit"])
        if why:
            reasons.append(why)
            if why.startswith("Déficit limité") and user["goal_type"] == "lose":
                when = nu.eta(c["weight"], user["goal_weight"], bal, date.today())
                if when:
                    reasons.append(f"À ce rythme, poids visé vers le {when.strftime('%d/%m/%Y')}.")
    goal = max(0.0, expenditure + t["planned_kcal"] + bal)
    if c and not c.get("kept_day") and c["bmr"] and goal < c["bmr"]:
        goal = c["bmr"]
        bal = goal - expenditure - t["planned_kcal"]
        reasons.append("Objectif relevé à ton métabolisme de repos estimé.")
    return {**t, "balance": bal, "reasons": reasons, "kcal_goal": goal}


def kcal_goal(user, targets: dict, expenditure: float | None) -> float | None:
    """The day's calorie goal; None when it depends on an expenditure that isn't known."""
    return resolve(user, targets, expenditure)["kcal_goal"]


def macros(user, kcal: float) -> dict:
    protein = user["protein_goal"] or DEFAULT_PROTEIN
    fat_auto = js_round(kcal * FAT_SHARE / 9)
    fat = user["fat_goal"] or fat_auto
    carbs_auto = max(0, js_round((kcal - protein * 4 - fat * 9) / 4))
    return {"protein_g": protein, "carbs_g": user["carbs_goal"] or carbs_auto, "fat_g": fat,
            "carbs_auto_g": carbs_auto, "fat_auto_g": fat_auto}


@router.get("/targets")
def targets(day: date | None = None, expenditure: float | None = None, user=Depends(current_user)):
    """A day's targets. expenditure: the projected burned calories (Strava/Garmin); without it, the fixed goal."""
    d = day or date.today()
    t = resolve(user, day_targets(user, d), expenditure)
    goal = t["kcal_goal"]
    if goal is None:
        goal = user["kcal_goal"]  # expenditure unavailable: the fixed goal, as the Jour screen always did
    goal = js_round(goal)
    c = t.pop("coach", None)
    out = {**t, "kcal_goal": goal, **macros(user, goal)}
    if c:
        if c["carbs"] and not c.get("kept_day"):
            from .coach import nutrition as nu
            adj, note = nu.macros_for_carbs(goal, out["protein_g"], out["fat_auto_g"], c["carbs"]["target_g"],
                                            user["carbs_goal"], user["fat_goal"])
            out.update(fat_auto_g=adj["fat_g"], carbs_auto_g=adj["carbs_auto_g"])
            if not user["fat_goal"]:
                out["fat_g"] = adj["fat_g"]
            if not user["carbs_goal"]:
                out["carbs_g"] = adj["carbs_auto_g"]
            if note:
                out["reasons"].append(note)
        out.update(coach=True, hide_numbers=not c["numbers"], messages=c["messages"], carbs=c["carbs"],
                   planned=c["todo"], low_energy=c["low_energy"])
        if d == date.today():
            from .coach import nutriday
            with db() as conn:
                nutriday.keep(conn, user["id"], d, {**out, "expenditure": expenditure}, date.today())
    return out
