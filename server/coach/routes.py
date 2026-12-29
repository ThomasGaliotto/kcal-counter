"""Coach API (/api/coach): import of the training history, activities."""

from datetime import date, datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import current_user
from ..db import db
from ..limits import RateLimit
from . import adapt, daily, engine, importer, library, load, nutriday, plan, planner, rules, store, today as td

router = APIRouter(prefix="/api/coach")

import_limit = RateLimit(10, 60 * 60, "Trop d'imports en peu de temps, réessaie plus tard")


def import_strava(user, today: date | None = None, client: httpx.Client | None = None) -> dict:
    """Last 12 weeks from Strava into `activities`. Unreadable activities are counted and skipped."""
    from ..energy import _strava_access_token  # late import: energy is heavy and imports goals/auth
    since = importer.window_start(today or date.today())
    token = _strava_access_token(user)
    raw = importer.fetch_strava(token, datetime.combine(since, datetime.min.time()).astimezone(), client)
    result = {"imported": 0, "updated": 0, "duplicates": 0, "errors": 0, "since": since.isoformat()}
    with db() as conn:
        for a in raw:
            try:
                act = importer.from_strava(a)
            except ValueError:
                result["errors"] += 1
                continue
            result[store.upsert(conn, user["id"], act)] += 1
        result["duplicates"] = store.mark_duplicates(conn, user["id"], since.isoformat())
        store.record_sync(conn, user["id"], "strava", result)
    return result


@router.post("/import")
def import_history(user=Depends(current_user)):
    """Import the last 12 weeks of activities (Strava; works whatever the expenditure source is)."""
    if not user["strava_refresh"]:
        raise HTTPException(400, "Connecte Strava (menu du compte → Dépense) pour importer ton historique")
    import_limit.check(f"user:{user['id']}")
    try:
        return import_strava(user)
    except (httpx.HTTPError, RuntimeError) as exc:
        with db() as conn:
            store.record_sync(conn, user["id"], "strava", error=str(exc)[:200])
        raise HTTPException(502, "Strava injoignable ou connexion expirée, réessaie plus tard") from exc


@router.get("/activities")
def list_activities(user=Depends(current_user)):
    """Activities of the import window, newest first, with each source's last import."""
    since = importer.window_start(date.today()).isoformat()
    with db() as conn:
        return {"since": since, "strava_connected": bool(user["strava_refresh"]),
                "sync": store.sync_status(conn, user["id"]), "activities": store.activities(conn, user["id"], since)}


# ---------- level, availability, goals (races) ----------
SPORTS = ("trail", "mtb")


def _level(conn, user_id: int, today: date) -> dict:
    acts = store.all_activities(conn, user_id, importer.window_start(today).isoformat())
    return {s: engine.bilan(acts, s, today) for s in SPORTS}


def _sync_ok(conn, user_id: int, today: date) -> bool:
    """Data to conclude on: a successful Strava import less than 7 days old, not followed by a failure."""
    s = store.sync_status(conn, user_id).get("strava")
    if not s or not s["last_ok"]:
        return False
    if s["last_error"] and s["last_try"] > s["last_ok"]:
        return False
    return (today - date.fromisoformat(s["last_ok"][:10])).days <= rules.SYNC_MAX_DAYS


def _new_trajectory(conn, ev: dict, level: dict, hours: float | None, verdict: dict, today: date) -> None:
    """Expected volume from next Monday to the taper, from the current level (no catching up)."""
    race = date.fromisoformat(ev["day"])
    weeks = engine.progression_weeks(today, race, ev["sport"])
    start = engine.this_monday(today) + timedelta(weeks=1)
    points = engine.trajectory(ev["sport"], level["weekly_volume"], engine.ceiling(ev["sport"], hours, level), start, weeks)
    store.save_trajectory(conn, ev["id"], points, verdict["level"], verdict.get("basis"))


def _shorter_km(ev: dict, v: dict) -> float | None:
    """A distance of the same profile that would be realistic now, when shorter than the race."""
    km = ev["distance_m"] / 1000 * (v["projected_long"] / rules.REALISTIC) / v["demand"]
    return round(km) if km < ev["distance_m"] / 1000 * 0.95 else None


