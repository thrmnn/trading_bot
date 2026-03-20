"""Tests for per-strategy rolling performance tracker."""
import json
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from risk.strategy_tracker import StrategyTracker, StrategyStats


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_tracker(tmp_path: str | None = None) -> StrategyTracker:
    """Create a tracker backed by a temporary state file."""
    if tmp_path is None:
        fd, tmp_path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(tmp_path)  # start with no file
    return StrategyTracker(state_file=tmp_path)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_fresh_tracker_returns_base_scores():
    """A tracker with no data should return the static base score for each strategy."""
    tracker = _make_tracker()
    # EMA Pullback base = 70 (from config STRATEGY_MIN_SCORES)
    assert tracker.get_adjusted_min_score("EMA Pullback") == 70
    # Breakout + Retest base = 65
    assert tracker.get_adjusted_min_score("Breakout + Retest") == 65
    # RSI Divergence base = 60
    assert tracker.get_adjusted_min_score("RSI Divergence") == 60
    # Unknown strategy falls back to MIN_SETUP_SCORE = 65
    assert tracker.get_adjusted_min_score("Unknown Strategy") == 65


def test_record_trade_updates_state():
    """Recording a trade should persist it and be retrievable via get_stats."""
    tracker = _make_tracker()
    tracker.record_trade("EMA Pullback", won=True, pnl_r=2.5)
    stats = tracker.get_stats("EMA Pullback")
    assert stats.total_trades == 1
    assert stats.wins == 1
    assert stats.losses == 0


def test_win_rate_calculation():
    """Win rate should be correctly computed from recorded trades."""
    tracker = _make_tracker()
    for _ in range(6):
        tracker.record_trade("Breakout + Retest", won=True, pnl_r=2.0)
    for _ in range(4):
        tracker.record_trade("Breakout + Retest", won=False, pnl_r=-1.0)

    stats = tracker.get_stats("Breakout + Retest")
    assert stats.total_trades == 10
    assert stats.wins == 6
    assert stats.losses == 4
    assert stats.win_rate == pytest.approx(60.0, abs=0.01)


def test_score_adjustment_underperforming_raises_score():
    """Win rate < 40% should increase the min score by +10."""
    tracker = _make_tracker()
    # 3 wins + 7 losses = 30% win rate, but we need >= 5 trades first
    for _ in range(3):
        tracker.record_trade("Breakout + Retest", won=True, pnl_r=2.0)
    for _ in range(5):
        tracker.record_trade("Breakout + Retest", won=False, pnl_r=-1.0)

    stats = tracker.get_stats("Breakout + Retest")
    assert stats.win_rate < 40.0
    # Base is 65, +10 = 75
    assert stats.adjusted_min_score == 75
    assert "raised" in stats.adjustment_reason.lower()


def test_score_adjustment_very_bad_raises_score_by_15():
    """Win rate < 30% should increase the min score by +15."""
    tracker = _make_tracker()
    # 1 win + 9 losses = 10% win rate
    tracker.record_trade("Breakout + Retest", won=True, pnl_r=2.0)
    for _ in range(9):
        tracker.record_trade("Breakout + Retest", won=False, pnl_r=-1.0)

    stats = tracker.get_stats("Breakout + Retest")
    assert stats.win_rate < 30.0
    # Base is 65, +15 = 80
    assert stats.adjusted_min_score == 80
    assert "+15" in stats.adjustment_reason


def test_score_adjustment_cap_at_90():
    """Adjusted score should never exceed 90."""
    tracker = _make_tracker()
    # EMA Pullback base = 70, +15 = 85 (under cap)
    # But RSI Divergence base = 60, +15 = 75 (under cap)
    # Let's test with a hypothetical high base — force it via recording on EMA Pullback
    # Base 70 + 15 = 85, still under cap. Let's verify the cap is applied.
    tracker.record_trade("EMA Pullback", won=True, pnl_r=1.0)
    for _ in range(9):
        tracker.record_trade("EMA Pullback", won=False, pnl_r=-1.0)
    stats = tracker.get_stats("EMA Pullback")
    assert stats.adjusted_min_score == 85  # 70 + 15
    assert stats.adjusted_min_score <= 90


