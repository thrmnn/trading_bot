"""Integration tests — cross-module interactions."""
import pytest
import sys
import os
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from strategy.base import Signal
from risk.manager import RiskManager, PositionSize
from main import run_scan


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_signal(
    symbol: str = "BTC/USDT",
    direction: str = "long",
    entry: float = 50000.0,
    stop_loss: float = 49500.0,
    tp1: float = 51000.0,
    tp2: float = 51500.0,
    tp3: float = 52500.0,
    score: int = 80,
    strategy: str = "EMA Pullback",
) -> Signal:
    return Signal(
        symbol=symbol,
        direction=direction,
        strategy=strategy,
        entry=entry,
        stop_loss=stop_loss,
        tp1=tp1,
        tp2=tp2,
        tp3=tp3,
        score=score,
        timeframe="4h",
        reasoning="integration test signal",
    )


# ---------------------------------------------------------------------------
# Test: position sizing with risk budget
# ---------------------------------------------------------------------------

class TestPositionSizingIntegration:
    """Verify RiskManager calculates sensible positions from signals."""

    def test_risk_amount_within_budget(self):
        """Risk amount should not exceed MAX_RISK_PER_TRADE * account."""
        rm = RiskManager(account_balance=10000, open_risk=0.0, open_positions=0)
        signal = _make_signal()
        pos = rm.calculate_position(signal, "crypto")
        assert pos.approved
        # 1.5% of $10000 = $150
        assert pos.risk_amount <= 10000 * 0.015 + 0.01  # small float tolerance

    def test_units_derived_from_risk_and_stop_distance(self):
        """units = risk_amount / stop_distance."""
        rm = RiskManager(account_balance=10000, open_risk=0.0, open_positions=0)
        signal = _make_signal(entry=100.0, stop_loss=95.0,
                              tp1=110.0, tp2=115.0, tp3=122.5)
        pos = rm.calculate_position(signal, "crypto")
        assert pos.approved
        stop_distance = abs(signal.entry - signal.stop_loss)  # 5.0
        expected_units = pos.risk_amount / stop_distance
        assert abs(pos.units - round(expected_units, 6)) < 0.001

    def test_position_rejected_when_portfolio_risk_full(self):
        """No new position when portfolio risk budget is exhausted."""
        rm = RiskManager(account_balance=10000, open_risk=0.08, open_positions=3)
        signal = _make_signal()
        pos = rm.calculate_position(signal, "crypto")
        assert not pos.approved
        assert "risk" in pos.rejection_reason.lower()

    def test_drawdown_multiplier_reduces_size(self):
        """When drawdown guard returns 0.5x, position should be ~half normal."""
        from risk.drawdown import DrawdownGuard, DrawdownState, GUARD_FILE

        backup = None
        if os.path.exists(GUARD_FILE):
            with open(GUARD_FILE) as f:
                backup = f.read()

        # Force 3 consecutive losses to trigger 0.5x multiplier
        state = DrawdownState(
            consecutive_losses=3, equity_peak=10000, current_equity=10000
        )
        state.save()

        rm_half = RiskManager(account_balance=10000, open_risk=0.0, open_positions=0)
        signal = _make_signal(entry=100.0, stop_loss=95.0,
                              tp1=110.0, tp2=115.0, tp3=122.5)
        pos_half = rm_half.calculate_position(signal, "crypto")

        # Restore state
        if backup:
            with open(GUARD_FILE, "w") as f:
                f.write(backup)
        else:
            os.remove(GUARD_FILE)

        # Now compute normal position
        fresh = DrawdownState(
            consecutive_losses=0, equity_peak=10000, current_equity=10000
        )
        fresh.save()

        rm_full = RiskManager(account_balance=10000, open_risk=0.0, open_positions=0)
        pos_full = rm_full.calculate_position(signal, "crypto")

        # Clean up
        if backup:
            with open(GUARD_FILE, "w") as f:
                f.write(backup)
        elif os.path.exists(GUARD_FILE):
            os.remove(GUARD_FILE)

        assert pos_half.approved and pos_full.approved
        # Half-size position should have roughly half the risk amount
        assert pos_half.risk_amount < pos_full.risk_amount
        ratio = pos_half.risk_amount / pos_full.risk_amount
        assert 0.45 <= ratio <= 0.55, f"Expected ~0.5x ratio, got {ratio:.3f}"