def _remark(conn, ev: dict, fu: dict, v: dict, today: date, causes: list[str] | None = None) -> dict | None:
    """This week's remark, created or updated; the last one otherwise. At most one per race and week;
    flagged on the Coach tab only when the status changed."""
    week = engine.this_monday(today).isoformat()
    if fu["status"] == "dans_les_temps" and not fu["weeks"]:
        return None  # new plan (just created or replanned), nothing measured yet: nothing to say
    if fu["status"] not in ("en_pause", "synchro") and ev["remarks_enabled"]:
        prev = store.last_remark(conn, ev["id"], before=week)
        prev_status = prev["status"] if prev else "dans_les_temps"
        current = store.remark_of_week(conn, ev["id"], week)
        if fu["status"] != "dans_les_temps" or prev_status != "dans_les_temps" or current:
            store.put_remark(conn, ev["id"], week, fu["status"], fu["adherence"],
                             engine.remark_text(ev["name"], ev["sport"], fu, _shorter_km(ev, v), causes),
                             notify=fu["status"] != prev_status)
    return store.remark_of_week(conn, ev["id"], week) or store.last_remark(conn, ev["id"])


def _season(conn, user_id: int, today: date) -> dict:
    """What the verdicts need from the active plan: its phases and sessions, the longest day, the races."""
    cur = store.plan_version(conn, user_id)
    days = store.days(conn, user_id)
    caps = {k: days.get(k, 0) for k in range(7)} if days else dict(rules.DAY_DEFAULT)
    evs = store.events(conn, user_id)
    return {"phases": store.phases_of(conn, cur["id"]) if cur else [], "sessions": store.planned(conn, cur["id"]) if cur else [],
            "day_cap": max(caps.values()), "days_given": bool(days), "data": cur["data"] if cur else {},
            "events": evs, "names": {e["id"]: e["name"] for e in evs}}


def _verdict(level: dict, ev: dict, hours: float | None, today: date, season: dict, eph: float) -> dict:
    """Brique 1 verdict, from today. For an A race prepared after another A race, the progression is not frozen
    until then: both sports are trained together, so the verdict comes from the longest session the plan gives
    the race (brique 2, section 7, adapted). The directions say which sport to lengthen and which to keep."""
    race = date.fromisoformat(ev["day"])
    v = engine.verdict(level, {**ev, "day": race}, hours, today)
    phase_list, names = season["phases"], season["names"]
    sport = ev["sport"]
    need_min = rules.REALISTIC * (v["demand"] / eph * 60 if sport == "trail" else v["demand"] * 60)
    start = plan.prep_start(phase_list, ev["id"]) if ev["priority"] == "A" and phase_list else None
    mine = [p for p in phase_list if p["event_id"] == ev["id"] and p["type"] in plan.PROGRESSION]
    best = max((s["minutes"] for s in season["sessions"] if s["sport"] == sport and s["role"] != "epreuve"
                and mine and min(p["start"] for p in mine) <= s["day"] <= max(p["end"] for p in mine)), default=None)
    info = (season["data"].get("season") or {}).get(str(ev["id"])) or {}
    limited = best is not None and best < need_min and (info.get("days_limited") or best >= season["day_cap"] - 1)
    if start and start > today and best is not None:
        v = engine.plan_verdict(v, ev, best, eph, limited)
        prev = next((p for p in phase_list if p["type"] == "recuperation" and p["end"] == start - timedelta(days=1)), None)
        after = f", après la récupération de « {names[prev['event_id']]} »" if prev and prev["event_id"] in names else ""
        v["reasons"].insert(1, f"{engine.SPORT_LONG_CAP[sport]} prend le relais le {adapt.day_text(start)}"
                               f"{after}; d'ici là, le plan le garde chaque semaine.")
        v["prep_start"] = start.isoformat()
    # the race prepared now, and the next A race in the other sport
    ph = plan.phase_of(phase_list, engine.this_monday(today)) if phase_list else None
    block = next((e for e in season["events"] if ph and e["id"] == ph["event_id"]), None)
    later = next((e for e in season["events"] if e["priority"] == "A" and e["sport"] != sport and e["day"] > ev["day"]
                  and e["status"] == "active"), None)
    other = later or (block if block and block["sport"] != sport else None)
    v["directions"] = engine.directions(ev, block, later, need_min, limited, season["days_given"]) \
        if phase_list and other else []
    return v


