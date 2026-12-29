"""Coach API (/api/coach): import of the training history, activities."""

from datetime import date, datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import current_user
from ..db import db
from ..limits import RateLimit
from . import engine, importer, rules, store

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
    store.save_trajectory(conn, ev["id"], points, verdict["level"])


def _shorter_km(ev: dict, v: dict) -> float | None:
    """A distance of the same profile that would be realistic now, when shorter than the race."""
    km = ev["distance_m"] / 1000 * (v["projected_long"] / rules.REALISTIC) / v["demand"]
    return round(km) if km < ev["distance_m"] / 1000 * 0.95 else None


def _remark(conn, ev: dict, fu: dict, v: dict, today: date) -> dict | None:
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
                             engine.remark_text(ev["name"], ev["sport"], fu, _shorter_km(ev, v)),
                             notify=fu["status"] != prev_status)
    return store.remark_of_week(conn, ev["id"], week) or store.last_remark(conn, ev["id"])


def _with_verdicts(conn, user_id: int, today: date) -> list[dict]:
    """Each race with its verdict (recomputed from the current level, stored when it changed) and its follow-up."""
    level, avail = _level(conn, user_id, today), store.availability(conn, user_id)
    bilan_ids = {s: store.save_bilan(conn, user_id, level[s], rules.VERSION) for s in SPORTS}
    acts = store.all_activities(conn, user_id, importer.window_start(today).isoformat())
    done = {s: engine.realized(acts, s, today) for s in SPORTS}
    sync_ok, paused = _sync_ok(conn, user_id, today), bool(store.active_pause(conn, user_id))
    out = []
    for ev in store.events(conn, user_id):
        race = date.fromisoformat(ev["day"])
        ev["verdict"] = ev["follow_up"] = ev["remark"] = None
        if race > today:
            v = engine.verdict(level[ev["sport"]], {**ev, "day": race}, avail.get(ev["sport"]), today)
            store.save_verdict(conn, ev["id"], bilan_ids[ev["sport"]], v)
            traj = store.trajectory(conn, ev["id"])
            if traj is None:  # race created before the follow-up existed
                _new_trajectory(conn, ev, level[ev["sport"]], avail.get(ev["sport"]), v, today)
                traj = store.trajectory(conn, ev["id"])
            expected, start_level = traj
            fu = engine.follow_up(expected, done[ev["sport"]], today, start_level, v["level"], sync_ok, paused)
            ev.update(verdict=v, follow_up=fu, remark=_remark(conn, ev, fu, v, today))
        ev["remarks_enabled"] = bool(ev["remarks_enabled"])
        out.append(ev)
    return out


def _replan(conn, user_id: int, event_ids: list[int] | None, today: date) -> None:
    """New trajectories from the current level: after a race is changed, on "resume the recomputed plan",
    or when a pause ends."""
    level, avail = _level(conn, user_id, today), store.availability(conn, user_id)
    for ev in store.events(conn, user_id):
        race = date.fromisoformat(ev["day"])
        if race <= today or (event_ids is not None and ev["id"] not in event_ids):
            continue
        v = engine.verdict(level[ev["sport"]], {**ev, "day": race}, avail.get(ev["sport"]), today)
        _new_trajectory(conn, ev, level[ev["sport"]], avail.get(ev["sport"]), v, today)


@router.get("/level")
def get_level(user=Depends(current_user)):
    """Level per sport (bilan of the last 12 full weeks), availability and last imports."""
    today = date.today()
    with db() as conn:
        return {"level": _level(conn, user["id"], today), "availability": store.availability(conn, user["id"]),
                "pause": store.active_pause(conn, user["id"]),
                "sync": store.sync_status(conn, user["id"]), "strava_connected": bool(user["strava_refresh"])}


class Availability(BaseModel):
    trail: float | None = Field(None, ge=0, le=40)  # hours a week; 0 or empty = not given
    mtb: float | None = Field(None, ge=0, le=40)


@router.put("/availability")
def put_availability(body: Availability, user=Depends(current_user)):
    with db() as conn:
        for s in SPORTS:
            store.set_availability(conn, user["id"], s, getattr(body, s))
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
        evs = _with_verdicts(conn, user["id"], date.today())
    return {"event": next(e for e in evs if e["id"] == event_id), "events": evs}


@router.delete("/events/{event_id}")
def delete_event(event_id: int, user=Depends(current_user)):
    with db() as conn:
        conn.execute("DELETE FROM coach_events WHERE id = ? AND user_id = ?", (event_id, user["id"]))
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
        conn.execute("UPDATE coach_pauses SET end = ? WHERE user_id = ? AND end IS NULL", (today.isoformat(), user["id"]))
        _replan(conn, user["id"], None, today)
        return {"pause": None, "events": _with_verdicts(conn, user["id"], today)}
