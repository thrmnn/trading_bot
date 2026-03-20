"""AI-assisted trade analysis via OpenAI ChatGPT API.

Provides portfolio summaries, trade reviews, and market commentary
using GPT-4o-mini for cost efficiency.
"""

from __future__ import annotations

import json
import os
from datetime import datetime

from bot.log import get_logger

logger = get_logger(__name__)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
MODEL = "gpt-4o-mini"


def _get_client():
    """Lazy-init OpenAI client. Returns None if key not configured."""
    if not OPENAI_API_KEY:
        return None
    try:
        from openai import OpenAI
        return OpenAI(api_key=OPENAI_API_KEY)
    except Exception as e:
        logger.error("Failed to init OpenAI client: %s", e)
        return None


def analyze_portfolio(trades: list[dict], drawdown_state: dict) -> str:
    """Generate an AI analysis of current portfolio state.

    Args:
        trades: List of trade dicts (from paper_trades.json).
        drawdown_state: Drawdown state dict (equity, peak, etc.).

    Returns:
        Analysis text string, or error message if API unavailable.
    """
    client = _get_client()
    if client is None:
        return "AI analysis unavailable — set OPENAI_API_KEY in .env to enable."

    open_trades = [t for t in trades if t.get("status") in ("open", "tp1_hit", "tp2_hit")]
    closed_trades = [t for t in trades if t.get("status") not in ("open", "tp1_hit", "tp2_hit")]

    winners = [t for t in closed_trades if t.get("pnl_r", 0) > 0]
    losers = [t for t in closed_trades if t.get("pnl_r", 0) <= 0]
    total_r = sum(t.get("pnl_r", 0) for t in closed_trades)

    portfolio_summary = {
        "equity": drawdown_state.get("current_equity", 7500),
        "equity_peak": drawdown_state.get("equity_peak", 7500),
        "drawdown_pct": round(
            (drawdown_state.get("equity_peak", 7500) - drawdown_state.get("current_equity", 7500))
            / max(drawdown_state.get("equity_peak", 7500), 1) * 100, 1
        ),
        "open_trades": len(open_trades),
        "closed_trades": len(closed_trades),
        "winners": len(winners),
        "losers": len(losers),
        "total_r": round(total_r, 2),
        "consecutive_losses": drawdown_state.get("consecutive_losses", 0),
        "halted": drawdown_state.get("halted_today", False),
    }

    # Include last 5 closed trades for context
    recent = closed_trades[-5:] if closed_trades else []
    recent_summary = [
        {
            "symbol": t.get("symbol"),
            "direction": t.get("direction"),
            "strategy": t.get("strategy"),
            "pnl_r": t.get("pnl_r", 0),
            "status": t.get("status"),
        }
        for t in recent
    ]

    # Include open trades
    open_summary = [
        {
            "symbol": t.get("symbol"),
            "direction": t.get("direction"),
            "strategy": t.get("strategy"),
            "entry": t.get("entry"),
            "stop_loss": t.get("stop_loss"),
            "score": t.get("score"),
        }
        for t in open_trades
    ]

    prompt = f"""You are a trading performance analyst. Analyze this portfolio snapshot and give actionable insights.

Portfolio State:
{json.dumps(portfolio_summary, indent=2)}

Open Positions:
{json.dumps(open_summary, indent=2) if open_summary else "None"}

Recent Closed Trades:
{json.dumps(recent_summary, indent=2) if recent_summary else "None"}

Provide a brief analysis (3-5 bullet points) covering:
1. Overall performance assessment
2. Risk state (drawdown, consecutive losses, position sizing)
3. Strategy mix observations
4. One concrete recommendation

Keep it under 200 words. Be direct and specific. Use plain text, no markdown headers."""

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=300,
            temperature=0.3,
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error("OpenAI API error: %s", e)
        return f"AI analysis failed: {e}"


def analyze_trade(trade: dict) -> str:
    """Generate AI analysis for a single trade."""
    client = _get_client()
    if client is None:
        return "AI analysis unavailable — set OPENAI_API_KEY in .env to enable."

    prompt = f"""Briefly analyze this trade setup (2-3 sentences):

Symbol: {trade.get('symbol')}
Direction: {trade.get('direction')}
Strategy: {trade.get('strategy')}
Entry: ${trade.get('entry', 0):,.2f}
Stop Loss: ${trade.get('stop_loss', 0):,.2f}
TP1/TP2/TP3: ${trade.get('tp1', 0):,.2f} / ${trade.get('tp2', 0):,.2f} / ${trade.get('tp3', 0):,.2f}
Score: {trade.get('score')}/100
Status: {trade.get('status')}
P&L: {trade.get('pnl_r', 0):+.2f}R (${trade.get('pnl_usd', 0):+.0f})
Reasoning: {trade.get('reasoning', 'N/A')}

Comment on the R:R ratio, setup quality, and outcome if closed."""

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=150,
            temperature=0.3,
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error("OpenAI API error: %s", e)
        return f"AI analysis failed: {e}"