# ---------------------------------------------------------------------------
# Test: scan_market integration with mocked fetchers
# ---------------------------------------------------------------------------

class TestScanMarketIntegration:
    """Verify scan_market orchestrates scanner + correlation guard."""

    def test_scan_market_calls_scan_symbol_for_each_symbol(self):
        """scan_market should iterate all symbols and call scan_symbol."""
        with patch("bot.scanner.scan_symbol", return_value=[]) as mock_scan_sym, \
             patch("bot.scanner.CorrelationGuard") as mock_corr_cls, \
             patch("bot.scanner.get_open_trades", return_value=[]):
            mock_corr = MagicMock()
            mock_corr.filter_signals.return_value = ([], [])
            mock_corr_cls.return_value = mock_corr

            from bot.scanner import scan_market
            result = scan_market("crypto")

            assert mock_scan_sym.call_count == 10  # 10 crypto symbols
            assert result == []

    def test_scan_market_returns_sorted_by_score(self):
        """Signals should come back sorted by score descending."""
        sig_low = _make_signal(score=60)
        sig_high = _make_signal(score=90)
        pos = PositionSize(units=1, risk_amount=100, risk_pct=0.01,
                           leverage_suggested=1.0, approved=True)

        def fake_scan_symbol(exchange_id, symbol, market_type):
            if symbol == "BTC/USDT":
                return [(sig_low, pos)]
            elif symbol == "ETH/USDT":
                return [(sig_high, pos)]
            return []

        with patch("bot.scanner.scan_symbol", side_effect=fake_scan_symbol), \
             patch("bot.scanner.CorrelationGuard") as mock_corr_cls, \
             patch("bot.scanner.get_open_trades", return_value=[]):
            mock_corr = MagicMock()
            # Pass all signals through
            mock_corr.filter_signals.side_effect = lambda sigs, _: (sigs, [])
            mock_corr_cls.return_value = mock_corr

            from bot.scanner import scan_market
            result = scan_market("crypto")

        assert len(result) == 2
        assert result[0][0].score >= result[1][0].score


# ---------------------------------------------------------------------------
# Test: run_scan dry-run end-to-end
# ---------------------------------------------------------------------------

class TestRunScanDryRun:
    """Test run_scan in dry-run mode end-to-end with mocked scanner."""

    def test_dry_run_returns_signal_count(self):
        """run_scan(dry_run=True) should return signal count, skip alerts."""
        sig = _make_signal()
        pos = PositionSize(units=1, risk_amount=100, risk_pct=0.01,
                           leverage_suggested=1.0, approved=True)

        with patch("main.scan_market", return_value=[(sig, pos)]), \
             patch("main.update_obsidian_watchlist") as mock_watchlist, \
             patch("main.send_alert") as mock_alert, \
             patch("main.send_scan_summary") as mock_summary, \
             patch("risk.drawdown.DrawdownGuard") as mock_guard_cls:
            mock_guard = MagicMock()
            mock_guard.is_halted.return_value = (False, "")
            mock_guard.sizing_multiplier.return_value = 1.0
            mock_guard.status_str.return_value = "Active"
            mock_guard_cls.return_value = mock_guard

            count = run_scan(dry_run=True)

        assert count == 1
        mock_alert.assert_not_called()
        mock_watchlist.assert_not_called()
        mock_summary.assert_not_called()


# ---------------------------------------------------------------------------
# Test: correlation guard filters correlated signals
# ---------------------------------------------------------------------------

