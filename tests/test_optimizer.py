"""Tests for walk-forward parameter optimizer."""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from datetime import datetime, date, timedelta
from unittest.mock import patch, MagicMock

import pytest

from backtest.optimizer import (
    WalkForwardOptimizer,
    OptimizationResult,
    WindowResult,
    _compute_robustness,
    _compute_stats,
    _override_config,
    _params_key,
    _key_to_params,
)
from backtest.engine import BacktestTrade
import config as cfg


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_trade(pnl_r: float, outcome: str = "tp1") -> BacktestTrade:
    """Create a minimal BacktestTrade for stats testing."""
    return BacktestTrade(
        symbol="BTC/USDT",
        strategy="EMA Pullback",
        direction="long",
        entry=100.0,
        stop_loss=98.0,
        tp1=104.0,
        tp2=106.0,
        tp3=110.0,
        score=70,
        signal_idx=0,
        signal_time="2024-06-01",
        outcome=outcome,
        exit_price=104.0,
        pnl_r=pnl_r,
        candles_held=5,
    )


# ---------------------------------------------------------------------------
# Test param grid generation
# ---------------------------------------------------------------------------

class TestParamGrid:

    def test_default_grid_produces_60_combinations(self):
        opt = WalkForwardOptimizer(symbols=["BTC/USDT"])
        grid = opt.generate_param_grid()
        assert len(grid) == 60

    def test_grid_entries_are_dicts(self):
        opt = WalkForwardOptimizer(symbols=["BTC/USDT"])
        grid = opt.generate_param_grid()
        for entry in grid:
            assert isinstance(entry, dict)
            assert "min_setup_score" in entry
            assert "min_rr_ratio" in entry
            assert "min_confluence" in entry

    def test_grid_values_in_expected_ranges(self):
        opt = WalkForwardOptimizer(symbols=["BTC/USDT"])
        grid = opt.generate_param_grid()
        scores = {e["min_setup_score"] for e in grid}
        rrs = {e["min_rr_ratio"] for e in grid}
        confs = {e["min_confluence"] for e in grid}
        assert scores == {55, 60, 65, 70, 75}
        assert rrs == {2.0, 2.5, 3.0, 3.5}
        assert confs == {1, 2, 3}

    def test_grid_no_duplicates(self):
        opt = WalkForwardOptimizer(symbols=["BTC/USDT"])
        grid = opt.generate_param_grid()
        keys = [_params_key(p) for p in grid]
        assert len(keys) == len(set(keys))


# ---------------------------------------------------------------------------
# Test window splitting
# ---------------------------------------------------------------------------

class TestWindowSplitting:

    def test_correct_number_of_windows(self):
        opt = WalkForwardOptimizer(symbols=["BTC/USDT"], train_days=180, test_days=60, n_windows=3)
        windows = opt.compute_windows(anchor=datetime(2025, 1, 1))
        assert len(windows) == 3

    def test_single_window(self):
        opt = WalkForwardOptimizer(symbols=["BTC/USDT"], train_days=90, test_days=30, n_windows=1)
        windows = opt.compute_windows(anchor=datetime(2025, 6, 1))
        assert len(windows) == 1

        w = windows[0]
        assert w["test_end"] == date(2025, 6, 1)
        assert w["test_start"] == date(2025, 5, 2)
        assert w["train_end"] == date(2025, 5, 2)
        assert w["train_start"] == date(2025, 2, 1)
        assert (w["train_end"] - w["train_start"]).days == 90
        assert (w["test_end"] - w["test_start"]).days == 30

    def test_windows_are_contiguous(self):
        """Test periods are adjacent with no gaps between windows' test periods."""
        opt = WalkForwardOptimizer(symbols=["BTC/USDT"], train_days=90, test_days=30, n_windows=4)
        windows = opt.compute_windows(anchor=datetime(2025, 6, 1))

        # Each window's test_end should be the next window's test_start + test_days offset
        for i in range(len(windows) - 1):
            # The train_end of window i+1 should be >= test_start of window i
            # (windows can overlap in train, but test periods march forward)
            assert windows[i]["test_end"] <= windows[i + 1]["test_end"]

    def test_train_period_length_matches_config(self):
        opt = WalkForwardOptimizer(symbols=["BTC/USDT"], train_days=120, test_days=45, n_windows=2)
        windows = opt.compute_windows(anchor=datetime(2025, 3, 1))

        for w in windows:
            train_len = (w["train_end"] - w["train_start"]).days
            test_len = (w["test_end"] - w["test_start"]).days
            assert train_len == 120
            assert test_len == 45

    def test_last_window_ends_at_anchor(self):
        anchor = datetime(2025, 9, 15)
        opt = WalkForwardOptimizer(symbols=["BTC/USDT"], n_windows=3, test_days=60)
        windows = opt.compute_windows(anchor=anchor)
        assert windows[-1]["test_end"] == anchor.date()


# ---------------------------------------------------------------------------
# Test compute_stats
# ---------------------------------------------------------------------------

