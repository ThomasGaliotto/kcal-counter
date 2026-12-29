"""Nutrition tied to training (docs/coach/SPEC-coach-brique-4.md). Pure functions: no database, no network.

Figures from the joint position of the ACSM, the Academy of Nutrition and Dietetics and Dietitians of Canada
(Thomas, Erdman, Burke, 2016), checked again before coding:
- carbs per day: 3-5 g/kg light, 5-7 g/kg about 1 h moderate, 6-10 g/kg 1-3 h moderate to hard;
- during: nothing needed under 45 min, small amounts 45-75 min hard, 30-60 g/h for 1-2.5 h, up to 90 g/h beyond
  (glucose + fructose, gut trained first);
- protein 1.2-2.0 g/kg a day.
Always the bottom of a range: the user goes up with load and tolerance. Expenditures are estimates.
"""

from datetime import date, timedelta

VERSION = "v1"

# ---------- session expenditure (section 2) ----------
MET_BIKE = {"facile": 6.0, "modere": 8.0, "dur": 10.0}  # kcal per kg per hour, cycling without power
MET_OTHER = {"renfo": 4.0, "mobilite": 2.5}


def gross_kcal(sport: str, minutes: float, weight: float, intensity: str = "modere", power_w: float | None = None,
               km_effort: float | None = None, watch_kcal: float | None = None) -> float:
    """Gross kcal of a session. Bike with power: kJ counted 1 for 1; running: km-effort × weight;
    bike without power: the watch, else by intensity; strength and mobility: by session type."""
    h = minutes / 60
    if sport == "mtb" and power_w:
        return power_w * minutes * 60 / 1000
    if sport == "trail" and km_effort:
        return km_effort * weight
    if watch_kcal:
        return watch_kcal
    if sport in MET_OTHER:
        return MET_OTHER[sport] * weight * h
    return MET_BIKE.get(intensity, MET_BIKE["modere"]) * weight * h


def net_kcal(gross: float, weight: float, minutes: float) -> float:
    """Gross minus the resting part (about 1 kcal per kg per hour), which the projection already holds."""
    return max(0.0, gross - weight * minutes / 60)


def planned_add(mode: str, gross: float, weight: float, minutes: float, fixed_excludes_sport: bool = False) -> float:
    """What a planned session adds to the day's goal (section 2): Strava adds activities gross, so does the plan;
    Garmin's projection already has the resting part; the fixed goal only when it doesn't include sport."""
    if mode == "strava":
        return gross
    if mode == "garmin" or (mode == "none" and fixed_excludes_sport):
        return net_kcal(gross, weight, minutes)
    return 0.0


# ---------- carbs (section 3) ----------
CARBS = {"repos": (3, 5), "modere": (5, 7), "soutenu": (6, 10)}
KIND_TEXT = {"repos": "journée de repos ou facile", "modere": "environ 1 h modérée", "soutenu": "1 à 3 h soutenues"}
ORDER = ["repos", "modere", "soutenu"]
PROTEIN_PER_KG = (1.2, 2.0)


def day_kind(sessions: list[dict]) -> str:
    """sessions: [{sport, minutes, intensity, categorie}]. Endurance minutes and intensity -> the day's carb range."""
    endurance = [s for s in sessions if s.get("sport") in ("trail", "mtb")]
    minutes = sum(s["minutes"] for s in endurance)
    hard = any(s.get("intensity") == "dur" or s.get("categorie") in ("longue", "terrain") for s in endurance)
    easy = all(s.get("intensity") == "facile" or s.get("categorie") == "recup" for s in endurance)
    if minutes < 45 or (easy and not hard and minutes < 75):
        return "repos"
    if minutes >= 90 or (hard and minutes >= 75):
        return "soutenu"
    return "modere"


def carbs(kind: str, weight: float) -> dict:
    lo, hi = CARBS[kind]
    return {"kind": kind, "min_g": round(lo * weight), "max_g": round(hi * weight), "target_g": round(lo * weight)}


def harder(a: str, b: str) -> str:
    return a if ORDER.index(a) >= ORDER.index(b) else b


def during(minutes: float, intensity: str = "modere") -> dict | None:
    """Carbs per hour during the effort; None when nothing is needed."""
    if minutes < 45:
        return None
    if minutes < 75:
        return {"min_gh": 0, "max_gh": 30, "text": "de petites quantités si c'est intense"} if intensity == "dur" else None
    if minutes <= 150:
        return {"min_gh": 30, "max_gh": 60, "text": "30 à 60 g par heure"}
    return {"min_gh": 60, "max_gh": 90, "text": "60 g par heure, jusqu'à 90 g si ton ventre y est entraîné "
                                                "(glucose et fructose)"}


