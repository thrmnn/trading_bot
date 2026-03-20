"""Health check — standalone script for cron or manual verification.

Checks: exchange connectivity, disk space, .env completeness, cron entries,
log directory size. Sends alert on failure.
"""

from __future__ import annotations

import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.log import get_logger, setup_logging

logger = get_logger(__name__)

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(PROJECT_DIR, "logs")


def check_exchange_connectivity() -> tuple[str, str, str]:
    """Test authenticated exchange API access."""
    try:
        from config import LIVE_EXECUTION_ENABLED
        if not LIVE_EXECUTION_ENABLED:
            return "Exchange API", "ℹ️", "execution disabled — skipping auth check"
        from bot.executor import ExchangeExecutor
        executor = ExchangeExecutor()
        balance = executor.exchange.fetch_balance()
        total = balance.get("total", {}).get("USDT", 0)
        return "Exchange API", "✅", f"connected (USDT balance: {total})"
    except Exception as e:
        return "Exchange API", "❌", str(e)[:60]


def check_exchange_public() -> tuple[str, str, str]:
    """Test public exchange data access."""
    import time
    try:
        from data.fetcher import fetch_ohlcv
        t0 = time.time()
        df = fetch_ohlcv("binance", "BTC/USDT", "1h", limit=1)
        latency = int((time.time() - t0) * 1000)
        return "Binance (public)", "✅", f"{latency}ms"
    except Exception as e:
        return "Binance (public)", "❌", str(e)[:60]


def check_disk_space() -> tuple[str, str, str]:
    """Check disk space on the project partition."""
    usage = shutil.disk_usage(PROJECT_DIR)
    free_gb = usage.free / (1024 ** 3)
    pct_used = usage.used / usage.total * 100
    status = "✅" if free_gb > 1.0 else ("⚠️" if free_gb > 0.5 else "❌")
    return "Disk space", status, f"{free_gb:.1f} GB free ({pct_used:.0f}% used)"


def check_env_completeness() -> tuple[str, str, str]:
    """Check that all expected .env variables are set."""
    required = ["OBSIDIAN_JOURNAL_PATH"]
    optional_but_recommended = ["BINANCE_API_KEY", "EXCHANGE_API_KEY"]

    env_file = os.path.join(PROJECT_DIR, ".env")
    if not os.path.exists(env_file):
        return ".env file", "⚠️", "missing"

    missing = [v for v in required if not os.getenv(v)]
    if missing:
        return ".env", "❌", f"missing required: {', '.join(missing)}"

    unset = [v for v in optional_but_recommended if not os.getenv(v)]
    if unset:
        return ".env", "⚠️", f"optional unset: {', '.join(unset)}"

    return ".env", "✅", "all keys present"


def check_log_dir() -> tuple[str, str, str]:
    """Check log directory size."""
    if not os.path.exists(LOG_DIR):
        return "Log dir", "ℹ️", "not yet created"

    total_size = 0
    file_count = 0
    for f in os.listdir(LOG_DIR):
        fp = os.path.join(LOG_DIR, f)
        if os.path.isfile(fp):
            total_size += os.path.getsize(fp)
            file_count += 1

    size_mb = total_size / (1024 * 1024)
    status = "✅" if size_mb < 50 else ("⚠️" if size_mb < 100 else "❌")
    return "Log dir", status, f"{file_count} files, {size_mb:.1f} MB"


def check_cron_entries() -> tuple[str, str, str]:
    """Verify trading-bot cron entries exist."""
    import subprocess
    try:
        result = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            return "Cron", "⚠️", "no crontab installed"
        content = result.stdout
        has_scanner = "run_scanner.sh" in content
        has_monitor = "run_monitor.sh" in content
        if has_scanner and has_monitor:
            return "Cron", "✅", "scanner + monitor scheduled"
        missing = []
        if not has_scanner:
            missing.append("scanner")
        if not has_monitor:
            missing.append("monitor")
        return "Cron", "⚠️", f"missing: {', '.join(missing)}"
    except Exception as e:
        return "Cron", "⚠️", str(e)[:40]


def check_config_validation() -> tuple[str, str, str]:
    """Run config validator."""
    try:
        from config_validator import validate_config
        errors = validate_config()
        if errors:
            return "Config", "❌", f"{len(errors)} error(s): {errors[0][:40]}"
        return "Config", "✅", "valid"
    except Exception as e:
        return "Config", "❌", str(e)[:40]


def check_last_scan() -> tuple[str, str, str]:
    """Check if the last scan completed recently (within 6 hours)."""
    from utils.heartbeat import check_heartbeat
    ok, age = check_heartbeat("scanner", max_age_seconds=6 * 3600)
    if ok:
        hours = age / 3600
        return "Last scan", "✅", f"{hours:.1f}h ago"
    elif age > 0:
        hours = age / 3600
        return "Last scan", "❌", f"stale — {hours:.1f}h ago (>6h limit)"
    else:
        return "Last scan", "⚠️", "no heartbeat recorded yet"


def check_last_monitor() -> tuple[str, str, str]:
    """Check if the last monitor run completed recently (within 6 hours)."""
    from utils.heartbeat import check_heartbeat
    ok, age = check_heartbeat("monitor", max_age_seconds=6 * 3600)
    if ok:
        hours = age / 3600
        return "Last monitor", "✅", f"{hours:.1f}h ago"
    elif age > 0:
        hours = age / 3600
        return "Last monitor", "❌", f"stale — {hours:.1f}h ago (>6h limit)"
    else:
        return "Last monitor", "⚠️", "no heartbeat recorded yet"


def run_healthcheck() -> list[tuple[str, str, str]]:
    """Run all health checks. Returns list of (name, icon, detail)."""
    checks = [
        check_config_validation(),
        check_exchange_public(),
        check_exchange_connectivity(),
        check_disk_space(),
        check_env_completeness(),
        check_log_dir(),
        check_cron_entries(),
        check_last_scan(),
        check_last_monitor(),
    ]
    return checks


def main() -> None:
    """Run healthcheck and print results. Alert on failures."""
    setup_logging()

    print("=" * 60)
    print("  SYSTEM HEALTH CHECK")
    print("=" * 60)

    checks = run_healthcheck()
    failures = []

    for name, icon, detail in checks:
        print(f"  {icon}  {name:<20} {detail}")
        if icon == "❌":
            failures.append(f"{name}: {detail}")

    print("=" * 60)

    if failures:
        logger.warning("Health check failures: %s", "; ".join(failures))
        try:
            from bot.alerts import send_notification
            send_notification(
                f"Health Check FAILED\n" + "\n".join(f"- {f}" for f in failures)
            )
        except Exception:
            pass
        sys.exit(1)
    else:
        logger.info("Health check passed")


if __name__ == "__main__":
    main()
