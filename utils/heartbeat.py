"""Heartbeat tracking — record and check last-successful-run timestamps.

Used by scanner/monitor cron jobs to detect if a process has stopped running.
Heartbeat files live in logs/{name}.heartbeat.
"""
import os
import time

HEARTBEAT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")


def record_heartbeat(name: str) -> None:
    """Write current timestamp to logs/{name}.heartbeat."""
    os.makedirs(HEARTBEAT_DIR, exist_ok=True)
    path = os.path.join(HEARTBEAT_DIR, f"{name}.heartbeat")
    with open(path, "w") as f:
        f.write(str(time.time()))


def check_heartbeat(name: str, max_age_seconds: int = 21600) -> tuple[bool, float]:
    """Check if heartbeat is fresh enough.

    Returns (ok, age_seconds). ok is True if age < max_age_seconds.
    Returns (False, 0) if no heartbeat file exists.
    """
    path = os.path.join(HEARTBEAT_DIR, f"{name}.heartbeat")
    if not os.path.exists(path):
        return False, 0.0
    try:
        with open(path) as f:
            ts = float(f.read().strip())
        age = time.time() - ts
        return age < max_age_seconds, age
    except (ValueError, IOError):
        return False, 0.0
