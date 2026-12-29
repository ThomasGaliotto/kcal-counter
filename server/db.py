"""SQLite connection and schema (with lightweight migrations of existing databases)."""

import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """Load ROOT/.env (KEY=VALUE) without overriding variables that are already set."""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_dotenv()
DB_PATH = Path(os.environ.get("KCAL_DB", ROOT / "data" / "kcal.db"))
GARMIN_DIR = DB_PATH.parent / "garmin"

# Columns added to users later on: name -> SQL definition
USER_COLUMNS = {
    "energy_source": "TEXT NOT NULL DEFAULT 'none'",  # none | strava | garmin
    "balance_goal": "INTEGER NOT NULL DEFAULT -500",   # target balance (eaten - burned)
    "sex": "TEXT",                                     # m | f, for the basal metabolic rate
    "birth_year": "INTEGER",
    "height_cm": "REAL",
    "weight_kg": "REAL",
    "life_factor": "REAL NOT NULL DEFAULT 1.2",        # daily activity excluding sport
    "protein_goal": "INTEGER",                         # effective g/day (computed by goals.apply_plan)
    "protein_mode": "TEXT NOT NULL DEFAULT 'auto'",    # auto | grams | per_kg
    "protein_value": "REAL",                           # g/day (grams) or g/kg (per_kg)
    "goal_type": "TEXT",                               # lose | maintain | gain (empty = no goal)
    "goal_weight": "REAL",                             # target weight (kg)
    "goal_date": "TEXT",                               # deadline (YYYY-MM-DD)
    "goal_start_weight": "REAL",
    "goal_start_date": "TEXT",
    "morphology": "INTEGER",                           # silhouette 1 (very lean) … 5 (heavy)
    "body_fat_pct": "REAL",                            # measured body fat %, preferred over the silhouette
    "calibrate": "INTEGER NOT NULL DEFAULT 1",         # personal correction from weigh-ins
    "onboarded": "INTEGER NOT NULL DEFAULT 0",         # first-run setup done (or skipped)
    "show_protein": "INTEGER NOT NULL DEFAULT 1",      # features shown (set per account)
    "show_weight": "INTEGER NOT NULL DEFAULT 1",       # weight goal, weigh-ins, chart
    "show_macros": "INTEGER NOT NULL DEFAULT 0",       # carbs and fat cards
    "show_water": "INTEGER NOT NULL DEFAULT 1",        # water card and water in meals
    "show_coach": "INTEGER NOT NULL DEFAULT 0",        # training coach tab (docs/coach)
    "carbs_goal": "INTEGER",                           # g/day set by hand (empty = auto, from the kcal goal)
    "fat_goal": "INTEGER",                             # g/day set by hand (empty = auto, 30 % of the kcal goal)
    "strava_athlete": "TEXT",
    "strava_access": "TEXT",
    "strava_refresh": "TEXT",
    "strava_expires": "INTEGER",
}