class TestCorrelationGuardIntegration:
    """Verify CorrelationGuard filters correlated signals correctly."""

    def test_filter_rejects_correlated_pair(self):
        """Two signals with correlation > threshold should result in one rejection."""
        import numpy as np
        import pandas as pd
        from risk.correlation import CorrelationGuard

        guard = CorrelationGuard(max_correlation=0.7)

        # Manually set a cached matrix with high correlation
        symbols = ["BTC/USDT", "ETH/USDT"]
        matrix = pd.DataFrame(
            [[1.0, 0.95], [0.95, 1.0]],
            index=symbols, columns=symbols,
        )
        guard._cached_matrix = matrix
        guard._cached_at = __import__("time").time()  # fresh cache

        sig_btc = _make_signal(symbol="BTC/USDT", score=80)
        sig_eth = _make_signal(symbol="ETH/USDT", score=70)
        pos = PositionSize(units=1, risk_amount=100, risk_pct=0.01,
                           leverage_suggested=1.0, approved=True)

        approved, rejected = guard.filter_signals(
            [(sig_btc, pos), (sig_eth, pos)],
            open_positions=[],
        )

        assert len(approved) == 1
        assert len(rejected) == 1
        assert approved[0][0].symbol == "BTC/USDT"  # higher score kept
        assert rejected[0].symbol == "ETH/USDT"
        assert rejected[0].correlation > 0.7

    def test_filter_passes_uncorrelated_pair(self):
        """Two signals with low correlation should both pass."""
        import pandas as pd
        from risk.correlation import CorrelationGuard

        guard = CorrelationGuard(max_correlation=0.7)

        symbols = ["BTC/USDT", "XAU/USD"]
        matrix = pd.DataFrame(
            [[1.0, 0.15], [0.15, 1.0]],
            index=symbols, columns=symbols,
        )
        guard._cached_matrix = matrix
        guard._cached_at = __import__("time").time()

        sig_btc = _make_signal(symbol="BTC/USDT", score=80)
        sig_gold = _make_signal(symbol="XAU/USD", score=75)
        pos = PositionSize(units=1, risk_amount=100, risk_pct=0.01,
                           leverage_suggested=1.0, approved=True)

        approved, rejected = guard.filter_signals(
            [(sig_btc, pos), (sig_gold, pos)],
            open_positions=[],
        )

        assert len(approved) == 2
        assert len(rejected) == 0


# ---------------------------------------------------------------------------
# Test: strategy tracker adjusts min score
# ---------------------------------------------------------------------------

class TestStrategyTrackerIntegration:
    """Verify StrategyTracker adjusts min scores based on trade history."""

    def test_poor_performance_raises_min_score(self):
        """Win rate < 30% should increase the minimum score threshold."""
        import tempfile
        from risk.strategy_tracker import StrategyTracker

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmp_path = f.name

        try:
            tracker = StrategyTracker(state_file=tmp_path)

            # Record 10 trades with very low win rate (1 win, 9 losses)
            for i in range(10):
                won = i == 0  # only first trade is a win
                tracker.record_trade("EMA Pullback", won=won, pnl_r=1.5 if won else -1.0)

            stats = tracker.get_stats("EMA Pullback")
            assert stats.win_rate == 10.0  # 1/10 = 10%
            assert stats.adjusted_min_score > stats.base_min_score
        finally:
            os.unlink(tmp_path)

    def test_good_performance_lowers_min_score(self):
        """Win rate > 60% should decrease the minimum score threshold."""
        import tempfile
        from risk.strategy_tracker import StrategyTracker

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmp_path = f.name

        try:
            tracker = StrategyTracker(state_file=tmp_path)

            # Record 10 trades with 80% win rate
            for i in range(10):
                won = i < 8
                tracker.record_trade("Breakout + Retest", won=won, pnl_r=2.0 if won else -1.0)

            stats = tracker.get_stats("Breakout + Retest")
            assert stats.win_rate == 80.0
            assert stats.adjusted_min_score < stats.base_min_score
        finally:
            os.unlink(tmp_path)
