"""The plan in the database: creation, Monday recalculation, adaptations, versions, undo, confirmation
(docs/coach/SPEC-coach-brique-2.md, sections 2, 6 and 9). The computing is in plan.py, adapt.py and load.py.

Rules kept here: a new version never changes the days before today; a recalculation without new data gives the
same plan (no new version); a change of phases waits for the user's confirmation.
"""

import copy
from datetime import date, datetime, timedelta

from . import adapt, engine, importer, library, load, plan, rules, store

SPORTS = ("trail", "mtb")


# ---------- inputs ----------
def context(conn, user: dict, today: date) -> dict:
    acts = store.all_activities(conn, user["id"], importer.window_start(today).isoformat())
    level = {s: engine.bilan(acts, s, today) for s in SPORTS}
    eph = level["trail"]["effort_per_hour"] or rules.SPORTS["trail"]["effort_per_hour"]
    avail_h = store.availability(conn, user["id"])
    days = store.days(conn, user["id"])
    caps = {k: days.get(k, 0) for k in range(7)} if days else dict(rules.DAY_DEFAULT)
    events = [{**e, "day": date.fromisoformat(e["day"])} for e in store.events(conn, user["id"])]
    return {"user": user, "acts": acts, "level": level, "eph": eph,
            "avail": {s: avail_h[s] * 60 if avail_h.get(s) else None for s in SPORTS}, "days": caps,
            "sports": [s for s in SPORTS if level[s]["weekly_volume"] > 0 or avail_h.get(s)],
            "events": events, "hrmax": load.hr_max(user["birth_year"], today)}


def _minutes(ctx: dict, sport: str, volume: float) -> float:
    return volume / ctx["eph"] * 60 if sport == "trail" else volume * 60


def _weekly_dplus(acts: list[dict], today: date, weeks: int = 4) -> float:
    monday = engine.this_monday(today)
    start = monday - timedelta(weeks=weeks)
    return sum(a["elevation_m"] or 0 for a in acts if a["sport"] == "trail" and not a.get("duplicate_of")
               and start <= datetime.fromisoformat(a["start"]).date() < monday) / weeks


def _origin(ctx: dict, today: date) -> dict:
    lv = ctx["level"]
    return {"monday": engine.this_monday(today).isoformat(),
            "vol": {s: round(_minutes(ctx, s, lv[s]["weekly_volume"]), 1) for s in SPORTS},
            "long": {s: round(_minutes(ctx, s, lv[s]["long_outing"]), 1) for s in SPORTS},
            "dplus": round(_weekly_dplus(ctx["acts"], today))}


def _ctx_for_build(ctx: dict, data: dict) -> dict:
    return {"eph": ctx["eph"], "avail": ctx["avail"], "days": ctx["days"], "sports": ctx["sports"],
            "events": [e for e in ctx["events"] if e["day"] >= date.fromisoformat(data["origin"]["monday"])],
            "overrides": data.get("overrides", {}), "limits": data.get("limits", {})}


def _sessions_of(weeks: list[dict]) -> list[dict]:
    return [{"day": s["day"], "session_type": s["type"], "sport": s["sport"], "minutes": s["minutes"],
             "elevation_m": s["elevation"], "role": s["role"], "status": "prevue", "activity_id": None,
             "event_id": s["event_id"], "note": s["note"]} for w in weeks for s in w["sessions"]]


def _key(s: dict) -> tuple:
    return (str(s["day"]), s["session_type"], round(s["minutes"]), s.get("elevation_m"), s["role"], s.get("note"))


def _merge(old: list[dict], new: list[dict], today: date) -> list[dict]:
    """The days before today stay as they were; so do today's sessions once one of them is done."""
    done_today = any(s["day"] == today and s["status"] == "faite" for s in old)
    keep = [s for s in old if s["day"] < today or (s["day"] == today and done_today)]
    return keep + [s for s in new if s["day"] > today or (s["day"] == today and not done_today)]


