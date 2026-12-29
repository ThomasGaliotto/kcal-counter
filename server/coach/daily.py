"""Session of the day in the database: inputs gathered from the plan, the activities, Garmin sleep and the weather;
the log of recommendations, the choice and the feedback after the session (docs/coach/SPEC-coach-brique-3.md)."""

import json
import time
from datetime import date, datetime, timedelta

from . import engine, library, load, plan, planner, store, today as td, weather

SPORTS = ("trail", "mtb")
FEEDBACK_DAYS = 2  # feedback asked for the sessions of today and yesterday


# ---------- profile ----------
def profile(conn, user_id: int) -> dict:
    r = conn.execute("SELECT * FROM coach_profile WHERE user_id = ?", (user_id,)).fetchone()
    p = dict(r) if r else {"home_trainer": 0, "treadmill": 0, "light": 0, "lat": None, "lon": None}
    return {"home_trainer": bool(p["home_trainer"]), "treadmill": bool(p["treadmill"]), "light": bool(p["light"]),
            "lat": p["lat"], "lon": p["lon"]}


def set_profile(conn, user_id: int, p: dict) -> dict:
    lat, lon = (weather.approx(p["lat"], p["lon"]) if p.get("lat") is not None and p.get("lon") is not None
                else (None, None))
    conn.execute("INSERT INTO coach_profile (user_id, home_trainer, treadmill, light, lat, lon) VALUES (?, ?, ?, ?, ?, ?) "
                 "ON CONFLICT (user_id) DO UPDATE SET home_trainer = excluded.home_trainer, treadmill = excluded.treadmill, "
                 "light = excluded.light, lat = excluded.lat, lon = excluded.lon",
                 (user_id, int(bool(p.get("home_trainer"))), int(bool(p.get("treadmill"))), int(bool(p.get("light"))),
                  lat, lon))
    return profile(conn, user_id)


# ---------- sleep (Garmin, never required) ----------
_sleep: dict[tuple, tuple[float, float | None]] = {}


def sleep_hours(user_id: int, day: date) -> float | None:
    key = (user_id, day)
    hit = _sleep.get(key)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    hours = None
    try:
        from ..energy import _garmin_client  # late import: heavy, and only when Garmin is connected
        client, _ = _garmin_client(user_id)
        data = client.get_sleep_data(day.isoformat()) or {}
        secs = (data.get("dailySleepDTO") or {}).get("sleepTimeSeconds")
        hours = round(secs / 3600, 1) if secs else None
    except Exception:  # not connected, unreachable, no sleep recorded: the field stays empty
        hours = None
    _sleep[key] = (time.time(), hours)
    return hours


# ---------- context ----------
def _act_day(a: dict) -> date:
    return datetime.fromisoformat(a["start"]).date()


def context(conn, user, now: datetime, prof: dict) -> dict:
    today = now.date()
    cur = planner.ensure(conn, user, today)
    pctx = planner.context(conn, user, today)
    acts = [a for a in pctx["acts"] if not a.get("duplicate_of")]
    sessions = store.planned(conn, cur["id"]) if cur else []
    planned_type = {s["activity_id"]: s["session_type"] for s in sessions if s["activity_id"]}
    monday = engine.this_monday(today)
    plan_ctx, long_cap = None, None
    if cur:
        ph = plan.phase_of(store.phases_of(conn, cur["id"]), monday)
        week = [s for s in sessions if monday <= s["day"] <= monday + timedelta(days=6)]
        longs = [s["minutes"] for s in week if library.get(s["session_type"])["categorie"] in ("longue", "terrain")]
        long_cap = max(longs) if longs else None
        plan_ctx = {"phase": ph["type"] if ph else None, "sport": ph["sport"] if ph else None,
                    "today": [s for s in week if s["day"] == today], "week": week}
    lv = pctx["level"]
    main_sport = (plan_ctx or {}).get("sport") or max(SPORTS, key=lambda s: lv[s]["weekly_volume"])
    if long_cap is None:  # no long outing planned: the longest recent one + 10 %
        long_cap = round(planner._minutes(pctx, main_sport, lv[main_sport]["long_outing"]) * 1.1) or None

    def hard(a):
        pt = planned_type.get(a["id"])
        if pt and library.get(pt)["legs_hard"]:
            return True
        rpe, _ = load.rpe_of(a, pctx["hrmax"], pt)
        return a["sport"] in SPORTS and (rpe >= 7 or a["duration_s"] >= 90 * 60)
    recent = [a for a in acts if today - timedelta(days=7) < _act_day(a) <= today]
    legs = max((_act_day(a) for a in recent if hard(a)), default=None)
    week_acts = [a for a in acts if monday <= _act_day(a) <= today]
    renfo = any(s["status"] == "faite" and s["sport"] == "renfo" for s in sessions if monday <= s["day"] <= today) \
        or any(a.get("sport_type") in load.STRENGTH_TYPES for a in week_acts)
    w = weather.current(prof["lat"], prof["lon"]) if prof["lat"] is not None else None
    return {"today": today, "hour": now.hour, "plan": plan_ctx, "main_sport": main_sport, "last_legs_hard": legs,
            "load_ratio": load.summary(acts, today, pctx["hrmax"], planned_type)["global"]["ratio"],
            "sleep_h": sleep_hours(user["id"], today), "weather": w, "week_done": {"renfo": int(renfo)},
            "hard_7d": any(hard(a) for a in recent), "long_cap": long_cap, "_days": pctx["days"],
            "_has_position": prof["lat"] is not None, "low_energy": _low_energy(conn, user, today)}


