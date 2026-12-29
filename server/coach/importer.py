"""Activities from Strava (and later Garmin) -> the internal format, and duplicates between sources.

Internal activity: {source, source_id, name, sport_type, sport, start, duration_s, distance_m, elevation_m,
hr_avg, power_avg, indoor}. The coach's engine only ever sees this format, never a source.

Sport families (docs/coach/SPEC-coach-brique-1.md, "Sports"):
- trail: road running, trail, treadmill; volume in km-effort (km + D+ / 100)
- mtb: mountain bike, road, gravel, home trainer; volume in hours
- autre: everything else (e-bikes too: the effort isn't comparable), recorded but not used
"""

from datetime import date, datetime, timedelta

import httpx

STRAVA_API = "https://www.strava.com/api/v3"
WEEKS = 12
PAGE = 200
MAX_PAGES = 10

TRAIL = {"Run", "TrailRun", "VirtualRun"}
MTB = {"Ride", "MountainBikeRide", "GravelRide", "VirtualRide"}
VIRTUAL = {"VirtualRun", "VirtualRide"}

DUP_START_S = 5 * 60   # duplicates: starts less than 5 min apart…
DUP_DURATION = 0.10    # …and durations less than 10 % apart


def family(sport_type: str) -> str:
    return "trail" if sport_type in TRAIL else "mtb" if sport_type in MTB else "autre"


def window_start(today: date) -> date:
    """Monday of the 12th full week before this one: the bilan's window, plus the week in progress."""
    return today - timedelta(days=today.weekday(), weeks=WEEKS)


def _num(v) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def from_strava(a: dict) -> dict:
    """One activity of GET /athlete/activities -> internal format. ValueError when it can't be read."""
    try:
        start = datetime.fromisoformat(str(a["start_date_local"]).rstrip("Z"))  # local time, wrongly suffixed Z
        duration = int(a.get("moving_time") or a.get("elapsed_time") or 0)
        source_id = str(a["id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"activité illisible ({exc.__class__.__name__})") from exc
    if duration <= 0:
        raise ValueError("activité sans durée")
    sport_type = a.get("sport_type") or a.get("type") or ""
    return {
        "source": "strava", "source_id": source_id,
        "name": (a.get("name") or sport_type or "Activité")[:120],
        "sport_type": sport_type, "sport": family(sport_type),
        "start": start.isoformat(timespec="seconds"), "duration_s": duration,
        "distance_m": max(0.0, _num(a.get("distance")) or 0.0),
        "elevation_m": max(0.0, _num(a.get("total_elevation_gain")) or 0.0),
        "hr_avg": _num(a.get("average_heartrate")) if a.get("has_heartrate") else None,
        # Strava estimates a power for rides without a power meter: only a measured one is kept
        "power_avg": _num(a.get("average_watts")) if a.get("device_watts") else None,
        "indoor": bool(a.get("trainer")) or sport_type in VIRTUAL,
    }


def fetch_strava(token: str, after: datetime, client: httpx.Client | None = None) -> list[dict]:
    """Summaries of every activity since `after`, page by page (no per-activity detail: it costs quota)."""
    own = client is None
    client = client or httpx.Client(timeout=20)
    try:
        out = []
        for page in range(1, MAX_PAGES + 1):
            r = client.get(f"{STRAVA_API}/athlete/activities", headers={"Authorization": f"Bearer {token}"},
                           params={"after": int(after.timestamp()), "per_page": PAGE, "page": page})
            r.raise_for_status()
            batch = r.json()
            out += batch
            if len(batch) < PAGE:
                break
        return out
    finally:
        if own:
            client.close()


def richness(a: dict) -> int:
    """Which copy of a session to keep: power > heart rate > duration only."""
    return 3 if a.get("power_avg") else 2 if a.get("hr_avg") else 1


def same_session(a: dict, b: dict) -> bool:
    """The same session recorded by two sources (a watch and Strava, say)."""
    if a["source"] == b["source"] or a["sport"] != b["sport"]:
        return False
    gap = abs((datetime.fromisoformat(a["start"]) - datetime.fromisoformat(b["start"])).total_seconds())
    longest = max(a["duration_s"], b["duration_s"])
    return gap < DUP_START_S and abs(a["duration_s"] - b["duration_s"]) < DUP_DURATION * longest


def duplicates(activities: list[dict]) -> dict:
    """{id of the copy dropped: id of the copy kept}, for activities that carry an "id"."""
    acts = sorted(activities, key=lambda a: a["start"])
    out: dict = {}
    for i, a in enumerate(acts):
        if a["id"] in out:
            continue
        for b in acts[i + 1:]:
            if (datetime.fromisoformat(b["start"]) - datetime.fromisoformat(a["start"])).total_seconds() >= DUP_START_S:
                break
            if b["id"] in out or not same_session(a, b):
                continue
            keep, drop = (a, b) if richness(a) >= richness(b) else (b, a)
            out[drop["id"]] = keep["id"]
            if drop is a:
                break
    return out