def _phases_out(phase_list: list[dict]) -> list[dict]:
    return [{k: (str(v) if isinstance(v, date) else v) for k, v in p.items()} for p in phase_list]


def _paused_weeks(conn, user_id: int, today: date) -> set:
    out = set()
    for p in store.pauses(conn, user_id):
        a = engine.this_monday(date.fromisoformat(p["start"]))
        b = date.fromisoformat(p["end"]) if p["end"] else today
        while a <= b:
            out.add(a)
            a += timedelta(weeks=1)
    return out


# ---------- versions ----------
def _save(conn, ctx, kind, reason, status, today, data, phase_list, sessions) -> int:
    return store.save_plan(conn, ctx["user"]["id"], kind, reason, status, engine.this_monday(today).isoformat(), data,
                           phase_list, sessions, rules.VERSION)


def create(conn, ctx: dict, today: date, reason: str = "Plan créé à partir de ton niveau actuel et de tes objectifs.") -> int:
    origin = _origin(ctx, today)
    data = {"origin": origin, "overrides": {}, "last_monday": origin["monday"], "handled": []}
    r = plan.phases(ctx["events"], today)
    data.update(conflicts=r["conflicts"], warnings=r["warnings"])
    weeks = plan.build(r["phases"], origin | {"monday": date.fromisoformat(origin["monday"])},
                       {**_ctx_for_build(ctx, data), "from_day": today})
    data["season"] = plan.season_of(weeks, r["phases"], ctx["events"], ctx["eph"])
    sessions = [s for s in _sessions_of(weeks) if s["day"] >= today]
    return _save(conn, ctx, "creation", reason, "active", today, data, r["phases"], sessions)


def regenerate(conn, ctx: dict, today: date, kind: str, reason: str, new_phases: bool = False,
               override: dict | None = None, force: bool = False, data_patch: dict | None = None) -> dict:
    """Rebuild the coming days. Returns {"changed": bool, "proposed": bool}."""
    uid = ctx["user"]["id"]
    cur = store.plan_version(conn, uid)
    data = copy.deepcopy(cur["data"])
    data.update(data_patch or {})
    if override:
        m = engine.this_monday(today).isoformat()
        merged = {**data["overrides"].get(m, {})}
        for k, v in override.items():
            merged[k] = min(merged[k], v) if k == "cut" and k in merged else v
        data["overrides"][m] = merged
    old_phases = store.phases_of(conn, cur["id"])
    if override and override.get("cap"):  # a missed week never increases a future week: the current plan is a ceiling
        limits = data.setdefault("limits", {})
        for s in store.planned(conn, cur["id"]):
            w = engine.this_monday(s["day"])
            if w >= engine.this_monday(today) and s["sport"] in SPORTS and s["role"] != "epreuve":
                limits.setdefault(w.isoformat(), {}).setdefault("_new", {})
                limits[w.isoformat()]["_new"][s["sport"]] = limits[w.isoformat()]["_new"].get(s["sport"], 0) + s["minutes"]
        for w, v in limits.items():
            new = v.pop("_new", None)
            if new is not None:
                for sp in SPORTS:
                    v[sp] = min(v.get(sp, new.get(sp, 0)), new.get(sp, 0))
    if new_phases:
        r = plan.phases(ctx["events"], date.fromisoformat(data["origin"]["monday"]))
        phase_list = r["phases"]
        data.update(conflicts=r["conflicts"], warnings=r["warnings"])
    else:
        phase_list = old_phases
    origin = data["origin"] | {"monday": date.fromisoformat(data["origin"]["monday"])}
    old = store.planned(conn, cur["id"])
    hard_before = [s["day"] for s in old if s["day"] < today and s["status"] != "manquee"
                   and library.get(s["session_type"])["legs_hard"]]
    weeks = plan.build(phase_list, origin, {**_ctx_for_build(ctx, data), "from_day": today, "hard_before": hard_before})
    data["season"] = plan.season_of(weeks, phase_list, ctx["events"], ctx["eph"])
    sessions = _merge(old, _sessions_of(weeks), today)
    sig = plan.signature(phase_list)
    if new_phases and sig != plan.signature(old_phases) and not force:
        if data.get("rejected_sig") == [list(x) for x in sig]:
            return {"changed": False, "proposed": False}
        _save(conn, ctx, kind, reason, "proposed", today, data, phase_list, sessions)
        return {"changed": False, "proposed": True}
    if [_key(s) for s in sessions] == [_key(s) for s in old] and sig == plan.signature(old_phases):
        if data != cur["data"]:
            store.set_plan_data(conn, cur["id"], data)  # same plan: only the bookkeeping changes
        return {"changed": False, "proposed": False}
    data.pop("rejected_sig", None) if new_phases else None
    _save(conn, ctx, kind, reason, "active", today, data, phase_list, sessions)
    return {"changed": True, "proposed": False}