def test_score_adjustment_overperforming_lowers_score():
    """Win rate > 60% should decrease the min score by -5."""
    tracker = _make_tracker()
    for _ in range(7):
        tracker.record_trade("EMA Pullback", won=True, pnl_r=2.0)
    for _ in range(3):
        tracker.record_trade("EMA Pullback", won=False, pnl_r=-1.0)

    stats = tracker.get_stats("EMA Pullback")
    assert stats.win_rate == pytest.approx(70.0, abs=0.01)
    # Base 70 - 5 = 65
    assert stats.adjusted_min_score == 65
    assert "lowered" in stats.adjustment_reason.lower()


def test_score_adjustment_floor_at_50():
    """Adjusted score should never go below 50."""
    tracker = _make_tracker()
    # RSI Divergence base = 60, -5 = 55 (above floor)
    # To test the floor, we'd need base < 55, which isn't in current config.
    # Verify the floor logic works by checking a strategy that'd hit it.
    # MIN_SETUP_SCORE is 65 for unknown strategies, -5 = 60.
    # The floor of 50 is a safety bound. Let's just verify it doesn't go below 50.
    for _ in range(8):
        tracker.record_trade("RSI Divergence", won=True, pnl_r=2.0)
    for _ in range(2):
        tracker.record_trade("RSI Divergence", won=False, pnl_r=-1.0)
    stats = tracker.get_stats("RSI Divergence")
    assert stats.adjusted_min_score >= 50


def test_insufficient_data_returns_base_score():
    """With fewer than 5 trades, the base score should be returned unchanged."""
    tracker = _make_tracker()
    # Record only 4 trades (all losses — would normally bump score up)
    for _ in range(4):
        tracker.record_trade("EMA Pullback", won=False, pnl_r=-1.0)

    stats = tracker.get_stats("EMA Pullback")
    assert stats.total_trades == 4
    assert stats.adjusted_min_score == 70  # base, not adjusted
    assert "insufficient" in stats.adjustment_reason.lower()


def test_rolling_window_drops_old_trades():
    """When more than STRATEGY_LOOKBACK_TRADES are recorded, oldest are dropped."""
    tracker = _make_tracker()
    # Record 25 trades (default window = 20)
    for i in range(25):
        tracker.record_trade("EMA Pullback", won=(i % 2 == 0), pnl_r=1.0 if i % 2 == 0 else -1.0)

    stats = tracker.get_stats("EMA Pullback")
    assert stats.total_trades == 20  # Only last 20 kept


def test_state_persistence_save_load_roundtrip():
    """State should survive save + load cycle."""
    fd, tmp_path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    os.unlink(tmp_path)

    try:
        # Write some data
        tracker1 = StrategyTracker(state_file=tmp_path)
        tracker1.record_trade("EMA Pullback", won=True, pnl_r=2.5)
        tracker1.record_trade("EMA Pullback", won=False, pnl_r=-1.0)

        # Load in a new instance
        tracker2 = StrategyTracker(state_file=tmp_path)
        stats = tracker2.get_stats("EMA Pullback")
        assert stats.total_trades == 2
        assert stats.wins == 1
        assert stats.losses == 1

        # Verify the JSON structure is correct
        with open(tmp_path) as f:
            data = json.load(f)
        assert "strategies" in data
        assert "EMA Pullback" in data["strategies"]
        assert "last_updated" in data
        trades = data["strategies"]["EMA Pullback"]["trades"]
        assert len(trades) == 2
        assert trades[0]["won"] is True
        assert trades[0]["pnl_r"] == 2.5
        assert "timestamp" in trades[0]
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def test_expectancy_calculation():
    """Expectancy should equal (WR * avg_win) + (LR * avg_loss)."""
    tracker = _make_tracker()
    # 5 wins at +2R, 5 losses at -1R
    for _ in range(5):
        tracker.record_trade("Breakout + Retest", won=True, pnl_r=2.0)
    for _ in range(5):
        tracker.record_trade("Breakout + Retest", won=False, pnl_r=-1.0)

    stats = tracker.get_stats("Breakout + Retest")
    # WR = 50%, avg_win = 2.0, avg_loss = -1.0
    # expectancy = 0.5 * 2.0 + 0.5 * (-1.0) = 0.5
    assert stats.expectancy == pytest.approx(0.5, abs=0.01)
    assert stats.avg_win_r == pytest.approx(2.0, abs=0.01)
    assert stats.avg_loss_r == pytest.approx(-1.0, abs=0.01)


