"""Coach API (/api/coach): import of the training history, activities."""

from datetime import date, datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException

from ..auth import current_user
from ..db import db
from ..limits import RateLimit
from . import importer, store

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
