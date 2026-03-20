"""Centralized logging configuration for the trading bot.

Provides:
- RotatingFileHandler (5MB, 5 backups) writing to logs/
- Colored TTY output when attached to a terminal
- get_logger(name) convenience function
"""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
LOG_FILE = os.path.join(LOG_DIR, "trading_bot.log")
MAX_BYTES = 5 * 1024 * 1024  # 5 MB
BACKUP_COUNT = 5

_initialized = False


class _ColorFormatter(logging.Formatter):
    """ANSI-colored formatter for TTY output."""

    COLORS = {
        logging.DEBUG: "\033[2m",       # dim
        logging.INFO: "\033[32m",       # green
        logging.WARNING: "\033[33m",    # yellow
        logging.ERROR: "\033[31m",      # red
        logging.CRITICAL: "\033[1;31m", # bold red
    }
    RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelno, "")
        msg = super().format(record)
        return f"{color}{msg}{self.RESET}" if color else msg


def setup_logging(level: int = logging.INFO) -> None:
    """Initialize the root logger with file + TTY handlers. Idempotent."""
    global _initialized
    if _initialized:
        return
    _initialized = True

    os.makedirs(LOG_DIR, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(level)

    fmt = "%(asctime)s [%(levelname)-7s] %(name)-20s %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"

    # File handler — always plain text
    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT,
    )
    file_handler.setFormatter(logging.Formatter(fmt, datefmt=datefmt))
    root.addHandler(file_handler)

    # TTY handler — colored if terminal
    stream_handler = logging.StreamHandler(sys.stderr)
    if sys.stderr.isatty():
        stream_handler.setFormatter(_ColorFormatter(fmt, datefmt=datefmt))
    else:
        stream_handler.setFormatter(logging.Formatter(fmt, datefmt=datefmt))
    root.addHandler(stream_handler)


def get_logger(name: str) -> logging.Logger:
    """Return a named logger, initializing the logging system if needed."""
    setup_logging()
    return logging.getLogger(name)
