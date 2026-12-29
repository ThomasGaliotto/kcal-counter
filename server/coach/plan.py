"""Plan engine (docs/coach/SPEC-coach-brique-2.md, sections 3 and 4): phases from the A races, then the weeks and
their sessions. Pure functions, no database, no network.

Volumes are planned in minutes per sport (the brique 1 growth caps are percentages, so they apply the same way).
Events are dicts: id, name, sport, day (date), priority, distance_m, elevation_m.
"""

import math
from datetime import date, timedelta

from . import library, rules
from .engine import demand, this_monday

OTHER = {"trail": "mtb", "mtb": "trail"}
DAY, WEEK = timedelta(days=1), timedelta(weeks=1)
PHASE_LABEL = {"transition": "Transition", "base": "Base", "specifique": "Spécifique", "affutage": "Affûtage",
               "recuperation": "Récupération", "entretien": "Entretien"}
PROGRESSION = ("transition", "base", "specifique")


def rnd(x: float) -> int:
    """Rounding half up, like the spec's tables (Python's round is banker's rounding)."""
    return math.floor(x + 0.5)


# ---------- phases (section 3) ----------
def phases(events: list[dict], start: date) -> dict:
    """Backwards from each A race. Returns {phases, conflicts, warnings}; an A race too close to the previous one
    is left out (conflict: the user chooses which one becomes B, never the coach)."""
    m0 = this_monday(start)
    a_races = sorted((e for e in events if e["priority"] == "A" and e["day"] >= m0), key=lambda e: (e["day"], e["id"]))
    out, conflicts, warnings = [], [], []
    prep, prev, block = m0, None, 0
    for ev in a_races:
        race_m = this_monday(ev["day"])
        total = (race_m - prep).days // 7 + 1
        transition = rules.TRANSITION_WEEKS if prev and prev["sport"] != ev["sport"] else 0
        rest = total - rules.TAPER_WEEKS - transition
        cut = 0
        if rest < rules.MIN_PREP_WEEKS and transition:
            cut = min(transition, rules.MIN_PREP_WEEKS - rest)
            transition, rest = transition - cut, rest + cut
        taper = rules.TAPER_WEEKS
        if rest <= 0:
            if prev:
                conflicts.append({"events": [prev["id"], ev["id"]], "text":
                                  f"« {prev['name']} » et « {ev['name']} » sont deux objectifs A trop proches pour deux "
                                  "préparations. Choisis celui qui passe en priorité B."})
                continue
            taper, rest = max(1, total), 0
            warnings.append(f"« {ev['name']} » arrive dans moins de 4 semaines: le plan se limite à l'affûtage.")
        elif rest < rules.MIN_PREP_WEEKS:
            warnings.append(f"Préparation de « {ev['name']} » écourtée: {rest} semaine{'s' if rest > 1 else ''} "
                            "avant l'affûtage.")
        elif cut:
            warnings.append(f"Transition vers « {ev['name']} » réduite à {transition} semaine{'s' if transition > 1 else ''}.")
        spec = min(rules.SPECIFIC_MAX, rnd(rest * rules.SPECIFIC_SHARE))
        cursor = prep
        for typ, n in (("transition", transition), ("base", rest - spec), ("specifique", spec), ("affutage", taper)):
            if n > 0:
                end = ev["day"] if typ == "affutage" else cursor + timedelta(weeks=n) - DAY
                out.append({"type": typ, "start": cursor, "end": end, "sport": ev["sport"], "event_id": ev["id"],
                            "weeks": n, "block": block})
                cursor += timedelta(weeks=n)
        rec = race_m + WEEK
        out.append({"type": "recuperation", "start": rec, "end": rec + timedelta(weeks=rules.RECOVERY_WEEKS) - DAY,
                    "sport": ev["sport"], "event_id": ev["id"], "weeks": rules.RECOVERY_WEEKS, "block": block})
        prep, prev, block = rec + timedelta(weeks=rules.RECOVERY_WEEKS), ev, block + 1
    sport = prev["sport"] if prev else None
    out.append({"type": "entretien", "start": prep, "end": prep + timedelta(weeks=rules.MAINTENANCE_WEEKS) - DAY,
                "sport": sport, "event_id": None, "weeks": rules.MAINTENANCE_WEEKS, "block": block})
    return {"phases": out, "conflicts": conflicts, "warnings": warnings}


