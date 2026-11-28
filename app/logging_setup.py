"""Centralized logging configuration for the application.

Calling :func:`setup_logging` early (before any provider client is created)
ensures all log output goes to both the console and ``logs/app.log``. The
file is rotated daily to avoid unbounded growth.
"""

import logging
import logging.handlers
import os
import sys
from pathlib import Path

LOG_FORMAT = (
    "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
)
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_root_configured = False


def _log_dir() -> Path:
    path = Path(os.getenv("LOG_DIR", "logs"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _configure_root() -> None:
    global _root_configured
    if _root_configured:
        return
    _root_configured = True

    root = logging.getLogger()
    root.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(formatter)
    root.addHandler(console)

    file_handler = logging.handlers.TimedRotatingFileHandler(
        _log_dir() / "app.log",
        when="midnight",
        backupCount=7,
        encoding="utf-8",
        utc=False,
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # Third-party libraries are noisy at DEBUG; keep them at WARNING unless
    # explicitly overridden by the environment.
    for noisy in ("httpx", "httpcore", "uvicorn", "aiogram", "langchain", "tenacity"):
        logging.getLogger(noisy).setLevel(
            os.getenv(f"LOG_{noisy.upper()}", "WARNING").upper()
        )


def setup_logging() -> None:
    """Configure the root logger once. Safe to call multiple times."""
    _configure_root()


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger; calls ``setup_logging`` lazily."""
    setup_logging()
    return logging.getLogger(name)