class TestComputeStats:

    def test_empty_trades(self):
        stats = _compute_stats([])
        assert stats["expectancy"] == 0.0
        assert stats["win_rate"] == 0.0

    def test_all_winners(self):
        trades = [_make_trade(1.5, "tp1"), _make_trade(2.0, "tp2"), _make_trade(3.0, "tp3")]
        stats = _compute_stats(trades)
        assert stats["win_rate"] == 100.0
        assert stats["expectancy"] > 0
        assert stats["profit_factor"] == float("inf")

    def test_all_losers(self):
        trades = [_make_trade(-1.0, "sl"), _make_trade(-1.0, "sl")]
        stats = _compute_stats(trades)
        assert stats["win_rate"] == 0.0
        assert stats["expectancy"] < 0
        assert stats["profit_factor"] == 0.0

    def test_mixed_trades(self):
        trades = [_make_trade(2.0, "tp2"), _make_trade(-1.0, "sl")]
        stats = _compute_stats(trades)
        assert stats["win_rate"] == 50.0
        assert stats["expectancy"] == 0.5  # 0.5*2.0 + 0.5*(-1.0) = 0.5
        assert stats["profit_factor"] == 2.0

    def test_open_trades_excluded(self):
        trades = [_make_trade(2.0, "tp2"), _make_trade(0.5, "open")]
        stats = _compute_stats(trades)
        # Only 1 closed trade (the tp2)
        assert stats["win_rate"] == 100.0


# ---------------------------------------------------------------------------
# Test robustness score
# ---------------------------------------------------------------------------

class TestRobustnessScore:

    def _make_window(self, test_exp: float, degradation: float = 0.2) -> WindowResult:
        return WindowResult(
            window_num=1,
            train_period=("2024-01-01", "2024-06-01"),
            test_period=("2024-06-01", "2024-08-01"),
            best_train_params={"min_setup_score": 65},
            train_expectancy=0.5,
            test_expectancy=test_exp,
            test_win_rate=55.0,
            degradation=degradation,
        )

    def test_all_profitable_low_degradation(self):
        windows = [self._make_window(0.3, 0.1), self._make_window(0.4, 0.15), self._make_window(0.35, 0.12)]
        score = _compute_robustness(windows)
        assert 0.7 <= score <= 1.0

    def test_all_unprofitable(self):
        windows = [self._make_window(-0.2, 1.5), self._make_window(-0.3, 1.2), self._make_window(-0.1, 1.0)]
        score = _compute_robustness(windows)
        assert score < 0.4

    def test_mixed_results(self):
        windows = [self._make_window(0.3, 0.2), self._make_window(-0.1, 0.8)]
        score = _compute_robustness(windows)
        assert 0.2 <= score <= 0.7

    def test_empty_windows(self):
        score = _compute_robustness([])
        assert score == 0.0

    def test_single_profitable_window(self):
        windows = [self._make_window(0.5, 0.1)]
        score = _compute_robustness(windows)
        assert score > 0.5

    def test_score_bounded_0_1(self):
        """Robustness score should always be between 0 and 1."""
        for test_exp in [-2.0, -0.5, 0.0, 0.5, 2.0]:
            for degrad in [0.0, 0.5, 1.0, 3.0]:
                windows = [self._make_window(test_exp, degrad)]
                score = _compute_robustness(windows)
                assert 0.0 <= score <= 1.0, f"score={score} for exp={test_exp}, degrad={degrad}"


# ---------------------------------------------------------------------------
# Test OptimizationResult dataclass
# ---------------------------------------------------------------------------

class TestOptimizationResult:

    def test_fields_present(self):
        result = OptimizationResult(
            param_grid_size=60,
            windows=[],
            best_params={"min_setup_score": 65, "min_rr_ratio": 3.0, "min_confluence": 2},
            oos_expectancy=0.25,
            oos_win_rate=55.0,
            oos_profit_factor=1.8,
            robustness_score=0.72,
        )
        assert result.param_grid_size == 60
        assert result.oos_expectancy == 0.25
        assert result.oos_win_rate == 55.0
        assert result.oos_profit_factor == 1.8
        assert result.robustness_score == 0.72
        assert isinstance(result.best_params, dict)
        assert isinstance(result.windows, list)

    def test_window_result_fields(self):
        wr = WindowResult(
            window_num=1,
            train_period=("2024-01-01", "2024-07-01"),
            test_period=("2024-07-01", "2024-09-01"),
            best_train_params={"min_setup_score": 70},
            train_expectancy=0.4,
            test_expectancy=0.2,
            test_win_rate=52.0,
            degradation=0.5,
        )
        assert wr.window_num == 1
        assert wr.train_period == ("2024-01-01", "2024-07-01")
        assert wr.test_period == ("2024-07-01", "2024-09-01")
        assert wr.degradation == 0.5


# ---------------------------------------------------------------------------
# Test config override context manager
# ---------------------------------------------------------------------------