# ---------- macros with the session's carbs (INTEGRATION section 6) ----------
FAT_MIN_SHARE = 0.2


def macros_for_carbs(kcal: float, protein_g: float, fat_auto_g: int, carbs_target_g: int,
                     carbs_manual: float | None, fat_manual: float | None) -> tuple[dict, str | None]:
    """Carbs are what's left after protein and 30 % fat; when that's under the session's target, fat goes down,
    not under 20 % of the calories. A goal set by hand wins: only the gap is said."""
    fat = fat_manual or fat_auto_g
    left = lambda f: max(0, (kcal - protein_g * 4 - f * 9) / 4)  # noqa: E731
    carbs_auto = left(fat)
    note = None
    if not fat_manual and carbs_auto < carbs_target_g:
        fat_floor = kcal * FAT_MIN_SHARE / 9
        fat = max(fat_floor, (kcal - protein_g * 4 - carbs_target_g * 4) / 9)
        carbs_auto = left(fat)
    if carbs_manual and carbs_manual < carbs_target_g:
        note = f"Ton objectif de glucides ({round(carbs_manual)} g) est sous le repère de la séance ({carbs_target_g} g)."
    return {"fat_g": round(fat), "carbs_auto_g": round(carbs_auto)}, note


# ---------- safeguards (section 5) ----------
DEFICIT_MAX = 500
DEFICIT_SHARE = 0.15
SHOW_MIN = 100           # a change under 100 kcal isn't shown
LOW_DAYS = 3             # days in a row eating far under the expenditure
LOGGED_MIN = 5           # complete days out of 7 before concluding anything
VERY_LOW_DAYS = 3        # complete days under the resting metabolism, out of 7
RAPID_LOSS = 0.01        # of the body weight per week, over at least two weeks


def deficit_cap(expenditure: float | None) -> float:
    return min(DEFICIT_MAX, DEFICIT_SHARE * expenditure) if expenditure else DEFICIT_MAX


def balance(asked: float, expenditure: float | None, no_deficit: str | None) -> tuple[float, str | None]:
    """The balance used with the coach on: no deficit on protected days, else at most 500 kcal or 15 %."""
    if no_deficit:
        return (max(asked, 0), no_deficit if asked < 0 else None)
    cap = deficit_cap(expenditure)
    if asked < -cap:
        return -round(cap), (f"Déficit limité à {round(cap)} kcal pendant l'entraînement "
                             f"(au plus 500 kcal ou 15 % de ta dépense).")
    return asked, None


def eta(weight: float | None, target: float | None, bal: float, today: date) -> date | None:
    """Date the weight goal is reached at this balance."""
    if not (weight and target and bal < 0 and target < weight):
        return None
    return today + timedelta(days=round((weight - target) * 7700 / -bal))


def protected(today_s: list[dict], tomorrow_s: list[dict], phase: str | None, race_soon: bool) -> str | None:
    """Days without any deficit: the day before and the day of a key or long session, the taper, the race week
    and the recovery after it."""
    key = lambda ss: any(s.get("role") == "cle" or s.get("categorie") in ("longue", "terrain") for s in ss)  # noqa: E731
    if race_soon:
        return "Semaine d'épreuve: pas de déficit."
    if phase == "affutage":
        return "Affûtage: pas de déficit."
    if phase == "recuperation":
        return "Récupération après l'épreuve: pas de déficit."
    if key(today_s):
        return "Séance clé ou longue aujourd'hui: pas de déficit."
    if key(tomorrow_s):
        return "Séance clé ou longue demain: pas de déficit aujourd'hui."
    return None


def low_energy(days: list[dict], today: date) -> bool:
    """days: [{day, eaten, burned, complete}] of the last 7 days before today. True when each of the last 3 complete
    days ate more than the maximum deficit under the expenditure, with at least 5 complete days out of 7.
    An incomplete day concludes nothing: a day without entries is not a day without eating."""
    by = {d["day"]: d for d in days}
    week = [by.get(today - timedelta(days=k)) for k in range(1, 8)]
    complete = [d for d in week if d and d["complete"] and d["burned"]]
    if len(complete) < LOGGED_MIN:
        return False
    last = [by.get(today - timedelta(days=k)) for k in range(1, LOW_DAYS + 1)]
    return all(d and d["complete"] and d["burned"] and d["burned"] - d["eaten"] > deficit_cap(d["burned"])
               for d in last)


