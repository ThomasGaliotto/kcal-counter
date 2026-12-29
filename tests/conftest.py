"""Each test gets an empty database and one signed-in user; Strava and Garmin are never called
(their answers are put in energy_cache, as if already fetched)."""

import json
import os
import tempfile
from datetime import date, datetime, timedelta

os.environ.setdefault("KCAL_DB", os.path.join(tempfile.mkdtemp(), "kcal.db"))  # before importing the app

import pytest
from fastapi.testclient import TestClient

from server import db as dbmod
from server.app import app
from server.auth import current_user


@pytest.fixture
def conn_user(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", tmp_path / "kcal.db")
    with dbmod.db() as conn:
        conn.execute("INSERT INTO users (email, name, pw_hash, created_at) VALUES ('t@t.fr', 'Test', 'x', ?)",
                     (datetime.now().isoformat(),))

    def user():
        with dbmod.db() as conn:
            return conn.execute("SELECT * FROM users WHERE id = 1").fetchone()

    def set_user(**values):
        with dbmod.db() as conn:
            for k, v in values.items():
                conn.execute(f"UPDATE users SET {k} = ? WHERE id = 1", (v,))

    app.dependency_overrides[current_user] = user
    yield user, set_user
    app.dependency_overrides.clear()


@pytest.fixture
def client(conn_user):
    return TestClient(app)


def cache_energy(day: date, source: str, data: dict) -> None:
    """A day's Strava/Garmin answer, fetched after the day ended (so it's final and never refetched)."""
    with dbmod.db() as conn:
        conn.execute("INSERT OR REPLACE INTO energy_cache (user_id, day, source, data, fetched_at) VALUES (1, ?, ?, ?, ?)",
                     (day.isoformat(), source, json.dumps(data), (datetime.combine(day, datetime.min.time())
                                                                   + timedelta(days=1, hours=1)).isoformat()))


def add_meal(day: date, kcal: float) -> None:
    with dbmod.db() as conn:
        conn.execute("INSERT INTO meals (user_id, eaten_at, day, title, items, kcal) VALUES (1, ?, ?, 'Repas', ?, ?)",
                     (f"{day.isoformat()}T12:30:00", day.isoformat(),
                      json.dumps([{"name": "Plat", "grams": 100, "kcal_100g": kcal}]), kcal))