def _causes(ev: dict, phase_list: list, acts: list, today: date, hrmax: int | None, on_track: bool) -> list[tuple]:
    """Brique 2 remarks: not enough D+ in the specific phase, too much intensity."""
    out = []
    m = engine.this_monday(today)
    if ev["sport"] == "trail" and ev["elevation_m"] and phase_list:
        weeks = [m - timedelta(weeks=k) for k in range(1, rules.DPLUS_LOW_WEEKS + 1)]
        phs = [plan.phase_of(phase_list, w) for w in weeks]
        if all(p and p["type"] == "specifique" and p["event_id"] == ev["id"] for p in phs):
            d = [sum(a["elevation_m"] or 0 for a in acts if a["sport"] == "trail" and not a.get("duplicate_of")
                     and w <= datetime.fromisoformat(a["start"]).date() < w + timedelta(weeks=1)) for w in weeks]
            if all(x < rules.DPLUS_LOW * ev["elevation_m"] for x in d):
                head = "Volume correct, mais pas assez de D+" if on_track else "Pas assez de D+ non plus"
                out.append(("dplus", f"{head}: {engine.fr(sum(d) / len(d), 0)} m par semaine ces 2 dernières semaines, "
                                     f"pour {engine.fr(ev['elevation_m'], 0)} m le jour J. Mets du dénivelé dans ta sortie "
                                     "longue et tes côtes."))
    share = load.easy_share(acts, today, hrmax)
    if share is not None and share < rules.EASY_REMARK:
        out.append(("intensite", f"Intensité déséquilibrée: {round(share * 100)} % de ton temps en facile ces 3 "
                                 "dernières semaines, pour environ 80 % visés. Ralentis tes sorties faciles: tu dois "
                                 "pouvoir parler."))
    return out


def _with_verdicts(conn, user_id: int, today: date) -> list[dict]:
    """Each race with its verdict (recomputed from the current level, stored when it changed) and its follow-up."""
    level, avail = _level(conn, user_id, today), store.availability(conn, user_id)
    bilan_ids = {s: store.save_bilan(conn, user_id, level[s], rules.VERSION) for s in SPORTS}
    acts = store.all_activities(conn, user_id, importer.window_start(today).isoformat())
    done = {s: engine.realized(acts, s, today) for s in SPORTS}
    sync_ok, paused = _sync_ok(conn, user_id, today), bool(store.active_pause(conn, user_id))
    cur = store.plan_version(conn, user_id)
    season = _season(conn, user_id, today)
    phase_list = season["phases"]
    eph = level["trail"]["effort_per_hour"] or rules.SPORTS["trail"]["effort_per_hour"]
    birth = conn.execute("SELECT birth_year FROM users WHERE id = ?", (user_id,)).fetchone()[0]
    hrmax = load.hr_max(birth, today)
    evs = season["events"]
    out = []
    for ev in evs:
        race = date.fromisoformat(ev["day"])
        ev["verdict"] = ev["follow_up"] = ev["remark"] = None
        if race > today:
            v = _verdict(level[ev["sport"]], ev, avail.get(ev["sport"]), today, season, eph)
            store.save_verdict(conn, ev["id"], bilan_ids[ev["sport"]], v)
            traj = store.trajectory(conn, ev["id"])
            if traj is None:  # race created before the follow-up existed
                _new_trajectory(conn, ev, level[ev["sport"]], avail.get(ev["sport"]), v, today)
                traj = store.trajectory(conn, ev["id"])
            expected, start_level, basis = traj
            if basis != v.get("basis"):  # computed another way since: not a drop in level
                store.rebase_trajectory(conn, ev["id"], v["level"], v.get("basis"), engine.this_monday(today).isoformat())
                start_level = v["level"]
            if cur:  # the expected volume comes from the accepted plan
                expected = {**expected, **(planner.expected_volume(conn, user_id, ev["sport"], eph) or {})}
            fu = engine.follow_up(expected, done[ev["sport"]], today, start_level, v["level"], sync_ok, paused)
            causes = []
            if fu["status"] not in ("en_pause", "synchro"):
                causes = _causes(ev, phase_list, acts, today, hrmax,
                                 fu["adherence"] is None or fu["adherence"] >= rules.ON_TRACK)
                if causes and fu["status"] == "dans_les_temps":
                    fu["status"] = "a_surveiller"
            fu["causes"] = [c[0] for c in causes]
            ev.update(verdict=v, follow_up=fu, remark=_remark(conn, ev, fu, v, today, [c[1] for c in causes]))
        ev["remarks_enabled"] = bool(ev["remarks_enabled"])
        out.append(ev)
    return out


