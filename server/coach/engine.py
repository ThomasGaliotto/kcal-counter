"""Coach engine: level per sport, projection to a race, verdict. Pure functions, no database, no network;
today's date is always passed in (docs/coach/SPEC-coach-brique-1.md, sections 4 to 6).

Activities are dicts in the internal format (see importer.py): sport, start, duration_s, distance_m, elevation_m,
duplicate_of. Volumes are in the sport's unit: km-effort for trail (km + D+ / 100), hours for mtb.
"""

import math
from datetime import date, datetime, timedelta

from . import rules

LEVELS = {"realiste": "Réaliste", "risque": "Risqué", "deconseille": "Déconseillé"}
FACTORS = {"weeks": "le temps restant", "long": "ta sortie longue actuelle", "volume": "ton volume actuel",
           "ceiling": "tes disponibilités"}


def fr(x: float, digits: int = 1) -> str:
    """French number: 33 or 4,4."""
    x = round(x, digits)
    return str(int(x)) if x == int(x) else f"{x:.{digits}f}".replace(".", ",")


def amount(act: dict, sport: str) -> float:
    """An activity in its sport's unit."""
    if sport == "trail":
        return act["distance_m"] / 1000 + act["elevation_m"] / 100
    return act["duration_s"] / 3600


def this_monday(today: date) -> date:
    return today - timedelta(days=today.weekday())