def signature(phase_list: list[dict]) -> list:
    """What makes two phase lists the same (a change needs the user's confirmation)."""
    return [(p["type"], str(p["start"]), str(p["end"]), p["sport"], p["event_id"]) for p in phase_list]


def prep_start(phase_list: list[dict], event_id: int) -> date | None:
    """Start of the preparation of an A race (its first phase)."""
    starts = [p["start"] for p in phase_list if p["event_id"] == event_id and p["type"] != "recuperation"]
    return min(starts) if starts else None


def phase_of(phase_list: list[dict], monday: date) -> dict | None:
    for p in phase_list:
        if p["start"] <= monday <= this_monday(p["end"]):
            return p
    return None


# ---------- races ----------
def race_minutes(ev: dict, eph: float) -> int:
    need = demand(ev["sport"], ev["distance_m"], ev["elevation_m"])
    return rnd(need / eph * 60) if ev["sport"] == "trail" else rnd(need * 60)


def b_easy_days(ev: dict, eph: float) -> int:
    """3 to 7 easy days after a B race, by its length (an hour and a half per easy day)."""
    lo, hi = rules.B_EASY_DAYS
    return max(lo, min(hi, math.ceil(race_minutes(ev, eph) / 90)))


# ---------- weeks (section 4) ----------
def _floor(sport: str, eph: float) -> float:
    p = rules.SPORTS[sport]
    return p["volume_min"] / eph * 60 if sport == "trail" else p["volume_min"] * 60


def _long_floor(sport: str, eph: float) -> float:
    p = rules.SPORTS[sport]
    return p["long_min"] / eph * 60 if sport == "trail" else p["long_min"] * 60


def _share(ph: dict, week_index: int) -> float:
    if ph["type"] == "transition":
        lo, hi = rules.TRANSITION_SHARE
        return lo + (hi - lo) * (week_index / (ph["weeks"] - 1) if ph["weeks"] > 1 else 1)
    return rules.SHARE[ph["type"]]


def _session(type_id: str, minutes: float, role: str, **extra) -> dict:
    t = library.get(type_id)
    return {"type": type_id, "sport": t["sport"], "minutes": rnd(minutes), "role": role, "elevation": None,
            "event_id": None, "note": None, **extra}


def _easy_type(sport: str) -> str:
    return f"{sport}_endurance"