def _replan(conn, user_id: int, event_ids: list[int] | None, today: date) -> None:
    """New trajectories from the current level: after a race is changed, on "resume the recomputed plan",
    or when a pause ends."""
    level, avail = _level(conn, user_id, today), store.availability(conn, user_id)
    season = _season(conn, user_id, today)
    eph = level["trail"]["effort_per_hour"] or rules.SPORTS["trail"]["effort_per_hour"]
    for ev in season["events"]:
        race = date.fromisoformat(ev["day"])
        if race <= today or (event_ids is not None and ev["id"] not in event_ids):
            continue
        v = _verdict(level[ev["sport"]], ev, avail.get(ev["sport"]), today, season, eph)  # same as the follow-up
        _new_trajectory(conn, ev, level[ev["sport"]], avail.get(ev["sport"]), v, today)


@router.get("/level")
def get_level(user=Depends(current_user)):
    """Level per sport (bilan of the last 12 full weeks), availability and last imports."""
    today = date.today()
    with db() as conn:
        return {"level": _level(conn, user["id"], today), "availability": store.availability(conn, user["id"]),
                "pause": store.active_pause(conn, user["id"]), "days": store.days(conn, user["id"]),
                "sync": store.sync_status(conn, user["id"]), "strava_connected": bool(user["strava_refresh"])}


class Availability(BaseModel):
    trail: float | None = Field(None, ge=0, le=40)  # hours a week; 0 or empty = not given
    mtb: float | None = Field(None, ge=0, le=40)


@router.put("/availability")
def put_availability(body: Availability, user=Depends(current_user)):
    with db() as conn:
        for s in SPORTS:
            store.set_availability(conn, user["id"], s, getattr(body, s))
        planner.changed(conn, user, date.today(), "Disponibilités modifiées.")
        return {"availability": store.availability(conn, user["id"]), "events": _with_verdicts(conn, user["id"], date.today())}


class Event(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    sport: str = Field(pattern="^(trail|mtb)$")
    day: date
    distance_km: float = Field(gt=0, le=400)
    elevation_m: float = Field(0, ge=0, le=20000)
    target_time_s: int | None = Field(None, gt=0, le=7 * 86400)
    priority: str = Field("A", pattern="^[ABC]$")


def _check(body: Event) -> None:
    if body.day <= date.today():
        raise HTTPException(400, "La date de l'épreuve est passée")


@router.get("/events")
def list_events(user=Depends(current_user)):
    with db() as conn:
        return {"events": _with_verdicts(conn, user["id"], date.today())}


@router.post("/events")
def create_event(body: Event, user=Depends(current_user)):
    _check(body)
    with db() as conn:
        eid = conn.execute(
            "INSERT INTO coach_events (user_id, name, sport, day, distance_m, elevation_m, target_time_s, priority, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user["id"], body.name.strip(), body.sport, body.day.isoformat(), body.distance_km * 1000, body.elevation_m,
             body.target_time_s, body.priority, datetime.now().isoformat(timespec="seconds"))).lastrowid
        _replan(conn, user["id"], [eid], date.today())
        planner.changed(conn, user, date.today(), f"Objectif ajouté: {body.name.strip()}.")
        evs = _with_verdicts(conn, user["id"], date.today())
    return {"event": next(e for e in evs if e["id"] == eid), "events": evs}


