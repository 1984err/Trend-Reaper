from __future__ import annotations

import json
import os
import sqlite3
import urllib.parse
import urllib.request
import urllib.error
from contextlib import closing
from pathlib import Path

from .settings import load_local_env


def telegram_settings() -> tuple[str, str] | None:
    load_local_env()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    return (token, chat_id) if token and chat_id else None


def telegram_strategy_filter() -> set[str] | None:
    load_local_env()
    raw = os.getenv("TELEGRAM_ALERT_STRATEGIES", "").strip()
    return {item.strip() for item in raw.split(",") if item.strip()} or None


def send_telegram(text: str, *, token: str | None = None, chat_id: str | None = None) -> bool:
    if token is None or chat_id is None:
        settings = telegram_settings()
        if settings is None:
            return False
        token, chat_id = settings
    body = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"}).encode()
    request = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.load(response)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        # Telegram bot tokens are part of the request URL. Never allow urllib's
        # exception text (which contains that URL) into logs or tracebacks.
        raise RuntimeError(f"Telegram request failed ({type(exc).__name__})") from None
    return bool(payload.get("ok"))


def notify_run_events(database: str | Path, run_id: int) -> dict[str, int | bool]:
    if telegram_settings() is None:
        return {"configured": False, "sent": 0}
    with closing(sqlite3.connect(database)) as connection:
        signals = connection.execute(
            """SELECT strategy,coin,direction,signal_rank,signal_change_24h
               FROM paper_trades WHERE signal_run_id=? ORDER BY coin,strategy""", (run_id,)
        ).fetchall()
        closed = connection.execute(
            """SELECT strategy,coin,direction,exit_reason,pnl,return_pct
               FROM paper_trades WHERE exit_run_id=? ORDER BY coin,strategy""", (run_id,)
        ).fetchall()
    allowed = telegram_strategy_filter()
    if allowed is not None:
        signals = [row for row in signals if row[0] in allowed]
        closed = [row for row in closed if row[0] in allowed]
    load_local_env()
    if os.getenv("TELEGRAM_HOURLY_SETUP_ALERTS", "true").strip().lower() in {"0", "false", "no"}:
        signals = []
    if os.getenv("TELEGRAM_TRADE_CLOSURE_ALERTS", "true").strip().lower() in {"0", "false", "no"}:
        closed = []
    messages: list[str] = []
    if signals:
        lines = ["TREND REAPER — NEW PAPER SETUPS"]
        for strategy, coin, direction, rank, change in signals[:30]:
            lines.append(f"{coin} | {'LONG' if direction == 1 else 'SHORT'} | {strategy.replace('_', ' ')} | rank {rank} | 24h {change:+.1f}%")
        if len(signals) > 30:
            lines.append(f"+ {len(signals)-30} more setups in the dashboard")
        messages.append("\n".join(lines))
    if closed:
        lines = ["TREND REAPER — PAPER TRADES CLOSED"]
        for strategy, coin, direction, reason, pnl, result in closed[:30]:
            lines.append(f"{coin} | {'LONG' if direction == 1 else 'SHORT'} | {reason} | {result*100:+.2f}% | ${pnl:+.2f}")
        if len(closed) > 30:
            lines.append(f"+ {len(closed)-30} more closures in the dashboard")
        messages.append("\n".join(lines))
    sent = sum(1 for message in messages if send_telegram(message))
    return {"configured": True, "sent": sent}
