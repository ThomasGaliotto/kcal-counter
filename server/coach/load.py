"""Load and fatigue (docs/coach/SPEC-coach-brique-2.md, section 5). Pure functions.

Load = duration (min) x RPE. RPE: entered by the user, else estimated from the heart rate, else from the session
type, and then marked as estimated. The 7-day load against the weekly mean over 28 days is a signal of a fast
increase, not a prediction of injury; it is ignored with less than 28 days of data.
"""

from datetime import date, datetime, timedelta

from . import library, rules

SPORT_ZONES = {"trail": ["jambes_impact"], "mtb": ["jambes_force"]}
STRENGTH_TYPES = {"WeightTraining", "Workout", "Crossfit", "Pilates", "Yoga", "RockClimbing", "Rowing"}


def hr_max(birth_year: int | None, today: date) -> int | None:
    return 220 - (today.year - birth_year) if birth_year else None


def rpe_of(act: dict, hrmax: int | None, planned_type: str | None = None) -> tuple[float, str]:
    """(RPE, source): "saisi", "fc" (heart rate) or "type" (session type, or a moderate effort by default)."""
    if act.get("rpe"):
        return float(act["rpe"]), "saisi"
    if act.get("hr_avg") and hrmax:
        r = act["hr_avg"] / hrmax
        return (2.0 if r < 0.60 else 3.0 if r < 0.70 else 4.0 if r < 0.77 else 6.0 if r < 0.85
                else 8.0 if r < 0.92 else 9.0), "fc"
    if planned_type:
        return float(library.get(planned_type)["rpe"]), "type"
    return 4.0, "type"


def zones_of(act: dict, planned_type: str | None = None) -> list[str]:
    if planned_type:
        return library.get(planned_type)["zones_musculaires"]
    if act["sport"] in SPORT_ZONES:
        return SPORT_ZONES[act["sport"]]
    return ["haut_du_corps"] if act.get("sport_type") in STRENGTH_TYPES else []


def items(acts: list[dict], hrmax: int | None, planned_type: dict | None = None) -> list[dict]:
    """Each activity with its day, minutes, RPE (and source), load and muscle zones. planned_type: {activity id:
    session type} for the activities matched to a planned session."""
    planned_type = planned_type or {}
    out = []
    for a in acts:
        if a.get("duplicate_of"):
            continue
        pt = planned_type.get(a.get("id"))
        rpe, src = rpe_of(a, hrmax, pt)
        minutes = a["duration_s"] / 60
        out.append({"id": a.get("id"), "day": datetime.fromisoformat(a["start"]).date(), "sport": a["sport"],
                    "minutes": minutes, "rpe": rpe, "source": src, "load": minutes * rpe, "zones": zones_of(a, pt)})
    return out


def ratio(its: list[dict], today: date, first_day: date | None) -> dict:
    """7-day load / weekly mean of the last 28 days (today included)."""
    acute = sum(i["load"] for i in its if today - timedelta(days=6) <= i["day"] <= today)
    chronic = sum(i["load"] for i in its if today - timedelta(days=27) <= i["day"] <= today) / 4
    enough = first_day is not None and (today - first_day).days + 1 >= rules.LOAD_MIN_DAYS
    r = round(acute / chronic, 2) if enough and chronic > 0 else None
    signal = None if r is None else "retirer" if r > rules.LOAD_HIGH else "alleger" if r > rules.LOAD_WATCH else "ok"
    return {"acute": round(acute), "chronic": round(chronic), "ratio": r, "signal": signal}


def summary(acts: list[dict], today: date, hrmax: int | None, planned_type: dict | None = None,
            first_day: date | None = None) -> dict:
    its = [i for i in items(acts, hrmax, planned_type) if i["day"] <= today]
    if first_day is None and its:
        first_day = min(i["day"] for i in its)
    recent = [i for i in its if i["day"] > today - timedelta(days=28)]
    total = sum(i["load"] for i in recent)
    estimated = sum(i["load"] for i in recent if i["source"] != "saisi")
    return {"global": ratio(its, today, first_day),
            "muscles": {z: ratio([i for i in its if z in i["zones"]], today, first_day) for z in library.ZONES},
            "estimated_share": round(estimated / total, 2) if total else None}


SIGNAL_TEXT = {
    "alleger": "Ta charge des 7 derniers jours est {r} fois ta moyenne: la semaine est allégée.",
    "retirer": "Ta charge des 7 derniers jours est {r} fois ta moyenne: la séance dure des prochains jours est retirée.",
}


def easy_share(acts: list[dict], today: date, hrmax: int | None, weeks: int = 3) -> float | None:
    """Share of the running and cycling time at an easy effort (RPE 4 or less) over the last full weeks, from the
    entered or heart-rate RPE only; None when under half of the time is known."""
    monday = today - timedelta(days=today.weekday())
    start = monday - timedelta(weeks=weeks)
    its = [i for i in items([a for a in acts if a["sport"] in SPORT_ZONES], hrmax)
           if start <= i["day"] < monday]
    total = sum(i["minutes"] for i in its)
    known = [i for i in its if i["source"] in ("saisi", "fc")]
    known_min = sum(i["minutes"] for i in known)
    if not total or known_min < total / 2:
        return None
    return round(sum(i["minutes"] for i in known if i["rpe"] <= 4) / known_min, 2)