def _sync(conn, cur: dict, ctx: dict, today: date) -> list[dict]:
    """Done, missed: the planned sessions against the imported activities (observation, not a new version)."""
    sessions = store.planned(conn, cur["id"])
    status, unplanned = adapt.match(sessions, ctx["acts"], today)
    for s in sessions:
        st, act = status.get(s["id"], (s["status"], s["activity_id"]))
        if (st, act) != (s["status"], s["activity_id"]):
            store.set_session_status(conn, s["id"], st, act)
            s["status"], s["activity_id"] = st, act
    cur["_unplanned"] = unplanned
    return sessions


def _review_monday(conn, ctx: dict, cur: dict, sessions: list[dict], today: date) -> None:
    m = engine.this_monday(today)
    uid = ctx["user"]["id"]
    planned_w, done_w = {}, {}
    for s in sessions:
        if s["sport"] in SPORTS and s["role"] != "epreuve":
            w = engine.this_monday(s["day"])
            planned_w.setdefault(w, {}).setdefault(s["sport"], 0)
            planned_w[w][s["sport"]] += s["minutes"]
    for a in ctx["acts"]:
        if a["sport"] in SPORTS and not a.get("duplicate_of"):
            w = engine.this_monday(datetime.fromisoformat(a["start"]).date())
            done_w.setdefault(w, {}).setdefault(a["sport"], 0)
            done_w[w][a["sport"]] += a["duration_s"] / 60
    by_id = {a["id"]: a for a in ctx["acts"]}
    felt = []
    for s in sorted((s for s in sessions if s["status"] == "faite" and s["activity_id"] in by_id and s["role"] != "epreuve"),
                    key=lambda s: s["day"]):
        rpe, src = load.rpe_of(by_id[s["activity_id"]], ctx["hrmax"])
        if src != "type":
            felt.append((rpe, library.get(s["session_type"])["rpe"]))
    sig = load.summary(ctx["acts"], today - timedelta(days=1), ctx["hrmax"])["global"]
    ov, reasons = adapt.monday_review(planned_w, done_w, today, felt, sig, _paused_weeks(conn, uid, today))
    regenerate(conn, ctx, today, "lundi", " ".join(reasons) or "Recalcul du lundi: ta semaine passée est prise en compte.",
               override=ov or None, data_patch={"last_monday": m.isoformat()})