def _low_energy(conn, user, today: date) -> bool:
    """Nutrition -> session (brique 4): eating far under the expenditure for 3 days lightens the session."""
    if user["energy_source"] == "none":
        return False
    from . import nutriday, nutrition
    return nutrition.low_energy(nutriday._history(conn, user, today), today)


def defaults(conn, user, today: date) -> dict:
    """The form before any input: the day's available time, form 3, a pain reported in the last two days."""
    days = store.days(conn, user["id"])
    from . import rules
    minutes = (days.get(today.weekday()) if days else rules.DAY_DEFAULT[today.weekday()]) or 30
    last = conn.execute("SELECT pain FROM coach_recos WHERE user_id = ? AND pain IS NOT NULL AND day >= ? "
                        "ORDER BY id DESC LIMIT 1", (user["id"], (today - timedelta(days=FEEDBACK_DAYS)).isoformat())).fetchone()
    return {"minutes": minutes, "form": 3, "pain_zone": last[0] if last and last[0] != "aucune" else None}


# ---------- recommendations ----------
def _row(r) -> dict | None:
    if not r:
        return None
    d = dict(r)
    for k in ("inputs", "main", "alternative", "reasons"):
        d[k] = json.loads(d[k]) if d[k] else None
    return d


def latest(conn, user_id: int, day: date) -> dict | None:
    return _row(conn.execute("SELECT * FROM coach_recos WHERE user_id = ? AND day = ? ORDER BY id DESC LIMIT 1",
                             (user_id, day.isoformat())).fetchone())


