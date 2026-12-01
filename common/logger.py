"""Application logging: a daily log file under ./logs, or stdout where files can't be written."""
import logging
import os
import sys
from datetime import datetime

LOGS_DIR = "logs"
LOG_FORMAT = "%(asctime)s - %(levelname)s - %(message)s"


def _build_handler() -> logging.Handler:
    """A file handler locally; stdout on serverless hosts (Vercel) with a read-only disk."""
    if not os.getenv("VERCEL"):
        try:
            os.makedirs(LOGS_DIR, exist_ok=True)
            return logging.FileHandler(os.path.join(LOGS_DIR, f"log_{datetime.now():%Y-%m-%d}.log"), encoding="utf-8")
        except OSError:
            pass
    return logging.StreamHandler(sys.stdout)


_handler = _build_handler()
_handler.setFormatter(logging.Formatter(LOG_FORMAT))
logging.basicConfig(level=logging.INFO, handlers=[_handler], force=True)


def get_logger(name: str) -> logging.Logger:
    """Return a logger that writes to the configured handler."""
    return logging.getLogger(name)
