"""The coach's part of a day's targets, read from the database (docs/coach/SPEC-coach-brique-4.md).

Only used with the coach on (users.show_coach). It never writes kcal_goal, balance_goal nor meals: server/targets.py
applies what it returns. Planned session: today only, as long as no activity of its sport was imported that day
(Strava or Garmin, or the coach's import), so a session is counted once.
"""

import json
from datetime import date, datetime, timedelta

from . import engine, importer, library, nutrition as nu, plan, rules, store

SPORTS = ("trail", "mtb")


# ---------- profile (health data: explicit consent) ----------
HEALTH = ("pregnant", "eating_disorder", "diabetes")


def profile(conn, user_id: int) -> dict:
    r = conn.execute("SELECT * FROM coach_nutrition_profile WHERE user_id = ?", (user_id,)).fetchone()
    p = dict(r) if r else {"consent_at": None, "pregnant": 0, "eating_disorder": 0, "diabetes": 0,
                           "fixed_excludes_sport": 0}
    return {"consent_at": p["consent_at"], **{k: bool(p[k]) for k in (*HEALTH, "fixed_excludes_sport")}}


def set_profile(conn, user_id: int, p: dict) -> dict:
    """Health flags are kept only with consent; withdrawing it erases them."""
    consent = bool(p.get("consent"))
    old = profile(conn, user_id)
    consent_at = (old["consent_at"] or datetime.now().isoformat(timespec="seconds")) if consent else None
    health = {k: int(bool(p.get(k))) if consent else 0 for k in HEALTH}
    conn.execute("INSERT INTO coach_nutrition_profile (user_id, consent_at, pregnant, eating_disorder, diabetes, "
                 "fixed_excludes_sport) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET "
                 "consent_at = excluded.consent_at, pregnant = excluded.pregnant, eating_disorder = excluded.eating_disorder, "
                 "diabetes = excluded.diabetes, fixed_excludes_sport = excluded.fixed_excludes_sport",
                 (user_id, consent_at, health["pregnant"], health["eating_disorder"], health["diabetes"],
                  int(bool(p.get("fixed_excludes_sport")))))
    return profile(conn, user_id)


def delete_data(conn, user_id: int) -> None:
    """Erases the nutrition profile and the kept daily targets."""
    conn.execute("DELETE FROM coach_nutrition_profile WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM coach_nutrition WHERE user_id = ?", (user_id,))


def export(conn, user_id: int) -> dict:
    rows = [dict(r) for r in conn.execute("SELECT * FROM coach_nutrition WHERE user_id = ? ORDER BY day", (user_id,))]
    for r in rows:
        r["reasons"] = json.loads(r["reasons"])
    return {"profile": profile(conn, user_id), "days": rows}


# ---------- sessions ----------
def _describe(s: dict) -> dict:
    t = library.get(s["session_type"]) if s.get("session_type") in library.BY_ID else None
    return {"sport": s["sport"], "minutes": s["minutes"], "intensity": t["intensite"] if t else "modere",
            "categorie": t["categorie"] if t else None, "role": s.get("role"), "elevation_m": s.get("elevation_m"),
            "type": s.get("session_type")}


def _plan_sessions(conn, user_id: int, day: date) -> tuple[list[dict], list[dict], str | None]:
    """Planned sessions of the day and of the next day, and the phase."""
    cur = store.plan_version(conn, user_id)
    if not cur:
        return [], [], None
    ss = store.planned(conn, cur["id"])
    ph = plan.phase_of(store.phases_of(conn, cur["id"]), engine.this_monday(day))
    return ([s for s in ss if s["day"] == day], [s for s in ss if s["day"] == day + timedelta(days=1)],
            ph["type"] if ph else None)


def _family(sport: str | None) -> str:
    return sport if sport in SPORTS else "autre"


def _done_families(conn, user, day: date) -> set[str]:
    """Sports with an activity that day: the coach's import and the expenditure source (whichever came first)."""
    fams = {r[0] for r in conn.execute("SELECT sport FROM activities WHERE user_id = ? AND substr(start, 1, 10) = ? "
                                       "AND duplicate_of IS NULL", (user["id"], day.isoformat()))}
    from ..energy import _cached  # late import: energy imports the app's helpers
    for src in ("strava", "garmin"):
        data, _ = _cached(user["id"], day, src)
        for a in (data or {}).get("activities", []):
            fams.add(importer.family(a.get("type") or ""))
    return fams


def _intended(conn, user, day: date, today_plan: list[dict]) -> list[dict]:
    """The day's sessions as meant: the one chosen on the Séance du jour card, else the plan's."""
    from . import daily
    reco = daily.latest(conn, user["id"], day)
    if reco and reco["choice"] == "repos":
        return []
    if reco and reco["choice"] in ("main", "alternative"):
        s = reco["main"] if reco["choice"] == "main" else reco["alternative"]
        return [] if not s or s["type"] == "repos" else [
            {"sport": s["sport"], "minutes": s["minutes"], "session_type": s["type"], "elevation_m": s.get("elevation_m"),
             "role": next((p["role"] for p in today_plan if p["id"] == s.get("planned_id")), None),
             "status": "prevue", "activity_id": None}]
    return today_plan


