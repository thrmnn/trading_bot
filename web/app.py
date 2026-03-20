"""Web dashboard — FastAPI + Jinja2 + OpenAI-powered AI analysis.

Usage:
    python web/app.py                  # localhost:8080 (no auth)
    BASIC_AUTH_USER=admin BASIC_AUTH_PASS=secret python web/app.py  # with basic auth

Endpoints:
    GET /              — HTML dashboard (Jinja2, auto-refresh 30s)
    GET /api/status    — JSON status (equity, drawdown, bot state)
    GET /api/trades    — JSON list of all trades
    GET /api/analysis  — AI-powered portfolio analysis (requires OPENAI_API_KEY)
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.log import setup_logging

setup_logging()

import secrets
from datetime import datetime

from fastapi import FastAPI, Depends, Request, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

app = FastAPI(title="Trading Bot Dashboard")
templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"))

security = HTTPBasic(auto_error=False)

BASIC_USER = os.getenv("BASIC_AUTH_USER", "")
BASIC_PASS = os.getenv("BASIC_AUTH_PASS", "")


def _check_auth(credentials: HTTPBasicCredentials | None = Depends(security)):
    """Optional basic auth — only enforced if BASIC_AUTH_USER is set."""
    if not BASIC_USER:
        return  # No auth configured
    if credentials is None:
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Basic"})
    ok_user = secrets.compare_digest(credentials.username, BASIC_USER)
    ok_pass = secrets.compare_digest(credentials.password, BASIC_PASS)
    if not (ok_user and ok_pass):
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Basic"})


def _load_status() -> dict:
    """Load current bot status from JSON state files."""
    from dashboard import load_paper_trades, load_drawdown_state, load_config, compute_stats

    trades = load_paper_trades()
    state = load_drawdown_state()
    cfg = load_config()
    stats = compute_stats(trades)

    equity = state["current_equity"]
    peak = state["equity_peak"]
    dd_pct = (peak - equity) / peak * 100 if peak > 0 else 0

    from config import LIVE_EXECUTION_ENABLED, TESTNET_MODE
    if not LIVE_EXECUTION_ENABLED:
        mode = "dry_run"
    elif TESTNET_MODE:
        mode = "testnet"
    else:
        mode = "live"

    return {
        "equity": equity,
        "equity_peak": peak,
        "drawdown_pct": round(dd_pct, 2),
        "daily_pnl": state["daily_pnl"],
        "consecutive_losses": state["consecutive_losses"],
        "halted": state["halted_today"],
        "mode": mode,
        "open_trades": len(stats["open_trades"]),
        "closed_trades": len(stats["closed"]),
        "win_rate": round(stats["win_rate"], 1),
        "total_r": round(stats["total_r"], 2),
        "total_usd": round(stats["total_usd"], 2),
        "expectancy": round(stats["expectancy"], 3),
        "timestamp": datetime.now().isoformat(),
    }


def _load_trades() -> list[dict]:
    from dashboard import load_paper_trades
    return load_paper_trades()


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(_check_auth)])
async def dashboard(request: Request):
    status = _load_status()
    trades = _load_trades()
    open_trades = [t for t in trades if t.get("status") in ("open", "tp1_hit", "tp2_hit")]
    closed_trades = [t for t in trades if t.get("status") not in ("open", "tp1_hit", "tp2_hit")]
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "status": status,
        "open_trades": open_trades,
        "closed_trades": closed_trades[-10:][::-1],  # Last 10, most recent first
    })


@app.get("/api/status", dependencies=[Depends(_check_auth)])
async def api_status():
    return _load_status()


@app.get("/api/trades", dependencies=[Depends(_check_auth)])
async def api_trades():
    return _load_trades()


@app.get("/api/analysis", dependencies=[Depends(_check_auth)])
async def api_analysis():
    """AI-powered portfolio analysis using ChatGPT."""
    from dashboard import load_paper_trades, load_drawdown_state
    from bot.ai_analysis import analyze_portfolio

    trades = load_paper_trades()
    state = load_drawdown_state()
    analysis = analyze_portfolio(trades, state)
    return {"analysis": analysis, "timestamp": datetime.now().isoformat()}


if __name__ == "__main__":
    import uvicorn
    host = os.getenv("WEB_HOST", "127.0.0.1")
    port = int(os.getenv("WEB_PORT", "8080"))
    uvicorn.run(app, host=host, port=port)