def ensure(conn, user: dict, today: date) -> dict | None:
    """The active plan, created or brought up to date: statuses, Monday recalculation, adaptations of the week."""
    ctx = context(conn, user, today)
    cur = store.plan_version(conn, user["id"])
    if cur is None or store.phases_of(conn, cur["id"])[-1]["end"] < engine.this_monday(today):
        if not ctx["sports"] and not ctx["events"]:
            return None  # nothing to plan from
        create(conn, ctx, today, "Plan créé à partir de ton niveau actuel et de tes objectifs." if cur is None
               else "Nouveau cycle: le plan précédent est terminé.")
        cur = store.plan_version(conn, user["id"])
    paused = bool(store.active_pause(conn, user["id"]))
    if cur["rules_version"] != rules.VERSION and not paused:  # built with older rules: the coming days follow the new ones
        regenerate(conn, ctx, today, "regles", "Règles du coach mises à jour: la course et le vélo progressent "
                   "maintenant ensemble.", new_phases=True, force=True)
        cur = store.plan_version(conn, user["id"])
    sessions = _sync(conn, cur, ctx, today)
    if cur["data"].get("last_monday") != engine.this_monday(today).isoformat() and not paused:
        _review_monday(conn, ctx, cur, sessions, today)
    elif paused and cur["data"].get("last_monday") != engine.this_monday(today).isoformat():
        store.set_plan_data(conn, cur["id"], {**cur["data"], "last_monday": engine.this_monday(today).isoformat()})
    if not paused:
        cur = store.plan_version(conn, user["id"])
        sessions = _sync(conn, cur, ctx, today)
        moved, reasons = adapt.move_missed_keys(sessions, today, ctx["days"])
        handled = set(cur["data"].get("handled", []))
        changed, r2, done = adapt.after_unplanned(sessions, cur["_unplanned"], today, ctx["hrmax"], handled)
        if moved or changed:
            data = {**cur["data"], "handled": sorted(handled | set(done))}
            _save(conn, ctx, "adaptation", " ".join(reasons + r2), "active", today, data,
                  store.phases_of(conn, cur["id"]), sessions + moved)
        elif done:
            store.set_plan_data(conn, cur["id"], {**cur["data"], "handled": sorted(handled | set(done))})
    return store.plan_version(conn, user["id"])


# ---------- user actions ----------
def changed(conn, user: dict, today: date, reason: str) -> dict:
    """A race or the availability changed: new version, to confirm when the phases change."""
    if store.plan_version(conn, user["id"]) is None:
        ensure(conn, user, today)
        return {"changed": True, "proposed": False}
    return regenerate(conn, context(conn, user, today), today, "objectif", reason, new_phases=True)


def confirm(conn, user: dict, today: date) -> None:
    prop = store.plan_version(conn, user["id"], "proposed")
    if not prop:
        raise ValueError("Aucun changement à confirmer")
    regenerate(conn, context(conn, user, today), today, prop["kind"], prop["reason"], new_phases=True, force=True)
    store.set_plan_status(conn, prop["id"], "confirmed")  # applied by the version just made: not listed twice


def reject(conn, user: dict) -> None:
    prop = store.plan_version(conn, user["id"], "proposed")
    if not prop:
        raise ValueError("Aucun changement à refuser")
    store.set_plan_status(conn, prop["id"], "rejected")
    cur = store.plan_version(conn, user["id"])
    sig = [list(x) for x in plan.signature(store.phases_of(conn, prop["id"]))]
    store.set_plan_data(conn, cur["id"], {**cur["data"], "rejected_sig": sig})


def undo(conn, user: dict, today: date) -> None:
    """Back to the previous version for the coming days (the past stays as it is)."""
    cur = store.plan_version(conn, user["id"])
    prev = store.plan_before(conn, user["id"], cur["version"]) if cur else None
    if not cur or not prev or cur["kind"] in ("creation", "annulation"):
        raise ValueError("Rien à annuler")
    ctx = context(conn, user, today)
    data = {**prev["data"], "last_monday": cur["data"].get("last_monday"), "handled": cur["data"].get("handled", [])}
    sessions = _merge(store.planned(conn, cur["id"]), store.planned(conn, prev["id"]), today)
    _save(conn, ctx, "annulation", f"Annulé: {cur['reason']}", "active", today, data, store.phases_of(conn, prev["id"]),
          sessions)


