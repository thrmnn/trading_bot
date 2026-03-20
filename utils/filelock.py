"""Atomic JSON file I/O with file locking.

Prevents data corruption from concurrent cron jobs (scanner at :00, monitor at :30)
by using fcntl.flock() for locking and os.replace() for atomic writes.
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
from typing import Any, Callable

from bot.log import get_logger

logger = get_logger(__name__)


def _lock_path(path: str) -> str:
    """Return the lock file path for a given data file."""
    return path + ".lock"


def atomic_json_read(path: str, default: Any = None) -> Any:
    """Read JSON from file with shared lock.

    Args:
        path: Path to the JSON file.
        default: Value to return if file is missing or corrupt. Defaults to [].

    Returns:
        Parsed JSON data, or default on missing/corrupt file.
    """
    if default is None:
        default = []

    lock_file = _lock_path(path)

    if not os.path.exists(path):
        return default

    try:
        with open(lock_file, "a+") as lf:
            fcntl.flock(lf, fcntl.LOCK_SH)
            try:
                with open(path, "r") as f:
                    return json.load(f)
            except (json.JSONDecodeError, ValueError) as e:
                logger.warning("Corrupt JSON in %s: %s — returning default", path, e)
                return default
            except FileNotFoundError:
                return default
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)
    except OSError as e:
        logger.warning("Could not acquire lock on %s: %s — returning default", lock_file, e)
        return default


def atomic_json_write(path: str, data: Any) -> None:
    """Write JSON to file atomically with exclusive lock.

    Writes to a .tmp file first, then uses os.replace() for atomic rename.
    Before overwriting, copies existing file to .bak (single backup rotation).

    Args:
        path: Path to the JSON file.
        data: Data to serialize as JSON.
    """
    lock_file = _lock_path(path)
    tmp_path = path + ".tmp"

    # Ensure parent directory exists
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    with open(lock_file, "a+") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            # Write to temp file first
            with open(tmp_path, "w") as f:
                json.dump(data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())

            # Backup existing file before overwriting
            if os.path.exists(path):
                shutil.copy2(path, path + ".bak")

            # Atomic replace
            os.replace(tmp_path, path)
        except Exception:
            # Clean up temp file on failure
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def locked_json_update(path: str, fn: Callable[[Any], Any]) -> Any:
    """Read-modify-write JSON file under exclusive lock.

    Acquires exclusive lock, reads current data (default []),
    applies fn(data) which returns the new data, writes atomically.

    Args:
        path: Path to the JSON file.
        fn: Function that takes current data and returns updated data.

    Returns:
        The updated data returned by fn.
    """
    lock_file = _lock_path(path)
    tmp_path = path + ".tmp"

    # Ensure parent directory exists
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    with open(lock_file, "a+") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            # Read current data
            if os.path.exists(path):
                try:
                    with open(path, "r") as f:
                        current = json.load(f)
                except (json.JSONDecodeError, ValueError) as e:
                    logger.warning("Corrupt JSON in %s: %s — using default", path, e)
                    current = []
            else:
                current = []

            # Apply update function
            updated = fn(current)

            # Write to temp file
            with open(tmp_path, "w") as f:
                json.dump(updated, f, indent=2)
                f.flush()
                os.fsync(f.fileno())

            # Backup existing file before overwriting
            if os.path.exists(path):
                shutil.copy2(path, path + ".bak")

            # Atomic replace
            os.replace(tmp_path, path)

            return updated
        except Exception:
            # Clean up temp file on failure
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)
