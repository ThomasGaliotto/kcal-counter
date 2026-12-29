"""Coach data in SQLite: activities and import status."""

import json
from datetime import date, datetime

from . import importer

FIELDS = ("name", "sport_type", "sport", "start", "duration_s", "distance_m", "elevation_m", "hr_avg", "power_avg",
          "indoor")


def upsert(conn, user_id: int, act: dict) -> str:
    """Save an activity; "imported" when new, "updated" when already there (its RPE is kept)."""
    row = conn.execute("SELECT id FROM activities WHERE user_id = ? AND source = ? AND source_id = ?",
                       (user_id, act["source"], act["source_id"])).fetchone()
    values = [act[k] if k != "indoor" else int(act[k]) for k in FIELDS]
    now = datetime.now().isoformat(timespec="seconds")
    if row:
        conn.execute(f"UPDATE activities SET {', '.join(f'{k} = ?' for k in FIELDS)}, imported_at = ? WHERE id = ?",
                     (*values, now, row["id"]))
        return "updated"
    conn.execute(f"INSERT INTO activities (user_id, source, source_id, {', '.join(FIELDS)}, imported_at) "
                 f"VALUES (?, ?, ?, {', '.join('?' * len(FIELDS))}, ?)",
                 (user_id, act["source"], act["source_id"], *values, now))
    return "imported"