@router.put("/events/{event_id}")
def update_event(event_id: int, body: Event, user=Depends(current_user)):
    _check(body)
    with db() as conn:
        cur = conn.execute(
            "UPDATE coach_events SET name = ?, sport = ?, day = ?, distance_m = ?, elevation_m = ?, target_time_s = ?, "
            "priority = ? WHERE id = ? AND user_id = ?",
            (body.name.strip(), body.sport, body.day.isoformat(), body.distance_km * 1000, body.elevation_m,
             body.target_time_s, body.priority, event_id, user["id"]))
        if not cur.rowcount:
            raise HTTPException(404, "Objectif introuvable")
        _replan(conn, user["id"], [event_id], date.today())  # a changed race gets a new trajectory
        planner.changed(conn, user, date.today(), f"Objectif modifié: {body.name.strip()}.")
        evs = _with_verdicts(conn, user["id"], date.today())
    return {"event": next(e for e in evs if e["id"] == event_id), "events": evs}


@router.delete("/events/{event_id}")
def delete_event(event_id: int, user=Depends(current_user)):
    with db() as conn:
        name = conn.execute("SELECT name FROM coach_events WHERE id = ? AND user_id = ?", (event_id, user["id"])).fetchone()
        conn.execute("DELETE FROM coach_events WHERE id = ? AND user_id = ?", (event_id, user["id"]))
        if name and store.plan_version(conn, user["id"]):
            planner.changed(conn, user, date.today(), f"Objectif supprimé: {name[0]}.")
    return {"ok": True}


# ---------- follow-up: remarks, actions, pauses ----------
@router.get("/notifications")
def notifications(user=Depends(current_user)):
    """Remarks whose status changed and not seen yet (the dot on the Coach tab). Evaluates the week first."""
    with db() as conn:
        _with_verdicts(conn, user["id"], date.today())
        return {"unseen": store.unseen(conn, user["id"]), "pause": store.active_pause(conn, user["id"])}


@router.post("/remarks/seen")
def remarks_seen(user=Depends(current_user)):
    with db() as conn:
        store.mark_seen(conn, user["id"])
    return {"ok": True}


class EventPatch(BaseModel):
    remarks_enabled: bool


@router.patch("/events/{event_id}")
def patch_event(event_id: int, body: EventPatch, user=Depends(current_user)):
    """Remarks on or off for a race (its status stays visible)."""
    with db() as conn:
        cur = conn.execute("UPDATE coach_events SET remarks_enabled = ? WHERE id = ? AND user_id = ?",
                           (int(body.remarks_enabled), event_id, user["id"]))
        if not cur.rowcount:
            raise HTTPException(404, "Objectif introuvable")
    return {"ok": True}


class Action(BaseModel):
    action: str = Field(pattern="^(replan|reduce|priority_B|priority_C|pause)$")


@router.post("/events/{event_id}/action")
def event_action(event_id: int, body: Action, user=Depends(current_user)):
    """Answer to a remark. replan: new trajectory from the real level, without catching up the missed volume;
    priority_B/C: the race becomes secondary. reduce and pause open their own form on the page."""
    today = date.today()
    with db() as conn:
        ev = conn.execute("SELECT * FROM coach_events WHERE id = ? AND user_id = ?", (event_id, user["id"])).fetchone()
        if not ev:
            raise HTTPException(404, "Objectif introuvable")
        if body.action == "replan":
            _replan(conn, user["id"], [event_id], today)
        elif body.action.startswith("priority_"):
            conn.execute("UPDATE coach_events SET priority = ? WHERE id = ?", (body.action[-1], event_id))
            if store.plan_version(conn, user["id"]):
                planner.changed(conn, user, today, f"« {ev['name']} » passe en priorité {body.action[-1]}.")
        conn.execute("UPDATE coach_remarks SET action = ? WHERE event_id = ? AND week = ?",
                     (body.action, event_id, engine.this_monday(today).isoformat()))
        return {"events": _with_verdicts(conn, user["id"], today)}


class Pause(BaseModel):
    reason: str = Field(pattern="^(maladie|blessure|autre)$")


@router.post("/pause")
def start_pause(body: Pause, user=Depends(current_user)):
    """Illness, injury or break: remarks and follow-up are suspended until the user resumes."""
    with db() as conn:
        if not store.active_pause(conn, user["id"]):
            conn.execute("INSERT INTO coach_pauses (user_id, reason, start) VALUES (?, ?, ?)",
                         (user["id"], body.reason, date.today().isoformat()))
        return {"pause": store.active_pause(conn, user["id"])}


