"""SQLite persistence for TravelBrain trips, conversation messages, and plans."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from src.config.settings import SQLITE_DB_PATH

_DB_LOCK = threading.Lock()


def _connect() -> sqlite3.Connection:
    Path(SQLITE_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(SQLITE_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    with _DB_LOCK:
        conn = _connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS trips (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    destination TEXT DEFAULT '',
                    origin TEXT DEFAULT '',
                    duration_days INTEGER DEFAULT 0,
                    budget_tier TEXT DEFAULT '',
                    travelers INTEGER DEFAULT 1,
                    provider_label TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    latest_plan_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trip_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_trip_id ON messages(trip_id);
                CREATE INDEX IF NOT EXISTS idx_trips_updated_at ON trips(updated_at DESC);
                """
            )
            conn.commit()
        finally:
            conn.close()


init_db()


def create_trip_id() -> str:
    return f"trip_{uuid.uuid4().hex[:12]}"


def save_trip_result(
    trip_id: str,
    user_query: str,
    plan_payload: dict[str, Any],
    is_followup: bool = False,
) -> dict[str, Any]:
    now = time.time()
    brief = plan_payload.get("trip_brief") or {}
    destination = brief.get("destination") or "Custom Trip"
    origin = brief.get("origin") or ""
    duration_days = int(brief.get("duration_days") or 0)
    budget_tier = brief.get("budget_tier") or ""
    travelers = int(brief.get("travelers") or 1)
    provider_label = plan_payload.get("provider_label") or ""

    default_title = (
        f"{duration_days}-Day {destination}" if duration_days else destination
    )
    if brief.get("travel_dates"):
        title = f"{default_title} ({brief['travel_dates']})"
    else:
        title = default_title

    with _DB_LOCK:
        conn = _connect()
        try:
            existing = conn.execute(
                "SELECT id, title FROM trips WHERE id = ?", (trip_id,)
            ).fetchone()

            if existing:
                conn.execute(
                    """
                    UPDATE trips
                    SET destination = ?, origin = ?, duration_days = ?, budget_tier = ?,
                        travelers = ?, provider_label = ?, updated_at = ?, latest_plan_json = ?
                    WHERE id = ?
                    """,
                    (
                        destination,
                        origin,
                        duration_days,
                        budget_tier,
                        travelers,
                        provider_label,
                        now,
                        json.dumps(plan_payload),
                        trip_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO trips (
                        id, title, destination, origin, duration_days, budget_tier,
                        travelers, provider_label, created_at, updated_at, latest_plan_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        trip_id,
                        title[:120],
                        destination,
                        origin,
                        duration_days,
                        budget_tier,
                        travelers,
                        provider_label,
                        now,
                        now,
                        json.dumps(plan_payload),
                    ),
                )

            conn.execute(
                "INSERT INTO messages (trip_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (trip_id, "user", user_query, now),
            )
            assistant_summary = plan_payload.get("answer", "")
            conn.execute(
                "INSERT INTO messages (trip_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (trip_id, "assistant", assistant_summary, now + 0.001),
            )
            conn.commit()
        finally:
            conn.close()

    return {"id": trip_id, "title": title, "is_followup": is_followup}


def list_trips(limit: int = 50, search: str = "") -> list[dict[str, Any]]:
    with _DB_LOCK:
        conn = _connect()
        try:
            if search.strip():
                like = f"%{search.strip()}%"
                rows = conn.execute(
                    """
                    SELECT id, title, destination, origin, duration_days, budget_tier,
                           travelers, provider_label, created_at, updated_at
                    FROM trips
                    WHERE title LIKE ? OR destination LIKE ? OR origin LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, title, destination, origin, duration_days, budget_tier,
                           travelers, provider_label, created_at, updated_at
                    FROM trips
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_trip(trip_id: str) -> dict[str, Any] | None:
    with _DB_LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
            if not row:
                return None
            msgs = conn.execute(
                "SELECT role, content, created_at FROM messages WHERE trip_id = ? ORDER BY id ASC",
                (trip_id,),
            ).fetchall()
            data = dict(row)
            try:
                data["plan"] = json.loads(data.pop("latest_plan_json", "{}") or "{}")
            except json.JSONDecodeError:
                data["plan"] = {}
            data["messages"] = [dict(m) for m in msgs]
            return data
        finally:
            conn.close()


def delete_trip(trip_id: str) -> bool:
    with _DB_LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM trips WHERE id = ?", (trip_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def db_stats() -> dict[str, Any]:
    with _DB_LOCK:
        conn = _connect()
        try:
            count = conn.execute("SELECT COUNT(*) FROM trips").fetchone()[0]
            return {"backend": "sqlite", "trips": count}
        finally:
            conn.close()
