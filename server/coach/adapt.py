"""Continuous adaptation of the plan (docs/coach/SPEC-coach-brique-2.md, section 6). Pure functions.

Only the coming days change; the missed volume is never made up. Each change comes with a one-sentence reason.
Planned sessions are dicts: id, day (date), sport, session_type, role, status, minutes, activity_id, note.
Activities: id, sport, sport_type, start, duration_s, elevation_m, rpe, hr_avg, duplicate_of.
"""

from datetime import date, datetime, timedelta

from . import library, load, rules
from .engine import MONTHS, fr, this_monday

DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
SPORTS = ("trail", "mtb")


def _family(session_type: str) -> str:
    sport = library.get(session_type)["sport"]
    return sport if sport in SPORTS else "autre"


def _day(a: dict) -> date:
    return datetime.fromisoformat(a["start"]).date()


def day_text(d: date) -> str:
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}"


def match(planned: list[dict], acts: list[dict], today: date) -> tuple[dict, list[dict]]:
    """Which activity did which planned session. Returns ({session id: (status, activity id)}, unplanned activities).
    Same day and sport first; a key session also matches the day before or after."""
    acts = sorted((a for a in acts if not a.get("duplicate_of")), key=lambda a: a["start"])
    used: set = set()
    out = {}
    order = sorted(planned, key=lambda s: (s["day"], s["role"] not in ("cle", "epreuve")))
    for s in order:
        fam = _family(s["session_type"])
        found = next((a for a in acts if a["id"] not in used and _day(a) == s["day"] and a["sport"] == fam), None)
        if not found and s["role"] in ("cle", "epreuve"):
            found = next((a for a in acts if a["id"] not in used and abs((_day(a) - s["day"]).days) == 1
                          and a["sport"] == fam), None)
        if found:
            used.add(found["id"])
            out[s["id"]] = ("faite", found["id"])
        elif s["day"] < today:
            out[s["id"]] = ("manquee", None)
        else:
            out[s["id"]] = (s["status"] if s["status"] in ("prevue", "adaptee") else "prevue", None)
    first = min((s["day"] for s in planned), default=today)
    unplanned = [a for a in acts if a["id"] not in used and first <= _day(a) <= today]
    return out, unplanned


def _hard(s: dict) -> bool:
    return library.get(s["session_type"])["legs_hard"]


def move_missed_keys(sessions: list[dict], today: date, caps: dict) -> tuple[list[dict], list[str]]:
    """A key session missed this week moves to a later day of the week when 48 h are respected, else it is given up.
    Returns (new sessions to add, reasons)."""
    monday = this_monday(today)
    week = [s for s in sessions if monday <= s["day"] <= monday + timedelta(days=6)]
    new, reasons = [], []
    for s in sorted(week, key=lambda s: s["day"]):
        if s["status"] != "manquee" or s["role"] != "cle" or s.get("moved") or (s.get("note") or "").startswith("déplacée"):
            continue
        t = library.get(s["session_type"])
        hard = [x["day"] for x in week + new if x is not s and x["status"] != "manquee" and _hard(x)]
        cands = []
        for k in range((today - monday).days, 7):
            d = monday + timedelta(days=k)
            if d < today:
                continue
            busy = [x for x in week + new if x["day"] == d and x["status"] != "manquee"]
            if any(x["sport"] in SPORTS for x in busy):
                continue
            if caps[d.weekday()] - sum(x["minutes"] for x in busy) < t["duree_min"]:
                continue
            if _hard(s) and any(abs((d - h).days) < rules.HARD_GAP_DAYS for h in hard):
                continue
            cands.append(d)
        s["moved"] = True
        if cands:
            d = cands[0]
            minutes = min(s["minutes"], caps[d.weekday()] - sum(x["minutes"] for x in week + new if x["day"] == d))
            new.append({**s, "id": None, "day": d, "minutes": minutes, "status": "adaptee", "activity_id": None,
                        "note": f"déplacée du {DAYS[s['day'].weekday()]}", "moved": True})
            reasons.append(f"Séance « {t['nom']} » manquée {DAYS[s['day'].weekday()]}: déplacée au "
                           f"{DAYS[d.weekday()]}, 48 h après ta dernière séance dure.")
        else:
            reasons.append(f"Séance « {t['nom']} » manquée {DAYS[s['day'].weekday()]}: pas de jour libre à 48 h "
                           "d'une autre séance dure cette semaine, elle est abandonnée. Rien à rattraper.")
    return new, reasons


