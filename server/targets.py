"""The day's targets: calorie balance, planned sport, macros. One place for the Jour screen and the Récap.

    kcal goal = fixed goal (no expenditure source)
              = expenditure + planned_kcal + balance, never below 0 (Strava or Garmin)

- expenditure: the day's burned calories. The Jour screen passes its live projection to midnight;
  the Récap uses the measured or cached expenditure of each day.
- balance: the target balance (users.balance_goal) and planned_kcal: sport planned but not done yet (0 for now).
  The coach will adjust both here, without ever writing to users.balance_goal.
- Macros: protein from the weight goal or set by hand (100 g without either); fat 30 % of the calories;
  carbs what's left once protein and fat are counted. A value set by hand in grams wins.
"""

import math
from datetime import date

from fastapi import APIRouter, Depends

from .auth import current_user

router = APIRouter(prefix="/api")

FAT_SHARE = 0.3
DEFAULT_PROTEIN = 100


def js_round(x: float) -> int:
    """Math.round of the web app (halves go up), not Python's round (halves go to the even number)."""
    return math.floor(x + 0.5)


def day_targets(user, day: date) -> dict:
    """Balance and planned sport of a day, with the reasons of any adjustment (none without the coach)."""
    return {"day": day.isoformat(), "balance": user["balance_goal"], "planned_kcal": 0, "reasons": []}


def kcal_goal(user, targets: dict, expenditure: float | None) -> float | None:
    """The day's calorie goal; None when it depends on an expenditure that isn't known."""
    if user["energy_source"] == "none":
        return user["kcal_goal"]
    if expenditure is None:
        return None
    return max(0.0, expenditure + targets["planned_kcal"] + targets["balance"])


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
    t = day_targets(user, day or date.today())
    goal = kcal_goal(user, t, expenditure)
    if goal is None:
        goal = user["kcal_goal"]  # expenditure unavailable: the fixed goal, as the Jour screen always did
    goal = js_round(goal)
    return {**t, "kcal_goal": goal, **macros(user, goal)}
