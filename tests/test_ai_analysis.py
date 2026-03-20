"""Tests for bot/ai_analysis.py — ChatGPT-powered trade analysis."""
import pytest
from unittest.mock import patch, MagicMock
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from bot.ai_analysis import analyze_portfolio, analyze_trade


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

MOCK_DRAWDOWN_STATE = {
    "current_equity": 7500,
    "equity_peak": 7500,
    "consecutive_losses": 0,
    "halted_today": False,
    "daily_pnl": 0.0,
}

MOCK_TRADES = [
    {
        "symbol": "BTC/USDT",
        "direction": "long",
        "strategy": "ema_crossover",
        "entry": 65000.0,
        "stop_loss": 63000.0,
        "tp1": 66000.0,
        "tp2": 67500.0,
        "tp3": 70000.0,
        "score": 78,
        "status": "closed_tp1",
        "pnl_r": 1.5,
        "pnl_usd": 150.0,
        "reasoning": "Strong breakout above resistance",
    },
    {
        "symbol": "ETH/USDT",
        "direction": "long",
        "strategy": "rsi_divergence",
        "entry": 3400.0,
        "stop_loss": 3300.0,
        "tp1": 3500.0,
        "tp2": 3600.0,
        "tp3": 3800.0,
        "score": 72,
        "status": "open",
        "pnl_r": 0,
        "pnl_usd": 0,
        "reasoning": "RSI divergence on 4h",
    },
]

MOCK_SINGLE_TRADE = {
    "symbol": "SOL/USDT",
    "direction": "long",
    "strategy": "breakout",
    "entry": 180.0,
    "stop_loss": 170.0,
    "tp1": 190.0,
    "tp2": 200.0,
    "tp3": 220.0,
    "score": 85,
    "status": "open",
    "pnl_r": 0.0,
    "pnl_usd": 0,
    "reasoning": "Volume breakout above daily resistance",
}


@pytest.fixture
def mock_openai():
    """Mock the OpenAI client for analyze_portfolio / analyze_trade."""
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "Test analysis: Portfolio looks healthy."
    mock_client.chat.completions.create.return_value = mock_response

    with patch('bot.ai_analysis.OPENAI_API_KEY', 'sk-test-key'), \
         patch('bot.ai_analysis._get_client', return_value=mock_client):
        yield mock_client


# ---------------------------------------------------------------------------
# Tests — analyze_portfolio
# ---------------------------------------------------------------------------


def test_analyze_portfolio_no_api_key():
    """With OPENAI_API_KEY='' (default), returns the 'unavailable' message."""
    with patch('bot.ai_analysis.OPENAI_API_KEY', ''):
        result = analyze_portfolio(MOCK_TRADES, MOCK_DRAWDOWN_STATE)
    assert "unavailable" in result.lower()


def test_analyze_portfolio_with_mock_openai(mock_openai):
    """Mock the OpenAI client, return a fake completion. Verify the response is the mock text."""
    result = analyze_portfolio(MOCK_TRADES, MOCK_DRAWDOWN_STATE)
    assert result == "Test analysis: Portfolio looks healthy."
    # Verify the client was called
    mock_openai.chat.completions.create.assert_called_once()
    call_kwargs = mock_openai.chat.completions.create.call_args
    assert call_kwargs.kwargs["model"] == "gpt-4o-mini"


def test_analyze_portfolio_api_error(mock_openai):
    """Mock OpenAI client to raise an exception. Verify graceful error message returned."""
    mock_openai.chat.completions.create.side_effect = Exception("API rate limit exceeded")
    result = analyze_portfolio(MOCK_TRADES, MOCK_DRAWDOWN_STATE)
    assert "failed" in result.lower() or "error" in result.lower()
    assert "API rate limit exceeded" in result


def test_analyze_portfolio_empty_trades():
    """Pass empty trades list and default drawdown state. Should not crash."""
    with patch('bot.ai_analysis.OPENAI_API_KEY', ''):
        result = analyze_portfolio([], MOCK_DRAWDOWN_STATE)
    assert isinstance(result, str)
    assert len(result) > 0


# ---------------------------------------------------------------------------
# Tests — analyze_trade
# ---------------------------------------------------------------------------


def test_analyze_trade_no_api_key():
    """With OPENAI_API_KEY='' (default), returns the 'unavailable' message."""
    with patch('bot.ai_analysis.OPENAI_API_KEY', ''):
        result = analyze_trade(MOCK_SINGLE_TRADE)
    assert "unavailable" in result.lower()


def test_analyze_trade_with_mock(mock_openai):
    """Mock OpenAI, verify response."""
    result = analyze_trade(MOCK_SINGLE_TRADE)
    assert result == "Test analysis: Portfolio looks healthy."
    mock_openai.chat.completions.create.assert_called_once()
    call_kwargs = mock_openai.chat.completions.create.call_args
    assert call_kwargs.kwargs["model"] == "gpt-4o-mini"
    assert call_kwargs.kwargs["max_tokens"] == 150