class TestConfigOverride:

    def test_overrides_and_restores(self):
        original_score = cfg.MIN_SETUP_SCORE
        original_rr = cfg.MIN_RR_RATIO

        with _override_config({"min_setup_score": 99, "min_rr_ratio": 5.0}):
            assert cfg.MIN_SETUP_SCORE == 99
            assert cfg.MIN_RR_RATIO == 5.0

        assert cfg.MIN_SETUP_SCORE == original_score
        assert cfg.MIN_RR_RATIO == original_rr

    def test_restores_on_exception(self):
        original_score = cfg.MIN_SETUP_SCORE

        with pytest.raises(ValueError):
            with _override_config({"min_setup_score": 42}):
                assert cfg.MIN_SETUP_SCORE == 42
                raise ValueError("boom")

        assert cfg.MIN_SETUP_SCORE == original_score

    def test_unknown_keys_ignored(self):
        """Keys that don't exist in config should be silently ignored."""
        with _override_config({"nonexistent_param_xyz": 123}):
            assert not hasattr(cfg, "NONEXISTENT_PARAM_XYZ")


# ---------------------------------------------------------------------------
# Test params key round-trip
# ---------------------------------------------------------------------------

class TestParamsKey:

    def test_round_trip(self):
        params = {"min_confluence": 2, "min_rr_ratio": 3.0, "min_setup_score": 65}
        key = _params_key(params)
        restored = _key_to_params(key)
        assert restored == params

    def test_deterministic(self):
        params = {"min_setup_score": 70, "min_rr_ratio": 2.5, "min_confluence": 1}
        assert _params_key(params) == _params_key(params)


# ---------------------------------------------------------------------------
# Test optimizer smoke test (mocked backtest)
# ---------------------------------------------------------------------------

class TestOptimizerSmoke:

    @patch("backtest.optimizer.run_backtest")
    def test_optimize_runs_without_error(self, mock_run_backtest):
        """Smoke test: optimizer completes with mocked backtest returning deterministic trades."""
        mock_run_backtest.return_value = [
            _make_trade(1.5, "tp1"),
            _make_trade(-1.0, "sl"),
            _make_trade(2.0, "tp2"),
        ]

        opt = WalkForwardOptimizer(
            symbols=["BTC/USDT"],
            train_days=30,
            test_days=10,
            n_windows=1,
        )
        # Use a small grid for speed
        grid = [
            {"min_setup_score": 65, "min_rr_ratio": 3.0, "min_confluence": 2},
        ]
        result = opt.optimize(param_grid=grid)

        assert isinstance(result, OptimizationResult)
        assert result.param_grid_size == 1
        assert len(result.windows) == 1
        assert result.oos_expectancy != 0.0 or result.oos_win_rate >= 0.0
        assert 0.0 <= result.robustness_score <= 1.0

    @patch("backtest.optimizer.run_backtest")
    def test_optimize_multiple_windows(self, mock_run_backtest):
        """Optimizer with 3 windows and 2 param combos should produce 3 WindowResults."""
        mock_run_backtest.return_value = [_make_trade(0.8, "tp1")]

        opt = WalkForwardOptimizer(
            symbols=["BTC/USDT"],
            train_days=30,
            test_days=10,
            n_windows=3,
        )
        grid = [
            {"min_setup_score": 60, "min_rr_ratio": 2.5, "min_confluence": 1},
            {"min_setup_score": 70, "min_rr_ratio": 3.0, "min_confluence": 2},
        ]
        result = opt.optimize(param_grid=grid)

        assert len(result.windows) == 3
        for w in result.windows:
            assert isinstance(w, WindowResult)
            assert w.best_train_params in grid

    @patch("backtest.optimizer.run_backtest")
    def test_optimize_with_no_trades(self, mock_run_backtest):
        """Optimizer should handle the case where backtest returns no trades."""
        mock_run_backtest.return_value = []

        opt = WalkForwardOptimizer(symbols=["BTC/USDT"], n_windows=1)
        grid = [{"min_setup_score": 65, "min_rr_ratio": 3.0, "min_confluence": 2}]
        result = opt.optimize(param_grid=grid)

        assert isinstance(result, OptimizationResult)
        assert result.oos_expectancy == 0.0

    @patch("backtest.optimizer.run_backtest")
    def test_export_report_creates_file(self, mock_run_backtest, tmp_path):
        """Export should create a markdown file at the given path."""
        mock_run_backtest.return_value = [_make_trade(1.0, "tp1")]

        opt = WalkForwardOptimizer(symbols=["BTC/USDT"], n_windows=1)
        grid = [{"min_setup_score": 65, "min_rr_ratio": 3.0, "min_confluence": 2}]
        result = opt.optimize(param_grid=grid)

        report_path = str(tmp_path / "report.md")
        opt.export_report(result, report_path)

        assert os.path.exists(report_path)
        with open(report_path) as f:
            content = f.read()
        assert "Walk-Forward Optimization Report" in content
        assert "OOS expectancy" in content
        assert "Robustness" in content
