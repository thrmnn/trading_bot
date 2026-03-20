"""Config validation — run at startup to catch misconfiguration early."""

from __future__ import annotations

import os
import sys


def validate_config() -> list[str]:
    """Validate all configuration values. Returns list of error strings (empty = OK)."""
    import config as cfg

    errors: list[str] = []

    # Partial exit ratios must sum to 1.0
    ratio_sum = sum(cfg.PARTIAL_EXIT_RATIOS)
    if abs(ratio_sum - 1.0) > 0.001:
        errors.append(
            f"PARTIAL_EXIT_RATIOS sum to {ratio_sum:.3f}, expected 1.0: {cfg.PARTIAL_EXIT_RATIOS}"
        )

    # Risk bounds
    if not 0 < cfg.MAX_RISK_PER_TRADE <= 0.05:
        errors.append(f"MAX_RISK_PER_TRADE={cfg.MAX_RISK_PER_TRADE} — expected 0 < x <= 0.05")

    if not 0 < cfg.MAX_PORTFOLIO_RISK <= 0.20:
        errors.append(f"MAX_PORTFOLIO_RISK={cfg.MAX_PORTFOLIO_RISK} — expected 0 < x <= 0.20")

    if not 0 < cfg.MAX_DAILY_LOSS <= 0.10:
        errors.append(f"MAX_DAILY_LOSS={cfg.MAX_DAILY_LOSS} — expected 0 < x <= 0.10")

    if cfg.MIN_RR_RATIO < 1.0:
        errors.append(f"MIN_RR_RATIO={cfg.MIN_RR_RATIO} — must be >= 1.0")

    if cfg.MAX_CONCURRENT_POSITIONS < 1:
        errors.append(f"MAX_CONCURRENT_POSITIONS={cfg.MAX_CONCURRENT_POSITIONS} — must be >= 1")

    # Score bounds
    if not 0 < cfg.MIN_SETUP_SCORE <= 100:
        errors.append(f"MIN_SETUP_SCORE={cfg.MIN_SETUP_SCORE} — expected 0 < x <= 100")

    for name, score in cfg.STRATEGY_MIN_SCORES.items():
        if not 0 < score <= 100:
            errors.append(f"STRATEGY_MIN_SCORES['{name}']={score} — expected 0 < x <= 100")

    # Correlation guard
    if not 0 < cfg.MAX_CORRELATION <= 1.0:
        errors.append(f"MAX_CORRELATION={cfg.MAX_CORRELATION} — expected 0 < x <= 1.0")

    # Fee and slippage rates
    required_markets = {"crypto", "forex", "gold"}
    for rate_name in ("FEE_RATE", "SLIPPAGE_RATE"):
        rate_dict = getattr(cfg, rate_name, {})
        if not isinstance(rate_dict, dict):
            errors.append(f"{rate_name} must be a dict, got {type(rate_dict).__name__}")
            continue
        missing_keys = required_markets - set(rate_dict.keys())
        if missing_keys:
            errors.append(f"{rate_name} missing market keys: {missing_keys}")
        for market, rate in rate_dict.items():
            if not isinstance(rate, (int, float)) or rate < 0 or rate > 0.1:
                errors.append(f"{rate_name}['{market}']={rate} — expected 0 <= x <= 0.1")

    # Account balance sanity
    if cfg.ACCOUNT_BALANCE <= 0:
        errors.append(f"ACCOUNT_BALANCE={cfg.ACCOUNT_BALANCE} — must be positive")

    # Watchlist must have symbols
    for market, mcfg in cfg.WATCHLIST.items():
        if not mcfg.get("symbols"):
            errors.append(f"WATCHLIST['{market}'] has no symbols")

    # Live-mode double-confirmation
    if cfg.LIVE_EXECUTION_ENABLED and not cfg.TESTNET_MODE:
        confirm_env = os.getenv("CONFIRM_LIVE_TRADING", "").lower()
        if confirm_env != "yes":
            errors.append(
                "LIVE_EXECUTION_ENABLED=true with TESTNET_MODE=false requires "
                "CONFIRM_LIVE_TRADING=yes in environment"
            )

    return errors


def validate_or_exit() -> None:
    """Validate config and exit with error message if invalid."""
    errors = validate_config()
    if errors:
        print("=" * 60)
        print("  CONFIG VALIDATION FAILED")
        print("=" * 60)
        for err in errors:
            print(f"  - {err}")
        print("=" * 60)
        sys.exit(1)