def move(conn, user: dict, today: date, session_id: int, day: date) -> None:
    """Move a session to another day of the same week, keeping 48 h between hard sessions."""
    cur = store.plan_version(conn, user["id"])
    sessions = store.planned(conn, cur["id"]) if cur else []
    s = next((x for x in sessions if x["id"] == session_id), None)
    if not s:
        raise LookupError("Séance introuvable")
    if s["status"] == "faite" or s["role"] == "epreuve":
        raise ValueError("Cette séance ne se déplace pas")
    if day < today or s["day"] < today or engine.this_monday(day) != engine.this_monday(s["day"]):
        raise ValueError("Choisis un jour à venir de la même semaine")
    ctx = context(conn, user, today)
    t = library.get(s["session_type"])
    others = [x for x in sessions if x is not s and x["status"] != "manquee"]
    if t["legs_hard"]:
        clash = next((x for x in others if library.get(x["session_type"])["legs_hard"]
                      and abs((x["day"] - day).days) < rules.HARD_GAP_DAYS), None)
        if clash:
            raise ValueError(f"Trop près de « {library.get(clash['session_type'])['nom']} » ({adapt.DAYS[clash['day'].weekday()]}): "
                             "garde 48 h entre deux séances dures.")
    used = sum(x["minutes"] for x in others if x["day"] == day)
    if used + s["minutes"] > ctx["days"][day.weekday()] and ctx["days"][day.weekday()] < s["minutes"]:
        raise ValueError(f"Pas assez de temps ce jour-là ({ctx['days'][day.weekday()]} min disponibles).")
    old_day = s["day"]
    s.update(day=day, note=f"déplacée du {adapt.DAYS[old_day.weekday()]}")
    _save(conn, ctx, "deplacement", f"Séance « {t['nom']} » déplacée du {adapt.DAYS[old_day.weekday()]} au "
          f"{adapt.DAYS[day.weekday()]}.", "active", today, store.plan_version(conn, user["id"])["data"],
          store.phases_of(conn, cur["id"]), sessions)


def resumed(conn, user: dict, today: date, pause: dict) -> None:
    """Back from illness or injury: from the real volume (80 %, or 60 % after 2 weeks or more), no intensity the
    first week."""
    if store.plan_version(conn, user["id"]) is None:
        return
    ctx = context(conn, user, today)
    length = (today - date.fromisoformat(pause["start"])).days
    factor = rules.MISSED_ONE if length < 14 else rules.MISSED_MORE
    last = {}
    for s in SPORTS:
        weeks = engine.weekly(ctx["acts"], s, date.fromisoformat(pause["start"]), 8)
        real = next((w for w in weeks if w > 0), 0.0)
        last[s] = round(factor * _minutes(ctx, s, real))
    ov = {"cap": last, "easy_from": today.isoformat(), "easy_to": (today + timedelta(days=6)).isoformat()}
    regenerate(conn, ctx, today, "reprise", f"Reprise après une pause: {round(factor * 100)} % de ton dernier volume "
               "réel, et pas d'intensité les 7 premiers jours.", override=ov)


# ---------- reading ----------
def expected_volume(conn, user_id: int, sport: str, eph: float) -> dict | None:
    """Expected weekly volume of a sport from the active plan, in the sport's unit (brique 1 follow-up)."""
    cur = store.plan_version(conn, user_id)
    if not cur:
        return None
    out = {}
    for s in store.planned(conn, cur["id"]):
        if s["sport"] == sport and s["role"] != "epreuve":
            w = engine.this_monday(s["day"])
            out[w] = out.get(w, 0.0) + (s["minutes"] / 60 * eph if sport == "trail" else s["minutes"] / 60)
    return out