def after_unplanned(sessions: list[dict], unplanned: list[dict], today: date, hrmax: int | None,
                    handled: set) -> tuple[list[dict], list[str], list[int]]:
    """An activity outside the plan: its load counts and the 3 following days are lightened (a hard session within
    48 h becomes easy, the next session is shortened). Returns (changed sessions, reasons, activity ids handled)."""
    changed, reasons, done = [], [], []
    for a in unplanned:
        d = _day(a)
        if a["id"] in handled or a["sport"] not in SPORTS + ("autre",) or (today - d).days > 3:
            continue
        rpe, _ = load.rpe_of(a, hrmax)
        minutes = a["duration_s"] / 60
        hard = rpe >= 7 or (a["sport"] in SPORTS and minutes >= 90)
        if a["sport"] == "autre" and not hard:
            done.append(a["id"])
            continue
        touched = []
        nxt = sorted((s for s in sessions if d < s["day"] <= d + timedelta(days=3) and s["day"] >= today
                      and s["status"] in ("prevue", "adaptee") and s["role"] != "epreuve"), key=lambda s: s["day"])
        shortened = False
        for s in nxt:
            t = library.get(s["session_type"])
            if hard and _hard(s) and (s["day"] - d).days < rules.HARD_GAP_DAYS and s["sport"] in SPORTS:
                easy = library.get(f"{s['sport']}_endurance")
                s.update(session_type=easy["id"], role="soutien", minutes=min(s["minutes"], easy["duree_max"]),
                         note="allégée après ta séance non prévue")
                touched.append(s)
            elif hard and _hard(s) and (s["day"] - d).days < rules.HARD_GAP_DAYS and s["session_type"] == "renfo_jambes":
                s.update(session_type="renfo_gainage", note="allégée après ta séance non prévue")
                touched.append(s)
            elif s["sport"] in SPORTS and not shortened:
                cut = min(s["minutes"] - t["duree_min"], round(minutes / 2))
                if cut > 0:
                    s.update(minutes=s["minutes"] - cut, note="raccourcie après ta séance non prévue")
                    touched.append(s)
                shortened = True
        done.append(a["id"])
        if touched:
            changed += touched
            what = {"trail": "de course", "mtb": "de vélo", "autre": ""}[a["sport"]]
            reasons.append(f"Séance {what} non prévue {DAYS[d.weekday()]} ({fr(minutes / 60, 1)} h): sa charge est "
                           "comptée, les jours suivants sont allégés.".replace("Séance  non", "Séance non"))
    return changed, reasons, done


def monday_review(planned_weeks: dict, done_weeks: dict, today: date, hard_rpe: list[tuple[float, float]],
           load_signal: dict, paused_weeks: set) -> tuple[dict, list[str]]:
    """Adaptations decided on Monday for the coming week. planned_weeks / done_weeks: {Monday: {sport: minutes}};
    hard_rpe: (felt, planned) RPE of the last completed sessions with a known RPE, newest last.
    Returns (override for this Monday, reasons)."""
    m = this_monday(today)
    ov, reasons = {}, []
    # missed weeks: none of the planned sports done
    missed, w = 0, m - timedelta(weeks=1)
    while w in planned_weeks and sum(planned_weeks[w].values()) > 0 and w not in paused_weeks \
            and sum(done_weeks.get(w, {}).values()) == 0:
        missed, w = missed + 1, w - timedelta(weeks=1)
    if missed:
        factor = rules.MISSED_ONE if missed == 1 else rules.MISSED_MORE
        last = {}
        for s in SPORTS:
            real = [done_weeks[x][s] for x in sorted(done_weeks, reverse=True)
                    if x < m and done_weeks[x].get(s, 0) > 0 and (m - x).days <= 7 * 8]
            last[s] = real[0] if real else 0.0
        ov["cap"] = {s: round(factor * v) for s, v in last.items()}
        pct = round(factor * 100)
        reasons.append(f"Semaine manquée: reprise à {pct} % de ton dernier volume réel, sans rattrapage." if missed == 1
                       else f"{missed} semaines manquées: reprise à {pct} % de ton dernier volume réel, sans rattrapage. "
                            "Le verdict de tes objectifs est recalculé.")
    # felt harder than planned, twice in a row
    if len(hard_rpe) >= 2 and all(f >= p + rules.HARDER_RPE for f, p in hard_rpe[-2:]):
        ov["cut"] = rules.HARDER_CUT
        reasons.append("Tes deux dernières séances ont été bien plus dures que prévu: la semaine est allégée de 15 %.")
    # fast load increase
    sig = load_signal.get("signal")
    if sig in ("alleger", "retirer"):
        ov["cut"] = min(ov.get("cut", 1.0), rules.LOAD_CUT)
        if sig == "retirer":
            ov["easy_from"], ov["easy_to"] = today.isoformat(), (today + timedelta(days=2)).isoformat()
        reasons.append(load.SIGNAL_TEXT[sig].format(r=fr(load_signal["ratio"], 2)))
    return ov, reasons
