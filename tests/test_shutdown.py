"""Tests for graceful shutdown signal handling."""
import pytest
import signal as _signal
from unittest.mock import patch, MagicMock
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


def test_shutdown_handlers_registered():
    """Verify _setup_shutdown_handlers registers SIGTERM and SIGINT handlers."""
    from main import _setup_shutdown_handlers

    with patch("main.signal.signal") as mock_signal:
        _setup_shutdown_handlers()
        calls = [c[0][0] for c in mock_signal.call_args_list]
        assert _signal.SIGTERM in calls
        assert _signal.SIGINT in calls


def test_shutdown_handler_calls_emergency_shutdown():
    """When LIVE_EXECUTION_ENABLED=True, handler calls emergency_shutdown."""
    from main import _setup_shutdown_handlers

    mock_executor_instance = MagicMock()
    mock_executor_instance.emergency_shutdown.return_value = {
        "BTC/USDT": {"orders_cancelled": 2, "position_closed": True, "errors": []}
    }

    with patch("main.signal.signal") as mock_signal:
        _setup_shutdown_handlers()
        # Extract the handler function that was registered
        handler = mock_signal.call_args_list[0][0][1]

    with patch("bot.executor.ExchangeExecutor", return_value=mock_executor_instance), \
         patch("config.LIVE_EXECUTION_ENABLED", True):
        with pytest.raises(SystemExit) as exc_info:
            handler(_signal.SIGTERM, None)
        assert exc_info.value.code == 0
        mock_executor_instance.emergency_shutdown.assert_called_once()


def test_shutdown_handler_raises_system_exit():
    """Handler always raises SystemExit(0)."""
    from main import _setup_shutdown_handlers

    with patch("main.signal.signal") as mock_signal:
        _setup_shutdown_handlers()
        handler = mock_signal.call_args_list[0][0][1]

    with patch("config.LIVE_EXECUTION_ENABLED", False):
        with pytest.raises(SystemExit) as exc_info:
            handler(_signal.SIGINT, None)
        assert exc_info.value.code == 0


def test_shutdown_handler_survives_executor_error():
    """Handler still exits cleanly even if executor raises an error."""
    from main import _setup_shutdown_handlers

    with patch("main.signal.signal") as mock_signal:
        _setup_shutdown_handlers()
        handler = mock_signal.call_args_list[0][0][1]

    with patch("bot.executor.ExchangeExecutor", side_effect=RuntimeError("connection failed")), \
         patch("config.LIVE_EXECUTION_ENABLED", True):
        with pytest.raises(SystemExit) as exc_info:
            handler(_signal.SIGTERM, None)
        assert exc_info.value.code == 0
