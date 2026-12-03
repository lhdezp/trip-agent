"""Small JSON-backed store for Telegram state.

The bot runs as a single long-polling process, so a tiny atomic JSON file is
enough. Only two things survive a restart: the global pricing rates and the
fixed operating cost. Pending screenshots and the current location never touch
disk.
"""

import json
import logging
import os
import threading
from pathlib import Path

from app.config import get_settings

logger = logging.getLogger(__name__)

_lock = threading.Lock()

PriceRates = tuple[float, float, float]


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


def get_price_rates() -> PriceRates | None:
    with _lock:
        data = _read()
    values = data.get("price_rates")
    if (
        isinstance(values, list)
        and len(values) == 3
        and all(isinstance(value, (int, float)) and value > 0 for value in values)
    ):
        return (float(values[0]), float(values[1]), float(values[2]))
    return None


def set_price_rates(values: PriceRates | None) -> None:
    with _lock:
        data = _read()
        data.pop("price_multipliers", None)
        if values is None:
            data.pop("price_rates", None)
        else:
            data["price_rates"] = [float(value) for value in values]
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
