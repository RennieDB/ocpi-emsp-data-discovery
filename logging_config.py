"""Logging configuration extracted (Phase 3)."""
from __future__ import annotations
import logging
import sys
from pathlib import Path
import datetime as dt

RUN_TS = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
LOG_DIR = Path(__file__).resolve().parent / "logs"

def setup_logging(verbosity: int) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"run_{RUN_TS}.log"
    level = logging.WARNING
    if verbosity == 1:
        level = logging.INFO
    elif verbosity >= 2:
        level = logging.DEBUG
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_path, encoding="utf-8")
        ],
    )
    print(f"=== OCPI Pipeline Run Started: {RUN_TS} ===")
    print(f"Log file: {log_path}")
    return log_path
