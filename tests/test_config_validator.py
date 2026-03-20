"""Tests for config_validator.py."""

import pytest
from unittest.mock import patch


def test_valid_config_passes():
    """Default config should pass validation."""
    from config_validator import validate_config
    errors = validate_config()
    assert errors == [], f"Default config has errors: {errors}"


def test_partial_exit_ratios_must_sum_to_one():
    from config_validator import validate_config
    with patch("config.PARTIAL_EXIT_RATIOS", [0.5, 0.3, 0.1]):
        errors = validate_config()
        ratio_errors = [e for e in errors if "PARTIAL_EXIT_RATIOS" in e]
        assert len(ratio_errors) == 1


def test_risk_bounds_enforced():
    from config_validator import validate_config
    with patch("config.MAX_RISK_PER_TRADE", 0.10):
        errors = validate_config()
        assert any("MAX_RISK_PER_TRADE" in e for e in errors)


def test_negative_account_balance():
    from config_validator import validate_config
    with patch("config.ACCOUNT_BALANCE", -100):
        errors = validate_config()
        assert any("ACCOUNT_BALANCE" in e for e in errors)


def test_min_rr_below_one():
    from config_validator import validate_config
    with patch("config.MIN_RR_RATIO", 0.5):
        errors = validate_config()
        assert any("MIN_RR_RATIO" in e for e in errors)


def test_live_mode_requires_confirmation():
    """Going live on mainnet requires CONFIRM_LIVE_TRADING=yes."""
    from config_validator import validate_config
    with patch("config.LIVE_EXECUTION_ENABLED", True), \
         patch("config.TESTNET_MODE", False), \
         patch.dict("os.environ", {"CONFIRM_LIVE_TRADING": ""}, clear=False):
        errors = validate_config()
        assert any("CONFIRM_LIVE_TRADING" in e for e in errors)


def test_live_mode_with_confirmation_passes():
    from config_validator import validate_config
    with patch("config.LIVE_EXECUTION_ENABLED", True), \
         patch("config.TESTNET_MODE", False), \
         patch.dict("os.environ", {"CONFIRM_LIVE_TRADING": "yes"}, clear=False):
        errors = validate_config()
        assert not any("CONFIRM_LIVE_TRADING" in e for e in errors)