def view(conn, user: dict, today: date, week: date | None = None) -> dict:
    """What the Coach tab shows: calendar, the week, changes, load."""
    cur = ensure(conn, user, today)
    if not cur:
        return {"plan": None}
    ctx = context(conn, user, today)
    phase_list = store.phases_of(conn, cur["id"])
    sessions = store.planned(conn, cur["id"])
    monday = engine.this_monday(week or today)
    by_id = {a["id"]: a for a in ctx["acts"]}
    names = {e["id"]: e["name"] for e in ctx["events"]}
    cal = []
    m = engine.this_monday(phase_list[0]["start"])
    while m <= engine.this_monday(phase_list[-1]["end"]):
        ph = plan.phase_of(phase_list, m)
        ws = [s for s in sessions if m <= s["day"] < m + timedelta(weeks=1)]
        cal.append({"monday": m.isoformat(), "phase": ph["type"] if ph else None, "sport": ph["sport"] if ph else None,
                    "planned_min": sum(s["minutes"] for s in ws if s["role"] != "epreuve"),
                    "done_min": round(sum(by_id[s["activity_id"]]["duration_s"] / 60 for s in ws
                                          if s["activity_id"] in by_id and s["role"] != "epreuve")),
                    "light": _is_light(phase_list, m, ws, ctx),
                    "races": [{"id": s["event_id"], "name": names.get(s["event_id"], s["note"]), "day": str(s["day"])}
                              for s in ws if s["role"] == "epreuve"]})
        m += timedelta(weeks=1)
    days = []
    for k in range(7):
        d = monday + timedelta(days=k)
        items = []
        for s in (x for x in sessions if x["day"] == d):
            t = library.get(s["session_type"])
            a = by_id.get(s["activity_id"])
            items.append({"id": s["id"], "type": s["session_type"], "name": t["nom"], "sport": s["sport"],
                          "role": s["role"], "status": s["status"], "minutes": s["minutes"],
                          "elevation_m": s["elevation_m"], "intensity": t["intensite"], "structure": t["structure"],
                          "indoor": t["interieur_possible"], "note": s["note"],
                          "event": names.get(s["event_id"]) if s["event_id"] else None,
                          "done": {"minutes": round(a["duration_s"] / 60), "km": round((a["distance_m"] or 0) / 1000, 1),
                                   "elevation_m": round(a["elevation_m"] or 0), "rpe": a["rpe"], "id": a["id"]} if a else None})
        days.append({"day": d.isoformat(), "max_min": ctx["days"][k], "sessions": items})
    prop = store.plan_version(conn, user["id"], "proposed")
    hist = store.plan_history(conn, user["id"])
    undoable = cur["kind"] not in ("creation", "annulation") and store.plan_before(conn, user["id"], cur["version"]) is not None
    ph_now = plan.phase_of(phase_list, engine.this_monday(today))
    return {"plan": {"version": cur["version"], "created_at": cur["created_at"], "reason": cur["reason"],
                     "kind": cur["kind"], "undoable": undoable,
                     "conflicts": cur["data"].get("conflicts", []), "warnings": cur["data"].get("warnings", [])},
            "phase": {**_phases_out([ph_now])[0], "label": plan.PHASE_LABEL[ph_now["type"]]} if ph_now else None,
            "phases": [{**p, "label": plan.PHASE_LABEL[p["type"]], "event": names.get(p["event_id"])}
                       for p in _phases_out(phase_list)],
            "calendar": cal, "week": {"monday": monday.isoformat(), "days": days},
            "proposed": {"reason": prop["reason"], "created_at": prop["created_at"],
                         "phases": [{**p, "label": plan.PHASE_LABEL[p["type"]], "event": names.get(p["event_id"])}
                                    for p in _phases_out(store.phases_of(conn, prop["id"]))]} if prop else None,
            "changes": [h for h in hist if h["status"] not in ("proposed", "confirmed")],
            "load": load.summary(ctx["acts"], today, ctx["hrmax"],
                                 {s["activity_id"]: s["session_type"] for s in sessions if s["activity_id"]}),
            "today": today.isoformat()}


def _is_light(phase_list, monday, week_sessions, ctx) -> bool:
    ph = plan.phase_of(phase_list, monday)
    if not ph or ph["type"] not in plan.PROGRESSION + ("entretien",):
        return False
    start = min((p["start"] for p in phase_list if p["block"] == ph["block"]
                 and p["type"] in plan.PROGRESSION + ("entretien",)), default=ph["start"])
    b_race = any(e["priority"] == "B" and monday <= e["day"] < monday + timedelta(weeks=1) for e in ctx["events"])
    return (monday - start).days // 7 % 4 == 3 or b_race