def _compose(ph: dict, t: dict, long_min: float, dom: str, light: bool, week_no: int, terrain: bool,
             keys_out: int) -> list[dict]:
    """Sessions of a week, not placed yet: long outing, key sessions, easy volume, strength."""
    out = []
    for sport, minutes in t.items():
        if minutes <= 0:
            continue
        left = minutes
        if sport == dom:
            typ = "trail_terrain" if terrain and sport == "trail" else f"{sport}_longue"
            if ph["type"] in rules.LONG_PHASES and long_min >= library.get(typ)["duree_min"]:
                out.append(_session(typ, long_min, "cle"))
                left -= long_min
            n_keys = max(0, rules.KEYS[ph["type"]] - keys_out)
            for k in range(n_keys):
                kinds = rules.KEY_TYPES[sport][ph["type"]]
                kt = library.get(kinds[(week_no + k) % len(kinds)])
                km = kt["duree_min"] if light or ph["type"] == "affutage" else min(kt["duree_max"], max(kt["duree_min"], minutes * rules.KEY_SHARE))
                if left - km < 0:
                    break
                out.append(_session(kt["id"], km, "cle"))
                left -= km
        easy = library.get(_easy_type(sport))
        if left >= easy["duree_min"]:
            n = max(1, rnd(left / rules.EASY_TYPICAL[sport]))
            while n > 1 and left / n < easy["duree_min"]:
                n -= 1
            n = max(n, math.ceil(left / easy["duree_max"]))
            role = "soutien" if sport == dom else "entretien"
            out += [_session(easy["id"], left / n, role) for _ in range(n)]
        elif left > 0:  # too short for a session of its own: added to one of the sport (never the long outing)
            mine = [s for s in out if s["sport"] == sport and library.get(s["type"])["categorie"] not in ("longue", "terrain")]
            for s in sorted(mine, key=lambda s: library.get(s["type"])["intensite"] != "facile"):
                room = library.get(s["type"])["duree_max"] - s["minutes"]
                if room > 0:
                    s["minutes"] += rnd(min(room, left))
                    break
    for rid in rules.RENFO[ph["type"]]:
        r = library.get(rid)
        out.append(_session(rid, r["duree_min"] + (r["duree_max"] - r["duree_min"]) // 3, "soutien" if rid != "mobilite" else "entretien"))
    return out


def _easy_ratio(sessions: list[dict]) -> float:
    """Share of the running and cycling time at an easy intensity (strength and races aside)."""
    mine = [s for s in sessions if s["role"] != "epreuve" and s["sport"] in OTHER]
    total = sum(s["minutes"] for s in mine)
    hard = sum(s["minutes"] * library.get(s["type"])["hard_share"] for s in mine)
    return 1 - hard / total if total else 1.0


def _balance(sessions: list[dict]) -> list[dict]:
    """About 80 % of the time easy: shorten the key sessions, then turn them into easy ones."""
    keys = [s for s in sessions if s["role"] == "cle" and library.get(s["type"])["hard_share"] > 0
            and library.get(s["type"])["categorie"] not in ("longue", "terrain")]
    for s in keys:
        if _easy_ratio(sessions) >= rules.EASY_SHARE_MIN - rules.EASY_SHARE_TOL:
            return sessions
        s["minutes"] = library.get(s["type"])["duree_min"]
    for s in reversed(keys):
        if _easy_ratio(sessions) >= rules.EASY_SHARE_MIN - rules.EASY_SHARE_TOL:
            break
        s.update(type=_easy_type(s["sport"]), role="soutien", note="allégée: trop d'intensité dans la semaine")
    return sessions


def _legs_hard(s: dict) -> bool:
    return library.get(s["type"])["legs_hard"]


def _place(sessions: list[dict], monday: date, caps: dict, hard_dates: list[date], no_hard: set,
           from_day: date) -> tuple[list[dict], list[dict]]:
    """Put each session on a day: races first, then long outing, hard sessions 48 h apart, easy volume, strength.
    Returns (placed, dropped)."""
    days = [monday + timedelta(days=k) for k in range(7)]
    days = [d for d in days if d >= from_day]
    used = {d: 0 for d in days}
    sport_on = {d: False for d in days}
    extra_on = {d: False for d in days}
    hard = list(hard_dates)
    placed, dropped = [], []

    def free(d):
        return caps[d.weekday()] - used[d]

    def ok_hard(d):
        return d not in no_hard and all(abs((d - h).days) >= rules.HARD_GAP_DAYS for h in hard)

    def put(s, d, minutes):
        s = {**s, "day": d, "minutes": rnd(minutes)}
        used[d] += s["minutes"]
        if s["sport"] in OTHER:
            sport_on[d] = True
        else:
            extra_on[d] = True
        if _legs_hard(s):
            hard.append(d)
        placed.append(s)

    races = [s for s in sessions if s["role"] == "epreuve"]
    for s in races:
        if s["day"] in used:
            put(s, s["day"], s["minutes"])
        else:
            hard.append(s["day"])
    order = ([s for s in sessions if s["role"] == "cle" and library.get(s["type"])["categorie"] in ("longue", "terrain")]
             + [s for s in sessions if s["role"] == "cle" and library.get(s["type"])["categorie"] not in ("longue", "terrain")]
             + sorted([s for s in sessions if s["role"] in ("soutien", "entretien") and s["sport"] in OTHER],
                      key=lambda s: -s["minutes"])
             + [s for s in sessions if s["sport"] not in OTHER])
    for s in order:
        t = library.get(s["type"])
        is_sport = s["sport"] in OTHER
        cands = [d for d in days if (not sport_on[d] if is_sport else not extra_on[d]) and free(d) >= t["duree_min"]]
        if _legs_hard(s):
            cands = [d for d in cands if ok_hard(d)]
        if not cands and s["type"] == "renfo_jambes":
            s = {**s, "type": "renfo_gainage"}
            cands = [d for d in days if not extra_on[d] and free(d) >= library.get("renfo_gainage")["duree_min"]]
        if not cands and s["role"] == "cle" and is_sport and t["categorie"] not in ("longue", "terrain"):
            s = {**s, "type": _easy_type(s["sport"]), "role": "soutien", "note": "pas de jour libre à 48 h d'une autre séance dure"}
            cands = [d for d in days if not sport_on[d] and free(d) >= library.get(s["type"])["duree_min"]]
        if not cands:
            dropped.append(s)
            continue
        if t["categorie"] in ("longue", "terrain"):
            d = max(cands, key=lambda d: (free(d), d))  # the most time, the latest in the week
        elif _legs_hard(s):
            d = max(cands, key=lambda d: (min([abs((d - h).days) for h in hard] or [99]), -d.toordinal()))
        elif is_sport:
            d = max(cands, key=lambda d: (free(d), -d.toordinal()))
        else:  # strength and mobility: a day without a sport session first
            d = max(cands, key=lambda d: (not sport_on[d], free(d), -d.toordinal()))
        put(s, d, min(s["minutes"], free(d)))
    return placed, dropped


def _dplus(sessions: list[dict], d_week: float) -> None:
    """The week's D+ on its trail sessions: mostly the long outing and the hill sessions."""
    weights = {id(s): s["minutes"] * (2.0 if library.get(s["type"])["categorie"] in ("longue", "terrain", "cotes", "descente") else 0.5)
               for s in sessions if s["sport"] == "trail" and s["role"] != "epreuve"}
    wsum = sum(weights.values())
    for s in sessions:
        if id(s) in weights:
            s["elevation"] = round(d_week * weights[id(s)] / wsum / 10) * 10


def build(phase_list: list[dict], origin: dict, ctx: dict) -> list[dict]:
    """Every week of the plan from origin["monday"], deterministic: the same inputs give the same plan.

    origin: {monday, vol: {sport: min}, long: {sport: min}, dplus}
    ctx: {eph, avail: {sport: min a week or None}, days: {weekday: max min}, sports: [practised],
          events: [...], overrides: {monday iso: {cap: {sport: min}, cut, easy_from, easy_to}},
          limits: {monday iso: {sport: min}} (ceilings kept from the version before a missed week), from_day}
    """
    eph = ctx["eph"]
    vol = {s: float(origin["vol"].get(s, 0.0)) for s in OTHER}
    long = {s: float(origin["long"].get(s, 0.0)) for s in OTHER}
    dplus = float(origin.get("dplus") or 0.0)
    pre = dict(vol)
    events = ctx["events"]
    overrides = ctx.get("overrides") or {}
    caps = ctx["days"]
    week_cap = sum(caps.values())
    hard_dates: list[date] = []
    weeks = []
    if not phase_list:
        return weeks
    monday = this_monday(phase_list[0]["start"])
    last = this_monday(phase_list[-1]["end"])
    week_no = 0
    no_hard: set = set()
    for ev in events:  # easy days after a B race
        if ev["priority"] == "B":
            no_hard |= {ev["day"] + timedelta(days=k) for k in range(1, b_easy_days(ev, eph) + 1)}
    for ov in overrides.values():  # no intensity (back from a pause, load too high), may run into the next week
        if ov.get("easy_from"):
            a, b = date.fromisoformat(ov["easy_from"]), date.fromisoformat(ov["easy_to"])
            no_hard |= {a + timedelta(days=k) for k in range((b - a).days + 1)}
    while monday <= last:
        ph = phase_of(phase_list, monday)
        dom = ph["sport"] or max(OTHER, key=lambda s: (vol[s], s == "trail"))
        other = OTHER[dom]
        practised = set(ctx["sports"]) | {dom}
        ov = overrides.get(monday.isoformat(), {})
        for s, cap in (ov.get("cap") or {}).items():  # back from missed weeks: from the real volume, never above
            vol[s] = min(vol[s], cap)
            long[s] = min(long[s], max(cap * rules.SPORTS[s]["long_share_max"], 0))
        idx = (monday - ph["start"]).days // 7
        block_start = min(p["start"] for p in phase_list if p["block"] == ph["block"] and p["type"] in PROGRESSION + ("entretien",)) \
            if ph["type"] in PROGRESSION + ("entretien",) else ph["start"]
        k = (monday - block_start).days // 7
        week_races = [e for e in events if monday <= e["day"] < monday + WEEK]
        b_race = any(e["priority"] == "B" for e in week_races)
        c_races = sum(e["priority"] == "C" for e in week_races)
        light = ph["type"] in PROGRESSION + ("entretien",) and (k % 4 == 3 or b_race)
        share = _share(ph, idx) if other in practised else 1.0
        both = other in practised and ph["type"] in rules.SHARE_BOTH and any(
            p["block"] > ph["block"] and p["sport"] == other and p["event_id"] for p in phase_list)
        if both:
            share = rules.SHARE_BOTH[ph["type"]]
        avail = {s: (ctx["avail"].get(s) if ctx["avail"].get(s) is not None else math.inf) for s in OTHER}
        t = {}
        long_week = 0.0
        if ph["type"] in PROGRESSION + ("entretien",):
            grow = 1 + rules.SPORTS[dom]["volume_growth"] if ph["type"] in PROGRESSION else 1.0
            if light:
                t = {s: vol[s] * rules.LIGHT_WEEK_SHARE for s in OTHER}
            else:
                total = max(sum(vol.values()) * grow, _floor(dom, eph) / share)
                for s in OTHER:
                    sh = share if s == dom else 1 - share
                    floor = _floor(s, eph) if s == dom else 0.0
                    own = max(vol[s] * grow, floor)
                    if s == "mtb" and s == dom:  # the running endurance carries over to the bike, never the reverse
                        own = max(own, min(total * sh, vol[s] * (1 + rules.RUN_TO_BIKE)))
                    t[s] = min(total * sh, own, avail[s])
            if ph["type"] in rules.LONG_PHASES:
                lf, p = _long_floor(dom, eph), rules.SPORTS[dom]
                if light:
                    long_week = min(max(long[dom], lf), t[dom] * p["long_share_max"])
                else:  # +10 % a week (from the floor when below it), at most 55 % of the week
                    nxt = long[dom] * (1 + p["long_growth"]) if long[dom] >= lf else lf
                    long_week = min(nxt, t[dom] * p["long_share_max"])
            pre = dict(vol)
        elif ph["type"] == "affutage":
            f = rules.TAPER[rules.TAPER_WEEKS - ph["weeks"] + idx]
            t[dom] = pre[dom] * f
            t[other] = min(pre[other] * f, t[dom] * (1 - rules.SHARE["affutage"]) / rules.SHARE["affutage"]) \
                if other in practised else 0.0
        else:  # recovery: easy, half the volume
            t = {s: pre[s] * rules.RECOVERY_SHARE for s in OTHER}
        if other in practised and ph["type"] != "affutage":
            # the other sport keeps at least one easy session: both goals move on together
            t[other] = max(t[other], min(library.get(_easy_type(other))["duree_min"], avail[other]))
        if b_race:
            long_week = 0.0  # the B race is the week's long outing
        if ov.get("cut"):
            t = {s: v * ov["cut"] for s, v in t.items()}
            long_week *= ov["cut"]
        t = {s: (v if s in practised else 0.0) for s, v in t.items()}
        lim = (ctx.get("limits") or {}).get(monday.isoformat())
        if lim:  # after a missed week: never more than what the previous version planned for this week
            t = {s: min(v, lim.get(s, v)) for s, v in t.items()}
            long_week = min(long_week, t[dom] * rules.SPORTS[dom]["long_share_max"])
        scale = min(1.0, week_cap / sum(t.values())) if sum(t.values()) else 1.0
        t = {s: v * scale for s, v in t.items()}

        # sessions
        terrain = ph["type"] == "specifique" and ph["weeks"] - idx <= rules.TERRAIN_WEEKS
        sessions = _compose(ph, t, long_week, dom, light, week_no, terrain, min(c_races, 1))
        if ph["type"] in PROGRESSION + ("entretien",):  # the taper keeps its short key session
            sessions = _balance(sessions)
        for ev in week_races:
            sessions.append({**_session(f"epreuve_{ev['sport']}", race_minutes(ev, eph), "epreuve"),
                             "day": ev["day"], "event_id": ev["id"], "note": ev["name"],
                             "elevation": ev["elevation_m"] or None})
        week_no_hard = no_hard
        week_hard = [h for h in hard_dates if (monday - h).days <= rules.HARD_GAP_DAYS]
        placed, dropped = _place(sessions, monday, caps, week_hard, week_no_hard, monday)
        out = placed
        fd = ctx.get("from_day")
        if fd and monday < fd <= monday + timedelta(days=6):
            # the week in progress: its sessions go on the days left (the volume still progresses from the whole week)
            kept = [h for h in ctx.get("hard_before", []) if monday - timedelta(days=rules.HARD_GAP_DAYS) <= h < fd]
            out, _ = _place(sessions, monday, caps, week_hard + kept, week_no_hard, fd)
        hard_dates = [s["day"] for s in out if _legs_hard(s)] + [e["day"] for e in week_races]

        # D+ of the trail sessions
        trail_min = sum(s["minutes"] for s in placed if s["sport"] == "trail" and s["role"] != "epreuve")
        if dom == "trail" and trail_min:
            race = next((e for e in events if e["id"] == ph["event_id"]), None)
            cap_d = rules.DPLUS_PER_HOUR * trail_min / 60
            if ph["type"] in PROGRESSION + ("entretien",) and not light:
                step = max(dplus * (1 + rules.DPLUS_GROWTH), dplus + rules.DPLUS_STEP)
                goal = race["elevation_m"] * rules.DPLUS_SPECIFIC if race and race["elevation_m"] else None
                if goal and ph["type"] == "specifique":  # progressively up to 60 % of the race's D+
                    d_week = min(step, dplus + max(0.0, goal - dplus) / max(1, ph["weeks"] - idx))
                elif goal:
                    d_week = min(step, goal)
                else:
                    d_week = dplus
                d_week = min(d_week, cap_d)
                dplus = d_week
            elif light:
                d_week = dplus * rules.LIGHT_WEEK_SHARE
            elif ph["type"] == "affutage":
                d_week = dplus * rules.TAPER[rules.TAPER_WEEKS - ph["weeks"] + idx]
            else:
                d_week = dplus * rules.RECOVERY_SHARE
            d_week = min(d_week, cap_d)
            _dplus(placed, d_week)
            if out is not placed:
                _dplus(out, d_week)
        else:
            d_week = 0.0

        done = {s: sum(x["minutes"] for x in placed if x["sport"] == s and x["role"] != "epreuve") for s in OTHER}
        if ph["type"] in PROGRESSION + ("entretien",) and not light and not ov.get("cut"):
            vol = {s: float(done[s]) for s in OTHER}
            lp = [x["minutes"] for x in placed if x["sport"] == dom and library.get(x["type"])["categorie"] in ("longue", "terrain")]
            if lp:
                long[dom] = float(lp[0])
            if ph["type"] in PROGRESSION:
                pre = dict(vol)
        weeks.append({"monday": monday, "phase": ph["type"], "sport": dom, "event_id": ph["event_id"], "light": light,
                      "targets": {s: rnd(v) for s, v in t.items()}, "dplus": rnd(d_week), "sessions": out,
                      "dropped": len(dropped), "week_no": week_no})
        monday += WEEK
        week_no += 1
    return weeks


def check_week(week: dict, prev: dict | None, caps: dict, avail: dict) -> list[str]:
    """Rule violations of a generated week (used by the tests): 48 h, growth caps, availability."""
    bad = []
    hard = sorted(s["day"] for s in week["sessions"] if _legs_hard(s))
    for a, b in zip(hard, hard[1:]):
        if (b - a).days < rules.HARD_GAP_DAYS:
            bad.append(f"48 h: {a} {b}")
    per_day = {}
    for s in week["sessions"]:
        if s["role"] != "epreuve":
            per_day[s["day"]] = per_day.get(s["day"], 0) + s["minutes"]
    bad += [f"jour {d}" for d, m in per_day.items() if m > caps[d.weekday()] + 1]
    for sport in OTHER:
        m = sum(s["minutes"] for s in week["sessions"] if s["sport"] == sport and s["role"] != "epreuve")
        if avail.get(sport) is not None and m > avail[sport] + 1:
            bad.append(f"dispo {sport}")
    return bad


# ---------- two goals in one season ----------
def season_of(weeks: list[dict], phase_list: list[dict], events: list[dict], eph: float) -> dict:
    """For each A race prepared after another one: {ratio: longest session the plan gives it / race duration,
    days_limited: the days available cut its preparation weeks (sessions shortened to fit)}."""
    out = {}
    for ev in events:
        mine = [p for p in phase_list if p["event_id"] == ev["id"] and p["type"] in PROGRESSION]
        if ev["priority"] != "A" or not mine or min(p["block"] for p in mine) == 0:
            continue
        lo, hi = min(p["start"] for p in mine), max(p["end"] for p in mine)
        best = max((s["minutes"] for w in weeks for s in w["sessions"]
                    if s["sport"] == ev["sport"] and s["role"] != "epreuve" and lo <= s["day"] <= hi), default=0)
        prep = [w for w in weeks if w["event_id"] == ev["id"] and w["phase"] in PROGRESSION and not w["light"]]
        short = [w for w in prep if sum(s["minutes"] for s in w["sessions"] if s["sport"] in OTHER and s["role"] != "epreuve")
                 < 0.95 * sum(w["targets"].values())]
        out[str(ev["id"])] = {"ratio": round(best / race_minutes(ev, eph), 2),
                              "days_limited": len(short) >= max(2, len(prep) // 4)}
    return out