def recommend(conn, user, inp: dict, now: datetime) -> dict:
    prof = profile(conn, user["id"])
    equipment = {k: inp[k] if inp.get(k) is not None else prof[k] for k in ("home_trainer", "treadmill", "light")}
    pain = {"zone": inp["pain_zone"], "strong": bool(inp.get("pain_strong"))} if inp.get("pain_zone") else None
    decision_in = {"minutes": inp["minutes"], "form": inp.get("form") or 3, "sick": bool(inp.get("sick")),
                   "alarm": bool(inp.get("alarm")), "pain": pain, "equipment": equipment,
                   "exclude": inp.get("exclude") or []}
    ctx = context(conn, user, now, prof)
    r = td.decide(decision_in, ctx)
    if not ctx["_has_position"]:
        r["weather"] = ["Météo non prise en compte: ajoute ta position approximative dans « Plus »."
                        if n.startswith("Météo indisponible") else n for n in r["weather"]]
    w = ctx["weather"]
    logged = {**decision_in, "sleep_h": ctx["sleep_h"], "load_ratio": ctx["load_ratio"],
              "last_legs_hard": str(ctx["last_legs_hard"]) if ctx["last_legs_hard"] else None,
              "phase": (ctx["plan"] or {}).get("phase"), "low_energy": ctx["low_energy"],
              "weather": {k: w[k] for k in ("text", "temp_c", "feels_c", "rain_mmh", "gust_kmh", "thunder", "ice", "night")} if w else None}
    today = now.date()
    cur = latest(conn, user["id"], today)
    values = (json.dumps(logged), r["level"], json.dumps(r["main"]) if r["main"] else None,
              json.dumps(r["alternative"]) if r["alternative"] else None,
              json.dumps({"reasons": r["reasons"], "weather": r["weather"], "advice": r["advice"],
                          "indoor_version": r["indoor_version"]}), td.VERSION)
    if cur and not cur["choice"]:  # the day's proposal, replaced until one is chosen
        conn.execute("UPDATE coach_recos SET inputs = ?, level = ?, main = ?, alternative = ?, reasons = ?, "
                     "rules_version = ?, created_at = ? WHERE id = ?",
                     (*values, now.isoformat(timespec="seconds"), cur["id"]))
        rid = cur["id"]
    else:
        rid = conn.execute("INSERT INTO coach_recos (user_id, day, created_at, inputs, level, main, alternative, "
                           "reasons, rules_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (user["id"], today.isoformat(), now.isoformat(timespec="seconds"), *values)).lastrowid
    return view(conn, rid, w)


def view(conn, rid: int, w: dict | None = None) -> dict:
    r = _row(conn.execute("SELECT * FROM coach_recos WHERE id = ?", (rid,)).fetchone())
    extra = r.pop("reasons")
    out = {**r, "reasons": extra["reasons"], "weather": extra["weather"], "advice": extra["advice"],
           "indoor_version": extra["indoor_version"]}
    if w is None and r["inputs"].get("weather"):
        w = r["inputs"]["weather"]
    out["conditions"] = w and {k: w.get(k) for k in ("text", "temp_c", "feels_c", "rain_mmh", "gust_kmh")}
    out["text"] = td.text({**out, "main": r["main"], "alternative": r["alternative"]})
    return out


def choose(conn, user, rid: int, choice: str, now: datetime) -> dict:
    r = _row(conn.execute("SELECT * FROM coach_recos WHERE id = ? AND user_id = ?", (rid, user["id"])).fetchone())
    if not r:
        raise LookupError("Proposition introuvable")
    if choice == "autre":  # something else: the same inputs, without the categories already proposed
        inp = dict(r["inputs"])
        cats = [x["categorie"] for x in (r["main"], r["alternative"]) if x and x["categorie"] != "repos"]
        inp["exclude"] = sorted(set(inp.get("exclude") or []) | set(cats))
        eq = inp.pop("equipment")
        pain = inp.pop("pain")
        conn.execute("UPDATE coach_recos SET choice = 'autre' WHERE id = ?", (rid,))
        return recommend(conn, user, {**inp, **eq, "pain_zone": pain and pain["zone"],
                                      "pain_strong": pain and pain["strong"]}, now)
    conn.execute("UPDATE coach_recos SET choice = ? WHERE id = ?", (choice, rid))
    return view(conn, rid)


def _family(s: dict | None) -> str | None:
    if not s or not s.get("sport"):
        return None
    return s["sport"] if s["sport"] in SPORTS else "autre"


def feedback_due(conn, user, today: date) -> dict | None:
    """A chosen session of today or yesterday with its activity imported and no feedback yet."""
    rows = [_row(r) for r in conn.execute(
        "SELECT * FROM coach_recos WHERE user_id = ? AND day >= ? AND choice IN ('main', 'alternative') AND rpe IS NULL "
        "ORDER BY id DESC", (user["id"], (today - timedelta(days=FEEDBACK_DAYS - 1)).isoformat()))]
    for r in rows:
        s = r["main"] if r["choice"] == "main" else r["alternative"]
        fam = _family(s)
        act = conn.execute("SELECT id, name, sport, duration_s, rpe FROM activities WHERE user_id = ? AND sport = ? "
                           "AND substr(start, 1, 10) = ? AND duplicate_of IS NULL ORDER BY start DESC LIMIT 1",
                           (user["id"], fam, r["day"])).fetchone() if fam else None
        if act:
            if r["activity_id"] != act["id"]:
                conn.execute("UPDATE coach_recos SET activity_id = ? WHERE id = ?", (act["id"], r["id"]))
            return {"id": r["id"], "day": r["day"], "session": s, "activity": dict(act)}
    return None


def feedback(conn, user, rid: int, rpe: int, pain: str | None) -> None:
    """RPE and pain after the session; the RPE goes on the activity, where the plan's adaptation reads it."""
    r = _row(conn.execute("SELECT * FROM coach_recos WHERE id = ? AND user_id = ?", (rid, user["id"])).fetchone())
    if not r:
        raise LookupError("Proposition introuvable")
    conn.execute("UPDATE coach_recos SET rpe = ?, pain = ? WHERE id = ?", (rpe, pain or "aucune", rid))
    if r["activity_id"]:
        store.set_rpe(conn, user["id"], r["activity_id"], rpe)
        planner.ensure(conn, user, date.today())


def journal(conn, user_id: int) -> dict:
    """Calibration figures: share of sessions followed, planned against felt RPE."""
    rows = [_row(r) for r in conn.execute("SELECT * FROM coach_recos WHERE user_id = ? AND choice IS NOT NULL",
                                          (user_id,))]
    followed = [r for r in rows if r["choice"] in ("main", "alternative")]
    gaps = []
    for r in followed:
        s = r["main"] if r["choice"] == "main" else r["alternative"]
        if r["rpe"] and s and s.get("type") in library.BY_ID:
            gaps.append(r["rpe"] - library.get(s["type"])["rpe"])
    return {"proposed": len(rows), "followed": len(followed), "main": sum(r["choice"] == "main" for r in rows),
            "rpe_gap": round(sum(gaps) / len(gaps), 1) if gaps else None}


# ---------- free text (local Ollama) ----------
PARSE_SCHEMA = {
    "type": "object",
    "properties": {
        "minutes": {"type": ["integer", "null"]},
        "form": {"type": ["integer", "null"]},
        "sick": {"type": "boolean"},
        "alarm": {"type": "boolean"},
        "pain_zone": {"type": ["string", "null"], "enum": [*td.PAIN_ZONES, None]},
        "pain_strong": {"type": "boolean"},
        "legs_heavy": {"type": "boolean"},
        "home_trainer": {"type": ["boolean", "null"]},
    },
    "required": ["minutes", "form", "sick", "alarm", "pain_zone", "pain_strong", "legs_heavy", "home_trainer"],
}

PARSE_PROMPT = """Tu extrais des informations d'une phrase d'un sportif qui demande quelle séance faire aujourd'hui.
Réponds uniquement selon le schéma JSON. Ne devine pas: null ou false quand la phrase ne le dit pas.
- minutes: temps disponible pour la séance, en minutes ("1 h" = 60, "une heure et demie" = 90).
- form: forme de 1 (épuisé) à 5 (en pleine forme). "Jambes lourdes", "fatigué" = 2; "ça va" = 3; "en forme" = 4.
- sick: fièvre, grippe, rhume fort, malade.
- alarm: douleur dans la poitrine, malaise, essoufflement anormal.
- pain_zone: genou, cheville, pied, mollet, cuisse, hanche, dos, epaule, bras ou autre, si une douleur est citée.
- pain_strong: douleur forte ou qui dure depuis plusieurs jours.
- legs_heavy: jambes lourdes ou courbatures.
- home_trainer: true si la personne dit avoir accès à un home trainer aujourd'hui, false si elle dit ne pas en avoir.
Phrase: """


def clean_parsed(p: dict) -> dict:
    """Keep the model's answer within the form's values (the fields are shown and can be changed)."""
    minutes = p.get("minutes")
    form = p.get("form")
    if p.get("legs_heavy") and not form:
        form = 2
    return {"minutes": max(5, min(600, int(minutes))) if minutes else None,
            "form": max(1, min(5, int(form))) if form else None,
            "sick": bool(p.get("sick")), "alarm": bool(p.get("alarm")),
            "pain_zone": p.get("pain_zone") if p.get("pain_zone") in td.PAIN_ZONES else None,
            "pain_strong": bool(p.get("pain_strong")), "home_trainer": p.get("home_trainer")}