@router.post("/pause/end")
def end_pause(user=Depends(current_user)):
    """Back to training: the plans start again from the real level, nothing to catch up."""
    today = date.today()
    with db() as conn:
        pause = store.active_pause(conn, user["id"])
        conn.execute("UPDATE coach_pauses SET end = ? WHERE user_id = ? AND end IS NULL", (today.isoformat(), user["id"]))
        _replan(conn, user["id"], None, today)
        if pause:
            planner.resumed(conn, user, today, pause)
        return {"pause": None, "events": _with_verdicts(conn, user["id"], today)}


# ---------- plan (brique 2) ----------
@router.get("/plan")
def get_plan(week: date | None = None, user=Depends(current_user)):
    """Calendar of the phases, one week of sessions (planned and done), the changes and the load."""
    with db() as conn:
        return planner.view(conn, user, date.today(), week)


@router.get("/library")
def get_library():
    return {"version": library.VERSION, "sessions": library.SESSIONS}


class Days(BaseModel):
    days: list[int | None] = Field(min_length=7, max_length=7)  # minutes, Monday first; all None = not given


@router.put("/days")
def put_days(body: Days, user=Depends(current_user)):
    if any(m is not None and not 0 <= m <= 24 * 60 for m in body.days):
        raise HTTPException(422, "Durée de 0 à 24 h par jour")
    with db() as conn:
        store.set_days(conn, user["id"], body.days)
        if store.plan_version(conn, user["id"]):
            planner.changed(conn, user, date.today(), "Jours disponibles modifiés.")
        return {"days": store.days(conn, user["id"])}


class Move(BaseModel):
    day: date


@router.post("/plan/sessions/{session_id}/move")
def move_session(session_id: int, body: Move, user=Depends(current_user)):
    with db() as conn:
        try:
            planner.move(conn, user, date.today(), session_id, body.day)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return planner.view(conn, user, date.today(), body.day)


def _plan_action(fn, user, *args):
    with db() as conn:
        try:
            fn(conn, user, *args)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return planner.view(conn, user, date.today())


@router.post("/plan/undo")
def undo_change(user=Depends(current_user)):
    return _plan_action(planner.undo, user, date.today())


@router.post("/plan/confirm")
def confirm_change(user=Depends(current_user)):
    return _plan_action(planner.confirm, user, date.today())


@router.post("/plan/reject")
def reject_change(user=Depends(current_user)):
    return _plan_action(lambda conn, u: planner.reject(conn, u), user)


class Rpe(BaseModel):
    rpe: int | None = Field(None, ge=1, le=10)


@router.patch("/activities/{activity_id}")
def set_rpe(activity_id: int, body: Rpe, user=Depends(current_user)):
    """Perceived effort of an activity, 1 (very easy) to 10 (maximal): the load uses it instead of an estimate."""
    with db() as conn:
        if not store.set_rpe(conn, user["id"], activity_id, body.rpe):
            raise HTTPException(404, "Activité introuvable")
    return {"ok": True}


# ---------- session of the day (brique 3) ----------
class Profile(BaseModel):
    home_trainer: bool = False
    treadmill: bool = False
    light: bool = False
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)


@router.put("/profile")
def put_profile(body: Profile, user=Depends(current_user)):
    """Equipment and approximate position: only kept rounded to 0.1° (about 10 km)."""
    with db() as conn:
        return daily.set_profile(conn, user["id"], body.model_dump())


@router.get("/today")
def get_today(user=Depends(current_user)):
    today = date.today()
    with db() as conn:
        cur = daily.latest(conn, user["id"], today)
        return {"profile": daily.profile(conn, user["id"]), "defaults": daily.defaults(conn, user, today),
                "reco": daily.view(conn, cur["id"]) if cur else None,
                "feedback_due": daily.feedback_due(conn, user, today), "pain_zones": list(td.PAIN_ZONES)}


class TodayIn(BaseModel):
    minutes: int = Field(ge=5, le=600)
    form: int = Field(3, ge=1, le=5)
    sick: bool = False
    alarm: bool = False
    pain_zone: str | None = None
    pain_strong: bool = False
    home_trainer: bool | None = None
    treadmill: bool | None = None
    light: bool | None = None


