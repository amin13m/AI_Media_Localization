"""Central logging setup for the engine."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
ENGINE_LOGGER_NAME = "amle"

_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


def resolve_log_level(level: str | int) -> int:
    if isinstance(level, int):
        return level
    return _LEVELS.get(str(level).upper(), logging.INFO)


def setup_logging(
    logs_dir: Path,
    *,
    level: str | int = "INFO",
    console: bool = True,
) -> logging.Logger:
    """Configure the ``amle`` logger tree (file + optional console).

    Handlers are attached to the ``amle`` logger (not the root logger) so that
    third-party projects which clear the root logger (the OCR project does)
    cannot silently remove engine logging.  Idempotent: previous handlers on
    the ``amle`` logger are closed and replaced.
    """
    logs_dir = Path(logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(ENGINE_LOGGER_NAME)
    logger.setLevel(resolve_log_level(level))
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # pragma: no cover - defensive
            pass

    formatter = logging.Formatter(LOG_FORMAT)

    file_handler = logging.FileHandler(logs_dir / "engine.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.DEBUG)
    logger.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler(stream=sys.stdout)
        console_handler.setFormatter(formatter)
        console_handler.setLevel(resolve_log_level(level))
        logger.addHandler(console_handler)

    return logger


def get_logger(name: str | None = None) -> logging.Logger:
    """Return a logger under the ``amle`` namespace."""
    if not name:
        return logging.getLogger(ENGINE_LOGGER_NAME)
    if name == ENGINE_LOGGER_NAME or name.startswith(ENGINE_LOGGER_NAME + "."):
        return logging.getLogger(name)
    return logging.getLogger(f"{ENGINE_LOGGER_NAME}.{name}")


class JobLogHandler:
    """Context manager attaching a per-job file handler to the engine logger."""

    def __init__(self, logs_dir: Path, job_id: str, level: str | int = "DEBUG") -> None:
        self.path = Path(logs_dir) / f"job_{job_id}.log"
        self._handler: logging.FileHandler | None = None
        self._logger = logging.getLogger(ENGINE_LOGGER_NAME)
        self._level = resolve_log_level(level)

    def __enter__(self) -> "JobLogHandler":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(self.path, encoding="utf-8")
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        handler.setLevel(self._level)
        self._logger.addHandler(handler)
        self._handler = handler
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._handler is not None:
            try:
                self._handler.flush()
            finally:
                self._logger.removeHandler(self._handler)
                self._handler.close()
                self._handler = None