def mark_duplicates(conn, user_id: int, since: str) -> int:
    """Link each session recorded by two sources to the copy kept; returns how many copies are set aside."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, source, sport, start, duration_s, hr_avg, power_avg FROM activities WHERE user_id = ? AND start >= ?",
        (user_id, since)).fetchall()]
    dups = importer.duplicates(rows)
    conn.execute("UPDATE activities SET duplicate_of = NULL WHERE user_id = ? AND start >= ?", (user_id, since))
    for drop, keep in dups.items():
        conn.execute("UPDATE activities SET duplicate_of = ? WHERE id = ?", (keep, drop))
    return len(dups)


def record_sync(conn, user_id: int, source: str, result: dict | None = None, error: str | None = None) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    if error:
        conn.execute("INSERT INTO coach_sync (user_id, source, last_try, last_error) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT (user_id, source) DO UPDATE SET last_try = excluded.last_try, last_error = excluded.last_error",
                     (user_id, source, now, error))
    else:
        conn.execute("INSERT INTO coach_sync (user_id, source, last_try, last_ok, result) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT (user_id, source) DO UPDATE SET last_try = excluded.last_try, last_ok = excluded.last_ok, "
                     "last_error = NULL, result = excluded.result",
                     (user_id, source, now, now, json.dumps(result)))


def sync_status(conn, user_id: int) -> dict:
    return {r["source"]: {"last_try": r["last_try"], "last_ok": r["last_ok"], "last_error": r["last_error"],
                          "result": json.loads(r["result"]) if r["result"] else None}
            for r in conn.execute("SELECT * FROM coach_sync WHERE user_id = ?", (user_id,)).fetchall()}


def activities(conn, user_id: int, since: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM activities WHERE user_id = ? AND start >= ? ORDER BY start DESC",
                        (user_id, since)).fetchall()
    return [{**dict(r), "indoor": bool(r["indoor"])} for r in rows]


# ---------- level, availability, events, verdicts ----------
def all_activities(conn, user_id: int, since: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT sport, start, duration_s, distance_m, elevation_m, duplicate_of FROM activities "
        "WHERE user_id = ? AND start >= ?", (user_id, since)).fetchall()]


def availability(conn, user_id: int) -> dict:
    return {r["sport"]: r["max_hours_week"]
            for r in conn.execute("SELECT sport, max_hours_week FROM coach_availability WHERE user_id = ?", (user_id,))}


def set_availability(conn, user_id: int, sport: str, hours: float | None) -> None:
    if hours:
        conn.execute("INSERT INTO coach_availability (user_id, sport, max_hours_week) VALUES (?, ?, ?) "
                     "ON CONFLICT (user_id, sport) DO UPDATE SET max_hours_week = excluded.max_hours_week",
                     (user_id, sport, hours))
    else:
        conn.execute("DELETE FROM coach_availability WHERE user_id = ? AND sport = ?", (user_id, sport))


def save_bilan(conn, user_id: int, b: dict, version: str) -> int:
    """Keeps a new row only when the level changed since the last one (history, never overwritten)."""
    last = conn.execute("SELECT id, data FROM coach_bilans WHERE user_id = ? AND sport = ? ORDER BY id DESC LIMIT 1",
                        (user_id, b["sport"])).fetchone()
    if last and json.loads(last["data"]) == b:
        return last["id"]
    return conn.execute("INSERT INTO coach_bilans (user_id, sport, computed_at, data, rules_version) VALUES (?, ?, ?, ?, ?)",
                        (user_id, b["sport"], datetime.now().isoformat(timespec="seconds"), json.dumps(b), version)).lastrowid


def save_verdict(conn, event_id: int, bilan_id: int, v: dict) -> None:
    last = conn.execute("SELECT data FROM coach_verdicts WHERE event_id = ? ORDER BY id DESC LIMIT 1", (event_id,)).fetchone()
    if last and json.loads(last["data"]) == v:
        return
    conn.execute("INSERT INTO coach_verdicts (event_id, bilan_id, computed_at, level, ratio, data, rules_version) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (event_id, bilan_id, datetime.now().isoformat(timespec="seconds"),
                                                  v["level"], v["ratio"], json.dumps(v), v["rules_version"]))


def events(conn, user_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM coach_events WHERE user_id = ? ORDER BY day", (user_id,))]


# ---------- trajectory, remarks, pauses ----------
def save_trajectory(conn, event_id: int, points: list, start_level: str) -> int:
    """A new version of the expected weekly volume (older versions are kept)."""
    row = conn.execute("SELECT MAX(version) AS v FROM coach_trajectories WHERE event_id = ?", (event_id,)).fetchone()
    version = (row["v"] or 0) + 1
    now = datetime.now().isoformat(timespec="seconds")
    for week, expected in points:
        conn.execute("INSERT INTO coach_trajectories (event_id, version, week, expected, created_at, start_level) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (event_id, version, week.isoformat(), expected, now, start_level))
    if not points:  # race too close for any progression week: an empty version still records the start level
        conn.execute("INSERT INTO coach_trajectories (event_id, version, week, expected, created_at, start_level) "
                     "VALUES (?, ?, '', 0, ?, ?)", (event_id, version, now, start_level))
    return version


def trajectory(conn, event_id: int) -> tuple[dict, str] | None:
    """Latest version: ({Monday: expected}, verdict level when it was set), or None."""
    row = conn.execute("SELECT MAX(version) AS v FROM coach_trajectories WHERE event_id = ?", (event_id,)).fetchone()
    if not row["v"]:
        return None
    rows = conn.execute("SELECT week, expected, start_level FROM coach_trajectories WHERE event_id = ? AND version = ?",
                        (event_id, row["v"])).fetchall()
    return {date.fromisoformat(r["week"]): r["expected"] for r in rows if r["week"]}, rows[0]["start_level"]


def active_pause(conn, user_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM coach_pauses WHERE user_id = ? AND end IS NULL ORDER BY id DESC LIMIT 1",
                       (user_id,)).fetchone()
    return dict(row) if row else None


def remark_of_week(conn, event_id: int, week: str) -> dict | None:
    row = conn.execute("SELECT * FROM coach_remarks WHERE event_id = ? AND week = ?", (event_id, week)).fetchone()
    return dict(row) if row else None


def last_remark(conn, event_id: int, before: str | None = None) -> dict | None:
    row = conn.execute("SELECT * FROM coach_remarks WHERE event_id = ? AND week < ? ORDER BY week DESC LIMIT 1",
                       (event_id, before or "9999")).fetchone()
    return dict(row) if row else None


def put_remark(conn, event_id: int, week: str, status: str, adherence, text: str, notify: bool) -> None:
    """The week's remark: created, or updated in place (one per race and week)."""
    cur = remark_of_week(conn, event_id, week)
    now = datetime.now().isoformat(timespec="seconds")
    if not cur:
        conn.execute("INSERT INTO coach_remarks (event_id, week, created_at, status, adherence, text, notify) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", (event_id, week, now, status, adherence, text, int(notify)))
    elif (cur["status"], cur["text"]) != (status, text):
        seen = cur["seen_at"] if cur["status"] == status else None  # a new status is flagged again
        conn.execute("UPDATE coach_remarks SET status = ?, adherence = ?, text = ?, notify = ?, seen_at = ? WHERE id = ?",
                     (status, adherence, text, int(notify), seen, cur["id"]))


def unseen(conn, user_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM coach_remarks r JOIN coach_events e ON e.id = r.event_id "
                        "WHERE e.user_id = ? AND r.notify = 1 AND r.seen_at IS NULL", (user_id,)).fetchone()[0]


def mark_seen(conn, user_id: int) -> None:
    conn.execute("UPDATE coach_remarks SET seen_at = ? WHERE seen_at IS NULL AND event_id IN "
                 "(SELECT id FROM coach_events WHERE user_id = ?)", (datetime.now().isoformat(timespec="seconds"), user_id))