def very_low(days: list[dict], bmr: float | None, today: date) -> bool:
    """Eating under the resting metabolism on 3 complete days of the last 7."""
    if not bmr:
        return False
    recent = [d for d in days if today - timedelta(days=7) <= d["day"] < today and d["complete"]]
    return sum(d["eaten"] < bmr for d in recent) >= VERY_LOW_DAYS


def rapid_loss(weights: list[tuple[date, float]], today: date) -> bool:
    """Losing more than 1 % of the body weight a week, measured over at least 14 days of the last 28."""
    pts = sorted((d, kg) for d, kg in weights if today - timedelta(days=28) <= d <= today)
    if len(pts) < 3 or (pts[-1][0] - pts[0][0]).days < 14:
        return False
    per_week = (pts[0][1] - pts[-1][1]) / ((pts[-1][0] - pts[0][0]).days / 7)
    return per_week > RAPID_LOSS * pts[0][1]


# ---------- fuelling (section 6) ----------
WATER_H = 500             # ml/h, as the Jour screen's sport water
WATER_RANGE = (400, 800)
FUEL_TESTS = 3            # long outings to test the plan on


def fuel_plan(duration_s: int, water_ml_h: int = WATER_H, aid_min: list[int] | None = None,
              carbs: bool = True) -> dict:
    """Carbs and water per hour, per 30 min slice and between known aid stations."""
    minutes = duration_s / 60
    d = during(minutes, "dur") if carbs else None
    gh = d["min_gh"] if d else 0
    water = max(WATER_RANGE[0], min(WATER_RANGE[1], water_ml_h))
    slices = []
    t = 0
    while t < minutes:
        end = min(t + 30, minutes)
        share = (end - t) / 60
        slices.append({"from_min": round(t), "to_min": round(end), "carbs_g": round(gh * share),
                       "water_ml": round(water * share / 50) * 50})
        t = end
    legs = []
    marks = [0] + sorted(m for m in (aid_min or []) if 0 < m < minutes) + [minutes]
    for a, b in zip(marks, marks[1:]):
        h = (b - a) / 60
        legs.append({"from_min": round(a), "to_min": round(b), "carbs_g": round(gh * h),
                     "water_ml": round(water * h / 50) * 50})
    return {"duration_s": duration_s, "carbs_gh": gh, "carbs_max_gh": d["max_gh"] if d else 0,
            "carbs_total_g": round(gh * minutes / 60), "water_ml_h": water,
            "water_total_ml": round(water * minutes / 60 / 50) * 50, "slices": slices, "legs": legs,
            "text": d["text"] if d else None}


# ---------- messages (section 7) ----------
def hm(minutes: float) -> str:
    m = round(minutes)
    return f"{m // 60} h" + (f" {m % 60:02d}" if m % 60 else "") if m >= 60 else f"{m} min"


SPORT_TEXT = {"trail": "course", "mtb": "vélo", "renfo": "renfo", "mobilite": "mobilité"}


def session_text(ss: list[dict]) -> str:
    main = max(ss, key=lambda s: s["minutes"])
    return f"{hm(main['minutes'])} de {SPORT_TEXT.get(main['sport'], main['sport'])}"


def messages(today_s: list[dict], tomorrow_s: list[dict], weight: float, numbers: bool, carbs_ok: bool) -> list[str]:
    """Plain sentences; the figures come from the rules above, never from a model."""
    out = []
    if not numbers:
        return out
    for label, ss in (("Aujourd'hui", today_s), ("Demain", tomorrow_s)):
        ss = [s for s in ss if s.get("sport") in ("trail", "mtb")]
        if not ss:
            continue
        if label == "Demain" and not any(s.get("role") == "cle" or s.get("categorie") in ("longue", "terrain")
                                         for s in ss):
            continue
        main = max(ss, key=lambda s: s["minutes"])
        head = f"{label}: {session_text(ss)}."
        if not carbs_ok:
            out.append(head)
            continue
        c = carbs(day_kind(ss), weight)
        d = during(main["minutes"], main.get("intensity", "modere"))
        tail = f", puis {d['text']} pendant la sortie" if d else ""
        out.append(f"{head} Vise {c['target_g']} g de glucides sur la journée{tail}.")
    return out