def weekly(acts: list[dict], sport: str, today: date, weeks: int) -> list[float]:
    """Volume of each of the last `weeks` full weeks, newest first."""
    monday = this_monday(today)
    out = [0.0] * weeks
    for a in acts:
        if a["sport"] != sport or a.get("duplicate_of"):
            continue
        k = (monday - datetime.fromisoformat(a["start"]).date()).days
        if k > 0 and (k - 1) // 7 < weeks:
            out[(k - 1) // 7] += amount(a, sport)
    return out


def history_weeks(acts: list[dict], today: date) -> int:
    """Full weeks covered by the data, from the week of the first activity (any sport) to last week."""
    starts = [datetime.fromisoformat(a["start"]).date() for a in acts if not a.get("duplicate_of")]
    if not starts:
        return 0
    first = this_monday(min(starts))
    return max(0, min(rules.BILAN_WEEKS, (this_monday(today) - first).days // 7))


def bilan(acts: list[dict], sport: str, today: date) -> dict:
    vols = weekly(acts, sport, today, rules.BILAN_WEEKS)
    mean = lambda xs: sum(xs) / len(xs) if xs else 0.0  # noqa: E731
    recent, before = mean(vols[:rules.VOLUME_WEEKS]), mean(vols[rules.VOLUME_WEEKS:2 * rules.VOLUME_WEEKS])
    long_from = this_monday(today) - timedelta(weeks=rules.LONG_WEEKS)
    mine = [a for a in acts if a["sport"] == sport and not a.get("duplicate_of")]
    longs = [amount(a, sport) for a in mine
             if long_from <= datetime.fromisoformat(a["start"]).date() < this_monday(today)]
    active = sum(v > 0 for v in vols)
    hist = history_weeks(acts, today)
    if before > 0:
        ratio = recent / before
        trend = "hausse" if ratio > rules.TREND_UP else "baisse" if ratio < rules.TREND_DOWN else "stable"
    else:
        ratio, trend = None, "indeterminee"
    high_hist, high_active = rules.CONFIDENCE_HIGH
    confidence = ("haute" if hist >= high_hist and active >= high_active
                  else "moyenne" if hist >= rules.CONFIDENCE_MEDIUM else "basse")
    # trail: km-effort per hour measured on the history, for the ceiling from the available hours
    hours = sum(a["duration_s"] for a in mine) / 3600
    per_hour = (sum(amount(a, sport) for a in mine) / hours) if sport == "trail" and hours > 0 else None
    return {"sport": sport, "unit": rules.SPORTS[sport]["unit"], "weekly_volume": round(recent, 2),
            "long_outing": round(max(longs, default=0.0), 2), "active_weeks": active, "history_weeks": hist,
            "trend": trend, "trend_ratio": round(ratio, 2) if ratio is not None else None,
            "confidence": confidence, "effort_per_hour": round(per_hour, 2) if per_hour else None,
            "weeks": [round(v, 2) for v in vols]}


def ceiling(sport: str, max_hours_week: float | None, level: dict | None = None) -> float:
    """Weekly volume the available time allows (infinite when not given)."""
    if not max_hours_week:
        return math.inf
    if sport == "mtb":
        return max_hours_week
    per_hour = (level or {}).get("effort_per_hour") or rules.SPORTS["trail"]["effort_per_hour"]
    return max_hours_week * per_hour


def demand(sport: str, distance_m: float, elevation_m: float) -> float:
    km = distance_m / 1000
    if sport == "trail":
        return km + elevation_m / 100
    p = rules.SPORTS["mtb"]
    return km / p["kmh"] + elevation_m / p["climb_m_per_h"]


def progression_weeks(today: date, race: date, sport: str) -> int:
    return max(0, (race - today).days // 7 - rules.SPORTS[sport]["taper_weeks"])


def project(sport: str, volume: float, long: float, ceil: float, weeks: int) -> float:
    """Best long outing reachable before the taper (section 5)."""
    p = rules.SPORTS[sport]
    v = min(max(volume, p["volume_min"]), ceil)
    lo = max(long, p["long_min"])
    best = lo
    for s in range(1, weeks + 1):
        if s % p["recovery_every"] == 0:
            continue  # lighter week, no progression
        v = min(v * (1 + p["volume_growth"]), ceil)
        lo = max(lo, min(lo * (1 + p["long_growth"]), v * p["long_share_max"]))
        best = max(best, lo)
    return best


def level_of(ratio: float) -> str:
    return "realiste" if ratio >= rules.REALISTIC else "risque" if ratio >= rules.RISKY else "deconseille"


def verdict(level: dict, event: dict, max_hours_week: float | None, today: date) -> dict:
    """event: {sport, day (date), distance_m, elevation_m}. ValueError for a race already past."""
    sport, race = event["sport"], event["day"]
    if race <= today:
        raise ValueError("La date de l'épreuve est passée")
    unit = rules.SPORTS[sport]["unit"]
    need = demand(sport, event["distance_m"], event["elevation_m"])
    if need <= 0:
        raise ValueError("Indique la distance de l'épreuve")
    weeks = progression_weeks(today, race, sport)
    ceil = ceiling(sport, max_hours_week, level)
    vol, lo = level["weekly_volume"], level["long_outing"]
    best = project(sport, vol, lo, ceil, weeks)
    ratio = best / need
    lvl = level_of(ratio)

    # limiting factor: the one that, made 25 % better, improves the ratio the most
    tries = {"weeks": project(sport, vol, lo, ceil, math.ceil(weeks * rules.RELAX)),
             "long": project(sport, vol, lo * rules.RELAX, ceil, weeks),
             "volume": project(sport, vol * rules.RELAX, lo, ceil, weeks),
             "ceiling": project(sport, vol, lo, ceil * rules.RELAX, weeks)}
    gains = {k: v - best for k, v in tries.items()}
    limiting = max(gains, key=gains.get) if max(gains.values()) > 1e-9 else None

    if sport == "trail":
        reach = f"Ta sortie longue pourrait atteindre {fr(best, 1)} km-effort sur les {fr(need, 1)} du parcours."
    else:
        reach = f"Ta sortie longue pourrait atteindre {fr(best, 1)} h sur les {fr(need, 1)} h estimées de l'épreuve."
    reasons = [reach]
    if limiting:
        reasons.append(f"Facteur limitant: {FACTORS[limiting]}.")
    if weeks == 0:
        reasons.append("Moins de 3 semaines de préparation: aucun progrès n'est compté, ton niveau actuel sert de base.")
    if not max_hours_week:
        reasons.append("Disponibilités non renseignées: le verdict suppose que le temps ne te limite pas.")
    provisional = level["confidence"] == "basse"
    if provisional:
        reasons.append("Historique trop court: verdict provisoire. Importe ton historique, "
                       "sinon fais une séance test de 30 min facile.")

    alternative = None
    if lvl == "deconseille":
        # a shorter race of the same profile that would be realistic, and the first date where this one would be
        km = event["distance_m"] / 1000 * (best / rules.REALISTIC) / need
        later = next((k for k in range(1, rules.ALT_MAX_WEEKS + 1)
                      if project(sport, vol, lo, ceil, weeks + k) / need >= rules.REALISTIC), None)
        alternative = {"distance_km": round(km, 1),
                       "date": (race + timedelta(weeks=later)).isoformat() if later else None}
    answer = {"realiste": "Plan complet possible.", "risque": "Objectif « finir »: vise d'abord l'arrivée.",
              "deconseille": "Une distance plus courte ou une date plus lointaine serait plus raisonnable."}[lvl]
    return {"level": lvl, "label": LEVELS[lvl], "ratio": round(ratio, 2), "projected_long": round(best, 1),
            "demand": round(need, 2), "unit": unit, "weeks": weeks,
            "ceiling": round(ceil, 1) if ceil != math.inf else None,
            "limiting": limiting, "provisional": provisional, "answer": answer,
            "reasons": reasons, "alternative": alternative, "rules_version": rules.VERSION}


# ---------- weekly follow-up (section 7) ----------
STATUSES = ["dans_les_temps", "a_surveiller", "a_risque", "compromis"]  # by severity
STATUS_LABEL = {"dans_les_temps": "dans les temps", "a_surveiller": "à surveiller", "a_risque": "objectif à risque",
                "compromis": "objectif compromis", "en_pause": "en pause", "synchro": "à synchroniser"}


def trajectory(sport: str, volume: float, ceil: float, start_monday: date, weeks: int) -> list[tuple[date, float]]:
    """Expected volume of each progression week, from the week starting on start_monday.
    Same growth as the projection; a lighter week expects 70 % of the current volume."""
    p = rules.SPORTS[sport]
    v = min(max(volume, p["volume_min"]), ceil)
    out = []
    for s in range(1, weeks + 1):
        if s % p["recovery_every"] == 0:
            expected = v * rules.LIGHT_WEEK_SHARE
        else:
            v = min(v * (1 + p["volume_growth"]), ceil)
            expected = v
        out.append((start_monday + timedelta(weeks=s - 1), round(expected, 2)))
    return out


def realized(acts: list[dict], sport: str, today: date, weeks: int = rules.BILAN_WEEKS) -> dict[date, float]:
    """Volume done each full week, by Monday."""
    monday = this_monday(today)
    return {monday - timedelta(weeks=k + 1): v for k, v in enumerate(weekly(acts, sport, today, weeks))}


def follow_up(expected: dict[date, float], done: dict[date, float], today: date, start_level: str,
              current_level: str | None, sync_ok: bool, paused: bool) -> dict:
    """Status of a race's preparation. The most severe status wins; nothing is concluded during a pause
    or on stale data; under 3 weeks of follow-up, adherence alone never makes it "at risk"."""
    if paused:
        return {"status": "en_pause", "adherence": None, "done": None, "expected": None, "weeks": 0, "empty_weeks": []}
    if not sync_ok:
        return {"status": "synchro", "adherence": None, "done": None, "expected": None, "weeks": 0, "empty_weeks": []}
    monday = this_monday(today)
    recent = [monday - timedelta(weeks=k) for k in range(1, rules.FOLLOW_WEEKS + 1)]
    weeks = [w for w in recent if w in expected]
    exp = sum(expected[w] for w in weeks)
    real = sum(done.get(w, 0.0) for w in weeks)
    adherence = real / exp if exp > 0 else None
    status = "dans_les_temps"
    if adherence is not None:
        status = ("dans_les_temps" if adherence >= rules.ON_TRACK else "a_surveiller" if adherence >= rules.WATCH
                  else "a_risque")
        if status == "a_risque" and len(weeks) < rules.FOLLOW_WEEKS:
            status = "a_surveiller"  # too early to call it at risk on adherence
    empty = [w for w in weeks if done.get(w, 0.0) <= 0]
    if empty:
        status = max(status, "a_surveiller", key=STATUSES.index)
    if start_level == "realiste" and current_level in ("risque", "deconseille"):
        status = max(status, "a_risque", key=STATUSES.index)
    if current_level == "deconseille" and start_level != "deconseille":
        status = "compromis"
    return {"status": status, "adherence": round(adherence, 2) if adherence is not None else None,
            "done": round(real, 1), "expected": round(exp, 1), "weeks": len(weeks),
            "empty_weeks": [w.isoformat() for w in empty]}


SPORT_NAME = {"trail": "course", "mtb": "vélo"}


def remark_text(name: str, sport: str, fu: dict, alt_km: float | None = None, causes: list[str] | None = None) -> str:
    """The race, the figures, the consequence, the next step. Never asks to make up for missed volume."""
    unit = rules.SPORTS[sport]["unit"]
    head = f"{name}: {STATUS_LABEL[fu['status']]}."
    if fu["weeks"]:
        n = fu["weeks"]
        span = "ces 3 dernières semaines" if n == 3 else "la semaine dernière" if n == 1 else f"ces {n} dernières semaines"
        fact = f"Tu as fait {fr(fu['done'])} {unit} sur les {fr(fu['expected'])} prévus {span}."
    else:
        fact = ""
    if fu["empty_weeks"] and fu["status"] == "a_surveiller" and (fu["adherence"] or 0) >= rules.WATCH:
        first = date.fromisoformat(fu["empty_weeks"][0])
        fact += f" Aucune séance de {SPORT_NAME[sport]} la semaine du {first.day} {MONTHS[first.month - 1]}."
    consequence = {
        "dans_les_temps": "Tu es de nouveau dans le rythme prévu.",
        "a_surveiller": "Si ça continue, ta sortie longue risque d'être un peu courte le jour J.",
        "a_risque": "À ce rythme, ta sortie longue sera trop courte.",
        "compromis": "Avec ton niveau actuel, l'épreuve n'est plus réaliste à cette date.",
    }[fu["status"]]
    action = {
        "dans_les_temps": "Continue comme ça.",
        "a_surveiller": "Tu peux reprendre progressivement cette semaine, sans chercher à rattraper.",
        "a_risque": "Tu peux reprendre progressivement cette semaine"
                    + (f" ou viser une distance d'environ {fr(alt_km, 0)} km." if alt_km else "."),
        "compromis": ("Tu peux viser une distance d'environ " + fr(alt_km, 0) + " km, " if alt_km else "Tu peux ")
                     + "passer l'épreuve en priorité B ou C, ou choisir une autre date.",
    }[fu["status"]]
    if causes and fu["status"] == "a_surveiller" and (fu["adherence"] is None or fu["adherence"] >= rules.ON_TRACK) \
            and not fu["empty_weeks"]:
        consequence, action = " ".join(causes), ""  # the volume is fine: the remark is about its content
    elif causes:
        fact = f"{fact} {' '.join(causes)}"
    return " ".join(x for x in (head, fact.strip(), consequence, action) if x)


MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre"]


# ---------- races prepared together (trail and bike in the same season) ----------
def hm_text(minutes: float) -> str:
    """2 h 30, 45 min."""
    m = int(round(minutes / 15) * 15) if minutes >= 60 else int(round(minutes))
    h, r = divmod(m, 60)
    return f"{h} h {r:02d}" if h and r else f"{h} h" if h else f"{r} min"


def plan_verdict(v: dict, event: dict, best_min: float, eph: float, limited: bool) -> dict:
    """The verdict of a race prepared after another A race, from the longest session the plan gives it.
    v: the brique 1 verdict (same race, from today); best_min: longest planned session of the race's sport
    in its preparation; limited: the days available shorten its preparation."""
    sport = event["sport"]
    need = v["demand"]
    best = best_min / 60 * eph if sport == "trail" else best_min / 60
    ratio = best / need
    lvl = level_of(ratio)
    what = "ta sortie longue" if sport == "trail" else "ta sortie VTT la plus longue"
    unit = "km-effort" if sport == "trail" else "h"
    where = "du parcours" if sport == "trail" else "estimées de l'épreuve"
    reach = (f"D'après ton plan (course et vélo ensemble), {what} atteindra {fr(best, 1)} {unit} "
             f"sur les {fr(need, 1)} {where}.")
    reasons = [reach] + [r for r in v["reasons"][1:] if not r.startswith(("Facteur limitant", "Disponibilités non"))]
    limiting = "ceiling" if limited else v["limiting"]
    if limiting:
        reasons.insert(1, f"Facteur limitant: {FACTORS[limiting]}.")
    alternative = None
    if lvl == "deconseille":
        alternative = {"distance_km": round(event["distance_m"] / 1000 * (best / rules.REALISTIC) / need, 1), "date": None}
    answer = {"realiste": "Plan complet possible.", "risque": "Objectif « finir »: vise d'abord l'arrivée.",
              "deconseille": "Une distance plus courte ou une date plus lointaine serait plus raisonnable."}[lvl]
    return {**v, "level": lvl, "label": LEVELS[lvl], "ratio": round(ratio, 2), "projected_long": round(best, 1),
            "limiting": limiting, "answer": answer, "reasons": reasons, "alternative": alternative, "basis": "plan"}


SPORT_LONG = {"trail": "la course à pied", "mtb": "le VTT"}
SPORT_LONG_CAP = {"trail": "La course à pied", "mtb": "Le VTT"}
SPORT_ONE = {"trail": "une sortie course", "mtb": "une sortie VTT"}


def directions(event: dict, block: dict | None, later: dict | None, need_min: float | None, limited: bool,
               days_given: bool) -> list[str]:
    """What to aim at, as the plan does it: which sport to lengthen, which to keep, and what the days available
    must allow. block: the race prepared now; later: the next A race in the other sport."""
    out = []

    def keep(sport):
        return f"au moins {SPORT_ONE[sport]} par semaine"

    if block and block["id"] == event["id"]:
        line = f"Jusqu'à « {event['name']} »: allonge {SPORT_LONG[event['sport']]}"
        out.append(line + (f" et garde {keep(later['sport'])}: elle prépare « {later['name']} »." if later else "."))
    elif block and block["sport"] != event["sport"]:
        out.append(f"Jusqu'à « {block['name']} »: allonge {SPORT_LONG[block['sport']]} et garde {keep(event['sport'])}. "
                   f"Ensuite {SPORT_LONG[event['sport']]} prend le relais pour « {event['name']} ».")
    if limited and need_min:
        need = f"« {event['name']} » demande des sorties d'environ {hm_text(need_min)}"
        if days_given:
            out.append(f"{need}: tes jours disponibles écourtent les séances. Libère plus de temps sur 1 ou 2 jours, "
                       "surtout le week-end.")
        else:
            out.append(f"{need}. Indique tes jours disponibles (⏱️ Disponibilités): sans eux, le coach compte "
                       "1 h 15 par jour en semaine et 4 h le week-end, et ça limite la préparation.")
    return out
