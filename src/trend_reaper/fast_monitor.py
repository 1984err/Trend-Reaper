from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .market_clients import _json_request, fetch_coingecko_markets_by_ids
from .notifications import send_telegram, telegram_settings
from .settings import require_coingecko_key
from .snapshot_store import load_latest_market_context
from .universe import match_markets, rank_research_signals
from .alert_rules import load_alert_rules, matches_alert_rule


SCHEMA = """
CREATE TABLE IF NOT EXISTS fast_setup_alerts (
    coin TEXT NOT NULL,
    strategy TEXT NOT NULL,
    alerted_at TEXT NOT NULL,
    signal_rank INTEGER NOT NULL,
    change_24h REAL NOT NULL,
    PRIMARY KEY (coin, strategy, alerted_at)
);
CREATE INDEX IF NOT EXISTS idx_fast_setup_coin_time ON fast_setup_alerts(coin, alerted_at);
"""


def _latest_known_ids(catalog_database: str | Path) -> list[str]:
    with closing(sqlite3.connect(catalog_database)) as connection:
        row = connection.execute("SELECT MAX(id) FROM snapshot_runs WHERE matched_count>0").fetchone()
        if not row or row[0] is None:
            return []
        return [item[0] for item in connection.execute(
            "SELECT DISTINCT cg_id FROM extremes WHERE run_id=? ORDER BY cg_id", (row[0],)
        )]


def _primary_hyperliquid_markets() -> list[dict]:
    payload = _json_request("https://api.hyperliquid.xyz/info", body={"type":"metaAndAssetCtxs"}, max_attempts=3)
    if not isinstance(payload,list) or len(payload)!=2:
        raise RuntimeError("Hyperliquid primary market response was invalid.")
    meta,contexts=payload
    output=[]
    for asset,context in zip(meta.get("universe",[]),contexts,strict=False):
        if asset.get("isDelisted"): continue
        coin=asset["name"]
        output.append({"coin":coin,"dex":"","symbol":coin,"max_leverage":asset.get("maxLeverage"),
                       "mark_price":context.get("markPx"),"mid_price":context.get("midPx"),
                       "previous_day_price":context.get("prevDayPx"),"day_notional_volume":context.get("dayNtlVlm"),
                       "open_interest":context.get("openInterest"),"funding":context.get("funding"),"premium":context.get("premium")})
    return output


def run_fast_monitor(
    database: str | Path = "data/fast-monitor/fast_alerts.db",
    catalog_database: str | Path = "data/collector/extremes.db",
    *, cooldown_hours: int = 24,
) -> dict:
    """Evaluate current broad extremes against each saved rule's exact filters."""
    now=datetime.now(timezone.utc)
    cg_ids=_latest_known_ids(catalog_database)
    coingecko=fetch_coingecko_markets_by_ids(require_coingecko_key(),cg_ids)
    hyperliquid=_primary_hyperliquid_markets()
    ranked=rank_research_signals(match_markets(coingecko,hyperliquid),limit=50)
    rules = load_alert_rules()
    market_context = load_latest_market_context(catalog_database) or {}
    btc_context = market_context.get("btc") or {}
    candidates_by_rule = [
        (rule, item) for rule in rules for item in ranked
        if matches_alert_rule(item, rule, btc_context)
    ]
    database=Path(database);database.parent.mkdir(parents=True,exist_ok=True)
    new=[]
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(SCHEMA)
        cutoff=(now-timedelta(hours=cooldown_hours)).isoformat()
        for rule, item in candidates_by_rule:
            alert_key = f"rule:{rule.get('id', rule.get('strategy', 'custom'))}"
            seen=connection.execute(
                "SELECT 1 FROM fast_setup_alerts WHERE coin=? AND strategy=? AND alerted_at>=? LIMIT 1",
                (item["coin"],alert_key,cutoff),
            ).fetchone()
            if not seen:new.append((rule,item,alert_key))
        sent=0
        # Saved rules are the complete authority for fast alerts. A legacy
        # environment whitelist must never block a rule created in the UI.
        sendable=new
        if sendable and telegram_settings():
            detected_local=now.astimezone().strftime("%Y-%m-%d %H:%M %Z")
            lines=["TREND REAPER — SAVED ALERT RULE MATCH",f"Detected: {detected_local}"]
            for rule,item,_ in sendable[:20]:
                mark=float(item.get("hl_mark_price") or item.get("hl_mid_price") or 0)
                direction="LONG" if int(rule.get("direction",-1))==1 else "SHORT"
                lines.append(f"{rule.get('name','Saved rule')} | {item['coin']} | {direction} | price ${mark:,.8g} | rank {item['extreme_rank']} | 24h {item['change_24h']:+.1f}% | CG vol ${float(item['total_volume']):,.0f} | HL vol ${float(item['hl_day_notional_volume']):,.0f}")
            if send_telegram("\n".join(lines)):
                sent=len(sendable[:20])
                connection.executemany(
                    "INSERT INTO fast_setup_alerts(coin,strategy,alerted_at,signal_rank,change_24h) VALUES (?,?,?,?,?)",
                    [(item["coin"],key,now.isoformat(),item["extreme_rank"],item["change_24h"]) for _,item,key in sendable[:20]],
                )
        connection.execute("DELETE FROM fast_setup_alerts WHERE alerted_at<?",((now-timedelta(days=7)).isoformat(),))
        connection.commit()
    return {"knownUniverse":len(cg_ids),"matched":len({item['coin'] for item in ranked}),"rules":len(rules),"qualified":len(candidates_by_rule),"new":len(new),"alertsSent":sent}
