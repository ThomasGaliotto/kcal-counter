"""Coach API (/api/coach): import of the training history, activities."""

from datetime import date, datetime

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


def _with_verdicts(conn, user_id: int, today: date) -> list[dict]:
    """Each race with its verdict, recomputed from the current level (stored when it changed)."""
    level, avail = _level(conn, user_id, today), store.availability(conn, user_id)
    bilan_ids = {s: store.save_bilan(conn, user_id, level[s], rules.VERSION) for s in SPORTS}
    out = []
    for ev in store.events(conn, user_id):
        race = date.fromisoformat(ev["day"])
        if race <= today:
            ev["verdict"] = None  # past race: no verdict any more
        else:
            ev["verdict"] = engine.verdict(level[ev["sport"]], {**ev, "day": race}, avail.get(ev["sport"]), today)
            store.save_verdict(conn, ev["id"], bilan_ids[ev["sport"]], ev["verdict"])
        out.append(ev)
    return out


@router.get("/level")
def get_level(user=Depends(current_user)):
    """Level per sport (bilan of the last 12 full weeks), availability and last imports."""
    today = date.today()
    with db() as conn:
        return {"level": _level(conn, user["id"], today), "availability": store.availability(conn, user["id"]),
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
        evs = _with_verdicts(conn, user["id"], date.today())
    return {"event": next(e for e in evs if e["id"] == event_id), "events": evs}


@router.delete("/events/{event_id}")
def delete_event(event_id: int, user=Depends(current_user)):
    with db() as conn:
        conn.execute("DELETE FROM coach_events WHERE id = ? AND user_id = ?", (event_id, user["id"]))
    return {"ok": True}