def garmin_token_dir(user_id: int) -> Path:
    return GARMIN_DIR / f"user_{int(user_id)}"


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            pw_hash TEXT NOT NULL,
            kcal_goal INTEGER NOT NULL DEFAULT 2000,
            water_goal INTEGER NOT NULL DEFAULT 2000,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS meals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            eaten_at TEXT NOT NULL,
            day TEXT NOT NULL,
            title TEXT NOT NULL,
            items TEXT NOT NULL,
            kcal REAL NOT NULL
        );
        """
    )
    cols = _columns(conn, "meals")
    if "water_ml" not in cols:
        conn.execute("ALTER TABLE meals ADD COLUMN water_ml REAL NOT NULL DEFAULT 0")
    if "user_id" not in cols:
        # meals from before accounts stay ownerless until the first account is created
        conn.execute("ALTER TABLE meals ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE")
    conn.execute("CREATE INDEX IF NOT EXISTS meals_user_day ON meals(user_id, day)")
    user_cols = _columns(conn, "users")
    for name, definition in USER_COLUMNS.items():
        if name not in user_cols:
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")
            if name == "onboarded":  # accounts that existed before the setup screens skip it
                conn.execute("UPDATE users SET onboarded = 1")
    had_portions = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'portion_log'").fetchone()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS energy_cache (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            day TEXT NOT NULL,
            source TEXT NOT NULL,
            data TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            PRIMARY KEY (user_id, day, source)
        );
        CREATE TABLE IF NOT EXISTS weights (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            day TEXT NOT NULL,
            kg REAL NOT NULL,
            PRIMARY KEY (user_id, day)
        );
        CREATE TABLE IF NOT EXISTS invites (
            code TEXT PRIMARY KEY,
            note TEXT NOT NULL,                -- pour qui (prénom)
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            used_at TEXT
        );
        CREATE TABLE IF NOT EXISTS barcode_cache (
            code TEXT PRIMARY KEY,             -- EAN/UPC
            data TEXT NOT NULL,                -- product as an item (JSON), from Open Food Facts
            fetched_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS portion_log (    -- grams actually saved per food, to learn usual portions
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            meal_id INTEGER NOT NULL REFERENCES meals(id) ON DELETE CASCADE,
            food TEXT NOT NULL,                -- normalized food name
            grams REAL NOT NULL,
            at TEXT NOT NULL,
            PRIMARY KEY (meal_id, food)
        );
        CREATE INDEX IF NOT EXISTS portion_log_food ON portion_log(user_id, food, at);
        CREATE TABLE IF NOT EXISTS skipped_meals (  -- usual meals the user said they skipped (not a gap)
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            day TEXT NOT NULL,
            slot TEXT NOT NULL,                -- breakfast | lunch | snack | dinner
            PRIMARY KEY (user_id, day, slot)
        );
        CREATE TABLE IF NOT EXISTS strava_activity_kcal (
            activity_id INTEGER PRIMARY KEY,
            kcal REAL NOT NULL
        );
        -- Coach: training history, one row per activity and source (docs/coach/SPEC-coach-brique-1.md, "Activite")
        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            source TEXT NOT NULL,              -- strava | garmin
            source_id TEXT NOT NULL,           -- the activity's id at the source
            name TEXT NOT NULL,
            sport_type TEXT NOT NULL,          -- as the source names it (Run, MountainBikeRide…)
            sport TEXT NOT NULL,               -- family: trail | mtb | autre
            start TEXT NOT NULL,               -- local time, ISO
            duration_s INTEGER NOT NULL,       -- moving time
            distance_m REAL NOT NULL DEFAULT 0,
            elevation_m REAL NOT NULL DEFAULT 0,
            hr_avg REAL,                       -- average heart rate, when recorded
            power_avg REAL,                    -- average power, only when measured by a power meter
            rpe INTEGER,                       -- perceived effort 1-10, entered by the user (kept on re-import)
            indoor INTEGER NOT NULL DEFAULT 0, -- home trainer, treadmill, virtual
            duplicate_of INTEGER REFERENCES activities(id) ON DELETE SET NULL,  -- same session from another source
            imported_at TEXT NOT NULL,
            UNIQUE (user_id, source, source_id)
        );
        CREATE INDEX IF NOT EXISTS activities_user_start ON activities(user_id, start);
        CREATE TABLE IF NOT EXISTS coach_sync (     -- last import per source: the coach concludes nothing on stale data
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            source TEXT NOT NULL,
            last_try TEXT NOT NULL,
            last_ok TEXT,
            last_error TEXT,
            result TEXT,                       -- JSON: imported, updated, duplicates, errors
            PRIMARY KEY (user_id, source)
        );
        CREATE TABLE IF NOT EXISTS coach_events (   -- dated race goals ("goal" already means the weight goal)
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            sport TEXT NOT NULL,               -- trail | mtb
            day TEXT NOT NULL,                 -- race day, YYYY-MM-DD
            distance_m REAL NOT NULL,
            elevation_m REAL NOT NULL DEFAULT 0,
            target_time_s INTEGER,
            priority TEXT NOT NULL DEFAULT 'A', -- A | B | C
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS coach_availability (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            sport TEXT NOT NULL,
            max_hours_week REAL NOT NULL,
            PRIMARY KEY (user_id, sport)
        );
        CREATE TABLE IF NOT EXISTS coach_bilans (   -- level per sport, kept as history (never overwritten)
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            sport TEXT NOT NULL,
            computed_at TEXT NOT NULL,
            data TEXT NOT NULL,                -- JSON: weekly volume, long outing, active weeks, trend, confidence
            rules_version TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS coach_trajectories (  -- expected weekly volume, kept until the race is changed
            event_id INTEGER NOT NULL REFERENCES coach_events(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            week TEXT NOT NULL,                -- Monday, YYYY-MM-DD
            expected REAL NOT NULL,            -- in the sport's unit
            created_at TEXT NOT NULL,
            start_level TEXT NOT NULL,         -- verdict level when it was set (to see it worsen)
            basis TEXT,                        -- how that verdict was computed: NULL from today, 'plan' from the plan
            PRIMARY KEY (event_id, version, week)
        );
        CREATE TABLE IF NOT EXISTS coach_remarks (  -- at most one per race and week
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL REFERENCES coach_events(id) ON DELETE CASCADE,
            week TEXT NOT NULL,                -- Monday of the week it belongs to
            created_at TEXT NOT NULL,
            status TEXT NOT NULL,              -- dans_les_temps | a_surveiller | a_risque | compromis
            adherence REAL,
            text TEXT NOT NULL,
            notify INTEGER NOT NULL DEFAULT 0, -- the status changed: flagged on the Coach tab until seen
            seen_at TEXT,
            action TEXT,                       -- action chosen by the user
            UNIQUE (event_id, week)
        );
        CREATE TABLE IF NOT EXISTS coach_pauses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            reason TEXT NOT NULL,              -- maladie | blessure | autre
            start TEXT NOT NULL,
            end TEXT
        );
        CREATE TABLE IF NOT EXISTS coach_days (    -- available time per weekday (0 = Monday), all sports
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            weekday INTEGER NOT NULL,
            max_min INTEGER NOT NULL,
            PRIMARY KEY (user_id, weekday)
        );
        CREATE TABLE IF NOT EXISTS coach_plans (   -- versions of the plan; a new version never changes past weeks
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            reason TEXT NOT NULL,
            kind TEXT NOT NULL,                -- creation | monday | event | move | undo | ...
            status TEXT NOT NULL,              -- active | proposed | superseded | rejected
            week TEXT NOT NULL,                -- Monday it was computed for
            data TEXT NOT NULL,                -- JSON: origin, overrides, conflicts, warnings
            rules_version TEXT NOT NULL,
            UNIQUE (user_id, version)
        );
        CREATE TABLE IF NOT EXISTS coach_phases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL REFERENCES coach_plans(id) ON DELETE CASCADE,
            event_id INTEGER REFERENCES coach_events(id) ON DELETE SET NULL,
            type TEXT NOT NULL,                -- transition | base | specifique | affutage | recuperation | entretien
            start TEXT NOT NULL,
            end TEXT NOT NULL,
            sport TEXT NOT NULL                -- dominant sport
        );
        CREATE TABLE IF NOT EXISTS coach_planned (  -- planned sessions of a plan version
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL REFERENCES coach_plans(id) ON DELETE CASCADE,
            day TEXT NOT NULL,
            session_type TEXT NOT NULL,        -- id in server/coach/library.py
            sport TEXT NOT NULL,
            duration_s INTEGER NOT NULL,
            elevation_m REAL,
            role TEXT NOT NULL,                -- cle | soutien | entretien
            status TEXT NOT NULL DEFAULT 'prevue',  -- prevue | faite | adaptee | manquee
            activity_id INTEGER REFERENCES activities(id) ON DELETE SET NULL,
            event_id INTEGER REFERENCES coach_events(id) ON DELETE SET NULL,
            note TEXT
        );
        CREATE INDEX IF NOT EXISTS coach_planned_plan ON coach_planned (plan_id, day);
        CREATE TABLE IF NOT EXISTS coach_profile (  -- equipment and approximate position (0.1°) for the weather
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            home_trainer INTEGER NOT NULL DEFAULT 0,
            treadmill INTEGER NOT NULL DEFAULT 0,
            light INTEGER NOT NULL DEFAULT 0,
            lat REAL,
            lon REAL
        );
        CREATE TABLE IF NOT EXISTS coach_recos (   -- sessions of the day: the log used to calibrate the rules
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            day TEXT NOT NULL,
            created_at TEXT NOT NULL,
            inputs TEXT NOT NULL,              -- JSON, never the position
            level TEXT NOT NULL,
            main TEXT,                         -- JSON
            alternative TEXT,                  -- JSON
            reasons TEXT NOT NULL,             -- JSON
            choice TEXT,                       -- main | alternative | repos
            activity_id INTEGER REFERENCES activities(id) ON DELETE SET NULL,
            rpe INTEGER,
            pain TEXT,
            rules_version TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS coach_verdicts ( -- kept as history (never overwritten)
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL REFERENCES coach_events(id) ON DELETE CASCADE,
            bilan_id INTEGER REFERENCES coach_bilans(id) ON DELETE SET NULL,
            computed_at TEXT NOT NULL,
            level TEXT NOT NULL,               -- realiste | risque | deconseille
            ratio REAL NOT NULL,
            data TEXT NOT NULL,                -- JSON: reasons, limiting factor, projection, alternative
            rules_version TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS coach_nutrition (  -- targets of each day with the coach on, kept for the past days
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            day TEXT NOT NULL,
            kcal_base REAL,                    -- expenditure used (projected, then measured)
            kcal_session REAL NOT NULL,        -- planned session not done yet
            kcal_total REAL,
            balance REAL NOT NULL,             -- balance used after the safeguards
            carbs_g INTEGER,
            protein_g INTEGER,
            state TEXT NOT NULL,               -- prevu | reel
            reasons TEXT NOT NULL,             -- JSON
            rules_version TEXT NOT NULL,
            PRIMARY KEY (user_id, day)
        );
        CREATE TABLE IF NOT EXISTS coach_nutrition_profile (  -- health data: only with explicit consent
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            consent_at TEXT,
            pregnant INTEGER NOT NULL DEFAULT 0,
            eating_disorder INTEGER NOT NULL DEFAULT 0,
            diabetes INTEGER NOT NULL DEFAULT 0,     -- or a treatment acting on blood sugar
            fixed_excludes_sport INTEGER NOT NULL DEFAULT 0  -- fixed goal (no expenditure source) without sport
        );
        CREATE TABLE IF NOT EXISTS coach_fuel (     -- race fuelling plan
            event_id INTEGER PRIMARY KEY REFERENCES coach_events(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            duration_s INTEGER,                -- None: estimated from the level
            water_ml_h INTEGER NOT NULL DEFAULT 500,
            aid TEXT NOT NULL DEFAULT '[]',    -- JSON: minutes of the known aid stations
            tests TEXT NOT NULL DEFAULT '[]',  -- JSON: activity ids of the long outings it was tested on
            updated_at TEXT NOT NULL
        );
        """
    )
    if "remarks_enabled" not in _columns(conn, "coach_events"):
        conn.execute("ALTER TABLE coach_events ADD COLUMN remarks_enabled INTEGER NOT NULL DEFAULT 1")
    if "basis" not in _columns(conn, "coach_trajectories"):
        conn.execute("ALTER TABLE coach_trajectories ADD COLUMN basis TEXT")
    if not had_portions:
        from .portions import backfill  # late import: portions uses db()
        backfill(conn)
        conn.commit()
    return conn