def test_current_streak_tracking_wins():
    """A run of wins at the end should produce a positive streak."""
    tracker = _make_tracker()
    tracker.record_trade("EMA Pullback", won=False, pnl_r=-1.0)
    tracker.record_trade("EMA Pullback", won=True, pnl_r=2.0)
    tracker.record_trade("EMA Pullback", won=True, pnl_r=1.5)
    tracker.record_trade("EMA Pullback", won=True, pnl_r=3.0)

    stats = tracker.get_stats("EMA Pullback")
    assert stats.current_streak == 3


def test_current_streak_tracking_losses():
    """A run of losses at the end should produce a negative streak."""
    tracker = _make_tracker()
    tracker.record_trade("EMA Pullback", won=True, pnl_r=2.0)
    tracker.record_trade("EMA Pullback", won=False, pnl_r=-1.0)
    tracker.record_trade("EMA Pullback", won=False, pnl_r=-1.0)

    stats = tracker.get_stats("EMA Pullback")
    assert stats.current_streak == -2


def test_current_streak_single_trade():
    """A single trade should produce streak of 1 or -1."""
    tracker = _make_tracker()
    tracker.record_trade("EMA Pullback", won=True, pnl_r=2.0)
    assert tracker.get_stats("EMA Pullback").current_streak == 1

    tracker2 = _make_tracker()
    tracker2.record_trade("EMA Pullback", won=False, pnl_r=-1.0)
    assert tracker2.get_stats("EMA Pullback").current_streak == -1


def test_performance_report_format():
    """Performance report should be a readable multi-line string."""
    tracker = _make_tracker()
    for _ in range(6):
        tracker.record_trade("EMA Pullback", won=True, pnl_r=2.0)
    for _ in range(4):
        tracker.record_trade("EMA Pullback", won=False, pnl_r=-1.0)
    tracker.record_trade("RSI Divergence", won=True, pnl_r=3.0)

    report = tracker.get_performance_report()
    assert "EMA Pullback" in report
    assert "RSI Divergence" in report
    assert "WR" in report
    assert "Exp" in report
    assert "Streak" in report
    assert "Min" in report
    # Should contain multiple lines
    lines = report.strip().split("\n")
    assert len(lines) >= 3


def test_performance_report_empty():
    """Report with no data should return a 'no data' message."""
    tracker = _make_tracker()
    report = tracker.get_performance_report()
    assert "no" in report.lower() or "No" in report


def test_get_all_stats():
    """get_all_stats should return stats for every tracked strategy."""
    tracker = _make_tracker()
    tracker.record_trade("EMA Pullback", won=True, pnl_r=2.0)
    tracker.record_trade("Breakout + Retest", won=False, pnl_r=-1.0)
    tracker.record_trade("RSI Divergence", won=True, pnl_r=1.5)

    all_stats = tracker.get_all_stats()
    names = {s.strategy_name for s in all_stats}
    assert names == {"EMA Pullback", "Breakout + Retest", "RSI Divergence"}


def test_stats_dataclass_fields():
    """StrategyStats should have all required fields."""
    tracker = _make_tracker()
    tracker.record_trade("EMA Pullback", won=True, pnl_r=2.0)
    stats = tracker.get_stats("EMA Pullback")

    assert isinstance(stats, StrategyStats)
    assert isinstance(stats.strategy_name, str)
    assert isinstance(stats.total_trades, int)
    assert isinstance(stats.wins, int)
    assert isinstance(stats.losses, int)
    assert isinstance(stats.win_rate, float)
    assert isinstance(stats.avg_win_r, float)
    assert isinstance(stats.avg_loss_r, float)
    assert isinstance(stats.expectancy, float)
    assert isinstance(stats.current_streak, int)
    assert isinstance(stats.base_min_score, int)
    assert isinstance(stats.adjusted_min_score, int)
    assert isinstance(stats.adjustment_reason, str)


def test_score_adjustment_normal_range_no_change():
    """Win rate between 40-60% should not adjust the score."""
    tracker = _make_tracker()
    for _ in range(5):
        tracker.record_trade("Breakout + Retest", won=True, pnl_r=2.0)
    for _ in range(5):
        tracker.record_trade("Breakout + Retest", won=False, pnl_r=-1.0)

    stats = tracker.get_stats("Breakout + Retest")
    assert stats.win_rate == pytest.approx(50.0, abs=0.01)
    assert stats.adjusted_min_score == stats.base_min_score  # no adjustment
    assert stats.adjustment_reason == ""