@router.post("/today")
def post_today(body: TodayIn, user=Depends(current_user)):
    if body.pain_zone and body.pain_zone not in td.PAIN_ZONES:
        raise HTTPException(422, "Zone de douleur inconnue")
    with db() as conn:
        return daily.recommend(conn, user, body.model_dump(), datetime.now())


class Choice(BaseModel):
    choice: str = Field(pattern="^(main|alternative|autre|repos)$")


@router.post("/today/{reco_id}/choice")
def post_choice(reco_id: int, body: Choice, user=Depends(current_user)):
    with db() as conn:
        try:
            return daily.choose(conn, user, reco_id, body.choice, datetime.now())
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


class Feedback(BaseModel):
    rpe: int = Field(ge=1, le=10)
    pain_zone: str | None = None


@router.post("/today/{reco_id}/feedback")
def post_feedback(reco_id: int, body: Feedback, user=Depends(current_user)):
    if body.pain_zone and body.pain_zone not in td.PAIN_ZONES:
        raise HTTPException(422, "Zone de douleur inconnue")
    with db() as conn:
        try:
            daily.feedback(conn, user, reco_id, body.rpe, body.pain_zone)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"ok": True, "feedback_due": daily.feedback_due(conn, user, date.today())}


@router.get("/journal")
def get_journal(user=Depends(current_user)):
    with db() as conn:
        return daily.journal(conn, user["id"])


class FreeText(BaseModel):
    text: str = Field(min_length=2, max_length=500)


@router.post("/today/parse")
async def parse_today(body: FreeText, user=Depends(current_user)):
    """A sentence ("1 h, jambes lourdes, il pleut") -> the form's fields, by the local model; shown before computing.
    Only the sentence is sent to the model, never the position."""
    from ..app import _chat  # late import: app imports this router
    raw = await _chat({"role": "user", "content": daily.PARSE_PROMPT + body.text}, daily.PARSE_SCHEMA)
    return daily.clean_parsed(raw)


# ---------- nutrition (brique 4) ----------
class NutritionProfile(BaseModel):
    consent: bool = False             # explicit consent to keep health data
    pregnant: bool = False
    eating_disorder: bool = False
    diabetes: bool = False
    fixed_excludes_sport: bool = False


@router.get("/nutrition/profile")
def get_nutrition_profile(user=Depends(current_user)):
    with db() as conn:
        return nutriday.profile(conn, user["id"])


@router.put("/nutrition/profile")
def put_nutrition_profile(body: NutritionProfile, user=Depends(current_user)):
    if not body.consent and (body.pregnant or body.eating_disorder or body.diabetes):
        raise HTTPException(422, "Ton accord est nécessaire pour enregistrer une donnée de santé")
    with db() as conn:
        return nutriday.set_profile(conn, user["id"], body.model_dump())


@router.delete("/nutrition")
def delete_nutrition(user=Depends(current_user)):
    """Erases the nutrition profile (health data) and the kept daily targets."""
    with db() as conn:
        nutriday.delete_data(conn, user["id"])
    return {"ok": True}


@router.get("/nutrition/export")
def export_nutrition(user=Depends(current_user)):
    with db() as conn:
        return nutriday.export(conn, user["id"])


class Fuel(BaseModel):
    duration_min: int | None = Field(None, ge=30, le=48 * 60)  # None: estimated from the level
    water_ml_h: int = Field(500, ge=400, le=800)
    aid_min: list[int] = Field(default_factory=list, max_length=30)


def _fuel(fn, user, *args):
    with db() as conn:
        try:
            return fn(conn, user, *args)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@router.get("/events/{event_id}/fuel")
def get_fuel(event_id: int, user=Depends(current_user)):
    return _fuel(nutriday.fuel, user, event_id)


@router.put("/events/{event_id}/fuel")
def put_fuel(event_id: int, body: Fuel, user=Depends(current_user)):
    return _fuel(nutriday.set_fuel, user, event_id, body.duration_min * 60 if body.duration_min else None,
                 body.water_ml_h, [m for m in body.aid_min if m > 0])


class FuelTest(BaseModel):
    activity_id: int


@router.post("/events/{event_id}/fuel/tests")
def add_fuel_test(event_id: int, body: FuelTest, user=Depends(current_user)):
    return _fuel(nutriday.add_test, user, event_id, body.activity_id)