def _todo(conn, user, day: date, intended: list[dict]) -> list[dict]:
    """Sessions still to do: the intended ones minus the sports already done that day."""
    sessions = [s for s in intended if s["status"] == "prevue" and not s["activity_id"]]
    done = _done_families(conn, user, day)
    return [_describe(s) for s in sessions if _family(s["sport"]) not in done]


def _eph(conn, user_id: int, day: date) -> float:
    acts = store.all_activities(conn, user_id, importer.window_start(day).isoformat())
    return engine.bilan(acts, "trail", day)["effort_per_hour"] or rules.SPORTS["trail"]["effort_per_hour"]


def session_kcal(s: dict, weight: float, eph: float) -> float:
    km = s["minutes"] / 60 * eph if s["sport"] == "trail" else None
    return nu.gross_kcal(s["sport"], s["minutes"], weight, s["intensity"], km_effort=km)


# ---------- intake history ----------
def _history(conn, user, today: date) -> list[dict]:
    """The 7 days before today: eaten, burned (cache only), complete log or not."""
    from .. import gaps, stats
    start = today - timedelta(days=7)
    end = today - timedelta(days=1)
    eaten = {r[0]: r[1] for r in conn.execute("SELECT day, SUM(kcal) FROM meals WHERE user_id = ? AND day BETWEEN ? AND ? "
                                              "GROUP BY day", (user["id"], start.isoformat(), end.isoformat()))}
    status = gaps.day_status(user["id"], start, end)
    out = []
    for k in range(7):
        d = start + timedelta(days=k)
        iso = d.isoformat()
        burned = stats._cached_burned(user, d) if user["energy_source"] != "none" else None
        out.append({"day": d, "eaten": eaten.get(iso, 0), "burned": burned,
                    "complete": bool(status.get(iso, {}).get("complete"))})
    return out


def _weights(conn, user_id: int, today: date) -> list[tuple[date, float]]:
    return [(date.fromisoformat(r[0]), r[1]) for r in conn.execute(
        "SELECT day, kg FROM weights WHERE user_id = ? AND day >= ?", (user_id, (today - timedelta(days=28)).isoformat()))]


# ---------- the day ----------
def day(conn, user, d: date, today: date | None = None) -> dict:
    """The coach's inputs to the day's targets: planned_kcal, the deficit rule, the carbs, messages."""
    from .. import goals, metabolism
    today = today or date.today()
    uid = user["id"]
    kept = conn.execute("SELECT * FROM coach_nutrition WHERE user_id = ? AND day = ?", (uid, d.isoformat())).fetchone()
    weight = goals.current_weight(uid, user["weight_kg"]) or 70
    prof = profile(conn, uid)
    today_plan, tomorrow_plan, phase = _plan_sessions(conn, uid, d)
    if d == today:
        today_plan = _intended(conn, user, d, today_plan)
    today_s = [_describe(s) for s in today_plan]
    tomorrow_s = [_describe(s) for s in tomorrow_plan]
    reasons = []

    planned, todo = 0.0, []
    if d == today:
        todo = _todo(conn, user, d, today_plan)
        if todo:
            eph = _eph(conn, uid, d) if any(s["sport"] == "trail" for s in todo) else 0
            planned = sum(nu.planned_add(user["energy_source"], session_kcal(s, weight, eph), weight, s["minutes"],
                                         prof["fixed_excludes_sport"]) for s in todo)

    minor = bool(user["birth_year"]) and d.year - user["birth_year"] < 18
    health_stop = minor or prof["pregnant"] or prof["eating_disorder"]
    hist = _history(conn, user, today) if d == today else []
    bmr = metabolism.bmr({**dict(user), "weight_kg": weight})
    too_low = d == today and (nu.very_low(hist, bmr, today) or nu.rapid_loss(_weights(conn, uid, today), today))
    numbers = not (health_stop or too_low)
    race_soon = any(0 <= (date.fromisoformat(e["day"]) - d).days <= 6 for e in store.events(conn, uid)
                    if e["status"] == "active")
    no_deficit = nu.protected(today_s, tomorrow_s, phase, race_soon)
    if health_stop:
        no_deficit = "Pas de déficit ni d'objectif calorique: " + (
            "moins de 18 ans." if minor else "grossesse." if prof["pregnant"] else "trouble alimentaire signalé.")
    elif too_low:
        no_deficit = "Pas de déficit."
        reasons.append("Tes apports sont très bas depuis plusieurs jours, ou ton poids baisse vite: je retire les "
                       "cibles chiffrées. Parles-en à un professionnel de santé (médecin, diététicien).")

    kind = nu.day_kind([s for s in today_s])
    if any(s.get("role") == "cle" or s.get("categorie") in ("longue", "terrain") for s in tomorrow_s):
        kind = nu.harder(kind, nu.day_kind(tomorrow_s))  # the day before: aim at the next day's range
    carbs_ok = not prof["diabetes"]
    carbs = nu.carbs(kind, weight) if carbs_ok and numbers else None
    if prof["diabetes"]:
        reasons.append("Diabète ou traitement de la glycémie: pas de consigne de glucides, vois avec ton médecin.")

    out = {"coach": True, "planned_kcal": round(planned), "todo": todo, "no_deficit": no_deficit,
           "numbers": numbers, "carbs": carbs, "bmr": bmr, "weight": weight, "reasons": reasons,
           "messages": nu.messages(today_s, tomorrow_s, weight, numbers, carbs_ok),
           "low_energy": d == today and nu.low_energy(hist, today), "kept": dict(kept) if kept else None}
    if out["low_energy"] and numbers:
        out["messages"].append("Tu manges nettement moins que ta dépense depuis 3 jours: la séance du jour sera "
                               "allégée.")
    return out


