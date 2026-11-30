"""Small JSON-backed store for Telegram state.

The bot runs as a single long-polling process, so a tiny atomic JSON file is
enough. Only two things survive a restart: the MPG per chat and the global
pricing rules. Pending screenshots and the current location never touch disk.
"""

import json
import logging
import os
import threading
from pathlib import Path

from app.config import get_settings

logger = logging.getLogger(__name__)

_lock = threading.Lock()

PriceMultipliers = tuple[float, float, float]


def _path() -> Path:
    return Path(get_settings().state_path)


def _read() -> dict:
    path = _path()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("state: ignoring unreadable %s (%s)", path, exc)
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _chat_entry(data: dict, chat_id: int) -> dict:
    chats = data.get("chats")
    if not isinstance(chats, dict):
        chats = {}
        data["chats"] = chats
    entry = chats.get(str(chat_id))
    if not isinstance(entry, dict):
        entry = {}
        chats[str(chat_id)] = entry
    return entry


def get_chat_mpg(chat_id: int) -> float | None:
    with _lock:
        data = _read()
    chats = data.get("chats")
    entry = chats.get(str(chat_id)) if isinstance(chats, dict) else None
    if not isinstance(entry, dict):
        return None
    value = entry.get("mpg")
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    return None


def set_chat_mpg(chat_id: int, mpg: float | None) -> None:
    with _lock:
        data = _read()
        entry = _chat_entry(data, chat_id)
        if mpg is None:
            entry.pop("mpg", None)
        else:
            entry["mpg"] = float(mpg)
        _write(data)


def clear_chat(chat_id: int) -> None:
    with _lock:
        data = _read()
        chats = data.get("chats")
        if isinstance(chats, dict):
            chats.pop(str(chat_id), None)
            _write(data)


def get_price_multipliers() -> PriceMultipliers | None:
    with _lock:
        data = _read()
    values = data.get("price_multipliers")
    if (
        isinstance(values, list)
        and len(values) == 3
        and all(isinstance(value, (int, float)) and value > 0 for value in values)
    ):
        return (float(values[0]), float(values[1]), float(values[2]))
    return None


def set_price_multipliers(values: PriceMultipliers | None) -> None:
    with _lock:
        data = _read()
        if values is None:
            data.pop("price_multipliers", None)
        else:
            data["price_multipliers"] = [float(value) for value in values]
        _write(data)


def get_fixed_cost_per_mile() -> float | None:
    with _lock:
        data = _read()
    value = data.get("fixed_cost_per_mile")
    if isinstance(value, (int, float)) and value >= 0:
        return float(value)
    return None


def set_fixed_cost_per_mile(value: float | None) -> None:
    with _lock:
        data = _read()
        if value is None:
            data.pop("fixed_cost_per_mile", None)
        else:
            data["fixed_cost_per_mile"] = float(value)
        _write(data)
