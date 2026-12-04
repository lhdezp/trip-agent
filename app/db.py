"""SQLite persistence for finished analyses.

Each analysis is stored as a single JSON document plus a few indexed columns
for listing. Persistence is optional infrastructure: a write failure must never
break the analysis response, so the caller catches and degrades.
"""

import asyncio
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.models import AnalysisResponse

logger = logging.getLogger("trip_agent.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    interface TEXT NOT NULL,
    location TEXT,
    model TEXT,
    posted_rate REAL,
    recommended_ask REAL,
    total_miles REAL,
    offered_price REAL,
    response_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analyses_created_at ON analyses (created_at DESC);
"""


def _connect() -> sqlite3.Connection:
    path = Path(get_settings().database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.executescript(_SCHEMA)
    # Additive migration for databases created before offered_price existed.
    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(analyses)")
    }
    if "offered_price" not in columns:
        connection.execute("ALTER TABLE analyses ADD COLUMN offered_price REAL")
        connection.commit()
    return connection


def _save_sync(
    analysis_id: str,
    created_at: str,
    interface: str,
    location: str,
    model: str,
    posted_rate: float | None,
    recommended_ask: float | None,
    total_miles: float | None,
    offered_price: float | None,
    response_json: str,
) -> None:
    connection = _connect()
    try:
        with connection:
            connection.execute(
                "INSERT INTO analyses (id, created_at, interface, location, model, "
                "posted_rate, recommended_ask, total_miles, offered_price, response_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    analysis_id,
                    created_at,
                    interface,
                    location,
                    model,
                    posted_rate,
                    recommended_ask,
                    total_miles,
                    offered_price,
                    response_json,
                ),
            )
    finally:
        connection.close()


def _list_sync(limit: int) -> list[dict]:
    connection = _connect()
    try:
        rows = connection.execute(
            "SELECT id, created_at, interface, location, model, posted_rate, "
            "recommended_ask, total_miles, offered_price FROM analyses "
            "ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    finally:
        connection.close()

    items = [dict(row) for row in rows]
    for item in items:
        raw = item.get("location")
        if not raw:
            continue
        try:
            item["location"] = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            pass
    return items


def _get_sync(analysis_id: str) -> dict | None:
    connection = _connect()
    try:
        row = connection.execute(
            "SELECT response_json FROM analyses WHERE id = ?", (analysis_id,)
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    return json.loads(row["response_json"])


async def save_analysis(
    analysis_id: str,
    *,
    interface: str,
    location: str,
    model: str,
    response: AnalysisResponse,
) -> None:
    calculations = response.calculations
    await asyncio.to_thread(
        _save_sync,
        analysis_id,
        datetime.now(timezone.utc).isoformat(),
        interface,
        location,
        model,
        calculations.posted_rate,
        response.negotiation.recommended_ask,
        calculations.total_miles,
        response.offered_price,
        response.model_dump_json(),
    )


async def list_analyses(limit: int = 20) -> list[dict]:
    return await asyncio.to_thread(_list_sync, limit)


async def get_analysis(analysis_id: str) -> dict | None:
    return await asyncio.to_thread(_get_sync, analysis_id)