def keep(conn, user_id: int, d: date, t: dict, today: date) -> None:
    """Keeps the day's targets, so a later change of settings doesn't rewrite how past days are judged."""
    conn.execute("INSERT INTO coach_nutrition (user_id, day, kcal_base, kcal_session, kcal_total, balance, carbs_g, "
                 "protein_g, state, reasons, rules_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                 "ON CONFLICT (user_id, day) DO UPDATE SET kcal_base = excluded.kcal_base, "
                 "kcal_session = excluded.kcal_session, kcal_total = excluded.kcal_total, balance = excluded.balance, "
                 "carbs_g = excluded.carbs_g, protein_g = excluded.protein_g, state = excluded.state, "
                 "reasons = excluded.reasons, rules_version = excluded.rules_version",
                 (user_id, d.isoformat(), t.get("expenditure"), t["planned_kcal"], t.get("kcal_goal"), t["balance"],
                  t.get("carbs_g"), t.get("protein_g"), "prevu" if d >= today else "reel", json.dumps(t["reasons"]),
                  nu.VERSION))


# ---------- fuelling ----------
def fuel(conn, user, event_id: int) -> dict:
    ev = next((e for e in store.events(conn, user["id"]) if e["id"] == event_id), None)
    if not ev:
        raise LookupError("Épreuve introuvable")
    r = conn.execute("SELECT * FROM coach_fuel WHERE event_id = ?", (event_id,)).fetchone()
    saved = dict(r) if r else {"duration_s": None, "water_ml_h": nu.WATER_H, "aid": "[]", "tests": "[]"}
    estimated = ev["target_time_s"] or plan.race_minutes(ev, _eph(conn, user["id"], date.today())) * 60
    duration = saved["duration_s"] or estimated
    aid = json.loads(saved["aid"])
    tests = json.loads(saved["tests"])
    carbs_ok = not profile(conn, user["id"])["diabetes"]
    p = nu.fuel_plan(duration, saved["water_ml_h"], aid, carbs_ok)
    longs = [dict(a) for a in conn.execute(
        "SELECT id, name, start, duration_s FROM activities WHERE user_id = ? AND sport = ? AND duration_s >= 5400 "
        "AND duplicate_of IS NULL ORDER BY start DESC LIMIT 5", (user["id"], ev["sport"]))]
    return {**p, "event_id": event_id, "name": ev["name"], "estimated_s": estimated, "duration_set": bool(saved["duration_s"]),
            "aid_min": aid, "tests": tests, "tests_needed": nu.FUEL_TESTS, "carbs_ok": carbs_ok, "long_outings": longs}


def set_fuel(conn, user, event_id: int, duration_s: int | None, water_ml_h: int, aid: list[int]) -> dict:
    fuel(conn, user, event_id)  # checks the race is the user's
    conn.execute("INSERT INTO coach_fuel (event_id, user_id, duration_s, water_ml_h, aid, updated_at) "
                 "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (event_id) DO UPDATE SET duration_s = excluded.duration_s, "
                 "water_ml_h = excluded.water_ml_h, aid = excluded.aid, updated_at = excluded.updated_at",
                 (event_id, user["id"], duration_s, water_ml_h, json.dumps(sorted(set(aid))),
                  datetime.now().isoformat(timespec="seconds")))
    return fuel(conn, user, event_id)


def add_test(conn, user, event_id: int, activity_id: int) -> dict:
    f = fuel(conn, user, event_id)
    if not any(a["id"] == activity_id for a in f["long_outings"]):
        raise LookupError("Sortie longue introuvable")
    tests = sorted(set(f["tests"]) | {activity_id})
    conn.execute("INSERT INTO coach_fuel (event_id, user_id, water_ml_h, tests, updated_at) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT (event_id) DO UPDATE SET tests = excluded.tests, updated_at = excluded.updated_at",
                 (event_id, user["id"], f["water_ml_h"], json.dumps(tests), datetime.now().isoformat(timespec="seconds")))
    return fuel(conn, user, event_id)
