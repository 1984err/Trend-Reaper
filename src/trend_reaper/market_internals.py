from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median, pstdev
from typing import Any

from .universe import normalized_symbol


SCHEMA = """
CREATE TABLE IF NOT EXISTS internals_runs (
 id INTEGER PRIMARY KEY, legacy_run_id INTEGER, captured_at TEXT NOT NULL,
 coingecko_count INTEGER NOT NULL, universe_count INTEGER NOT NULL,
 binance_count INTEGER NOT NULL, hyperliquid_count INTEGER NOT NULL,
 cg_source_at TEXT, binance_source_at TEXT, hl_source_at TEXT,
 calculation_version TEXT
);
CREATE TABLE IF NOT EXISTS internals_assets (
 run_id INTEGER NOT NULL, captured_at TEXT NOT NULL, universe_rank INTEGER NOT NULL,
 cg_id TEXT NOT NULL, symbol TEXT NOT NULL, name TEXT NOT NULL,
 market_cap_rank INTEGER, price REAL, change_1h REAL, change_24h REAL, change_7d REAL,
 market_cap REAL, cg_volume REAL, binance_symbol TEXT, binance_price REAL,
 binance_quote_volume REAL, binance_trades REAL, hl_coin TEXT, hl_price REAL,
 hl_volume REAL, hl_open_interest REAL, hl_funding REAL, hl_premium REAL,
 PRIMARY KEY(run_id,cg_id)
);
CREATE INDEX IF NOT EXISTS idx_internals_asset_history ON internals_assets(cg_id,run_id);
CREATE TABLE IF NOT EXISTS market_feature_snapshots (
 run_id INTEGER PRIMARY KEY, captured_at TEXT NOT NULL, raw_json TEXT NOT NULL,
 lineage_json TEXT, calculation_version TEXT
);
"""

CALCULATION_VERSION = "market-internals-v2"

STABLE_SYMBOLS = {"usdt","usdc","dai","usde","usds","fdusd","tusd","usdd","frax","pyusd","gusd","lusd","susd","usdp","eurs","eurt","xaut","paxg"}
STABLE_IDS = {"tether","usd-coin","dai","ethena-usde","usds","first-digital-usd","true-usd","usdd","frax","paypal-usd","gemini-dollar","liquity-usd","pax-dollar","stasis-eurs","tether-gold","pax-gold"}
EXCLUDED_NAME_PARTS = ("wrapped ","bridged ","staked ","restaked ","tokenized ","treasury", "bond", "private credit", "gold")


def _number(value: Any) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def risk_sensitive_top(coingecko: list[dict[str, Any]], limit: int = 200) -> list[dict[str, Any]]:
    selected = []
    for item in sorted(coingecko, key=lambda x: x.get("market_cap_rank") or 10**9):
        coin_id = str(item.get("id", "")).lower()
        symbol = str(item.get("symbol", "")).lower()
        name = str(item.get("name", "")).lower()
        if coin_id in STABLE_IDS or symbol in STABLE_SYMBOLS or any(part in name for part in EXCLUDED_NAME_PARTS):
            continue
        if not item.get("market_cap_rank") or not item.get("current_price"):
            continue
        selected.append(item)
        if len(selected) == limit:
            break
    return selected


def _pct(values: list[float], predicate=lambda value: value > 0) -> float | None:
    return 100 * sum(predicate(value) for value in values) / len(values) if values else None


def _med(values: list[float]) -> float | None:
    return median(values) if values else None


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    migrations={
        "internals_runs":{"cg_source_at":"TEXT","binance_source_at":"TEXT","hl_source_at":"TEXT","calculation_version":"TEXT"},
        "market_feature_snapshots":{"lineage_json":"TEXT","calculation_version":"TEXT"},
    }
    for table, additions in migrations.items():
        columns={row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        for name, kind in additions.items():
            if name not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def _iso_from_milliseconds(value: Any) -> str | None:
    number=_number(value)
    return datetime.fromtimestamp(number/1000,tz=timezone.utc).isoformat() if number is not None else None


def _latest_iso(values: list[Any]) -> str | None:
    parsed=[]
    for value in values:
        if not value:
            continue
        try:
            parsed.append(datetime.fromisoformat(str(value).replace("Z","+00:00")).astimezone(timezone.utc))
        except ValueError:
            continue
    return max(parsed).isoformat() if parsed else None


def save_market_internals(
    path: str | Path, *, legacy_run_id: int, coingecko: list[dict[str, Any]],
    binance: list[dict[str, Any]], hyperliquid: list[dict[str, Any]],
    captured_at: datetime | None = None,
) -> dict[str, Any]:
    captured = (captured_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    universe = risk_sensitive_top(coingecko)
    bn_map = {str(item.get("symbol")): item for item in binance}
    hl_map = {}
    for item in hyperliquid:
        symbol, _ = normalized_symbol(str(item.get("symbol", "")))
        hl_map.setdefault(symbol, item)

    database = Path(path); database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database); connection.row_factory = sqlite3.Row
    _ensure_schema(connection)
    history_rows = connection.execute(
        "SELECT a.* FROM internals_assets a JOIN (SELECT id FROM internals_runs ORDER BY id DESC LIMIT 672) r ON r.id=a.run_id ORDER BY a.run_id"
    ).fetchall()
    history: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in history_rows:
        history[row["cg_id"]].append(row)
    previous = {coin_id: rows[-1] for coin_id, rows in history.items() if rows}

    rows, records = [], []
    for universe_rank, cg in enumerate(universe, 1):
        symbol = str(cg.get("symbol", "")).upper()
        bn_symbol = f"{symbol}USDT"
        bn = bn_map.get(bn_symbol)
        hl = hl_map.get(symbol)
        record = {
            "universeRank": universe_rank, "cgId": cg["id"], "symbol": symbol, "name": cg.get("name") or symbol,
            "marketCapRank": cg.get("market_cap_rank"), "price": _number(cg.get("current_price")),
            "change1h": _number(cg.get("price_change_percentage_1h_in_currency")),
            "change24h": _number(cg.get("price_change_percentage_24h_in_currency")),
            "change7d": _number(cg.get("price_change_percentage_7d_in_currency")),
            "marketCap": _number(cg.get("market_cap")), "cgVolume": _number(cg.get("total_volume")),
            "binanceSymbol": bn_symbol if bn else None, "binancePrice": _number((bn or {}).get("lastPrice")),
            "binanceQuoteVolume": _number((bn or {}).get("quoteVolume")), "binanceTrades": _number((bn or {}).get("count")),
            "hlCoin": (hl or {}).get("coin"), "hlPrice": _number((hl or {}).get("mark_price")),
            "hlVolume": _number((hl or {}).get("day_notional_volume")), "hlOpenInterest": _number((hl or {}).get("open_interest")),
            "hlFunding": _number((hl or {}).get("funding")), "hlPremium": _number((hl or {}).get("premium")),
        }
        records.append(record)
        rows.append((captured, universe_rank, record["cgId"], symbol, record["name"], record["marketCapRank"], record["price"], record["change1h"], record["change24h"], record["change7d"], record["marketCap"], record["cgVolume"], record["binanceSymbol"], record["binancePrice"], record["binanceQuoteVolume"], record["binanceTrades"], record["hlCoin"], record["hlPrice"], record["hlVolume"], record["hlOpenInterest"], record["hlFunding"], record["hlPremium"]))

    cg_source_at=_latest_iso([item.get("last_updated") for item in coingecko])
    binance_times=[value for item in binance if (value:=_iso_from_milliseconds(item.get("closeTime"))) is not None]
    binance_source_at=max(binance_times) if binance_times else None
    cursor = connection.execute("INSERT INTO internals_runs(legacy_run_id,captured_at,coingecko_count,universe_count,binance_count,hyperliquid_count,cg_source_at,binance_source_at,hl_source_at,calculation_version) VALUES(?,?,?,?,?,?,?,?,?,?)", (legacy_run_id,captured,len(coingecko),len(records),sum(x["binanceSymbol"] is not None for x in records),sum(x["hlCoin"] is not None for x in records),cg_source_at,binance_source_at,None,CALCULATION_VERSION))
    run_id = int(cursor.lastrowid)
    connection.executemany("INSERT INTO internals_assets VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [(run_id,*row) for row in rows])

    changes = {key: [x[key] for x in records if x[key] is not None] for key in ("change1h","change24h","change7d")}
    top50 = [x["change24h"] for x in records if x["universeRank"] <= 50 and x["change24h"] is not None]
    mid = [x["change24h"] for x in records if x["universeRank"] > 50 and x["change24h"] is not None]
    cg_flags=[]; bn_flags=[]; hl_flags=[]; oi_changes=[]; migrations={"loserToWinner":0,"winnerToLoser":0,"comparable":0}
    for x in records:
        past = history.get(x["cgId"], [])
        for field, target in (("cg_volume",cg_flags),("binance_quote_volume",bn_flags),("hl_volume",hl_flags)):
            current = x[{"cg_volume":"cgVolume","binance_quote_volume":"binanceQuoteVolume","hl_volume":"hlVolume"}[field]]
            baseline = [_number(row[field]) for row in past[-96:]]; baseline=[v for v in baseline if v is not None and v>0]
            if current is not None and len(baseline)>=96: target.append(current > median(baseline))
        prior = previous.get(x["cgId"])
        if prior and x["change24h"] is not None and prior["change_24h"] is not None:
            migrations["comparable"] += 1
            migrations["loserToWinner"] += prior["change_24h"] < 0 < x["change24h"]
            migrations["winnerToLoser"] += prior["change_24h"] > 0 > x["change24h"]
        if prior and x["hlOpenInterest"] is not None and prior["hl_open_interest"] and prior["hl_open_interest"] > 0:
            oi_changes.append(x["hlOpenInterest"] / prior["hl_open_interest"] - 1)
    absolute = [abs(v) for v in changes["change24h"]]
    cap_eligible=[x for x in records if x["marketCap"] is not None and x["change24h"] is not None]
    volume_eligible=[x for x in records if x["cgVolume"] is not None and x["change24h"] is not None]
    cap_total=sum(x["marketCap"] for x in cap_eligible); volume_total=sum(x["cgVolume"] for x in volume_eligible)
    cap_positive=sum(x["marketCap"] for x in cap_eligible if x["change24h"]>0)
    volume_positive=sum(x["cgVolume"] for x in volume_eligible if x["change24h"]>0)
    cap_sorted=sorted(cap_eligible,key=lambda x:x["marketCap"],reverse=True)
    largest_cap=cap_sorted[0] if cap_sorted else None
    weighted_breadth=100*cap_positive/cap_total if cap_total else None
    leave_largest_total=cap_total-(largest_cap["marketCap"] if largest_cap else 0)
    leave_largest_positive=cap_positive-(largest_cap["marketCap"] if largest_cap and largest_cap["change24h"]>0 else 0)
    leave_largest_breadth=100*leave_largest_positive/leave_largest_total if leave_largest_total else None
    raw_breadth_now=_pct(changes["change24h"])
    raw_positive=raw_breadth_now is not None and raw_breadth_now>=50
    original_agreement=None if weighted_breadth is None else (weighted_breadth>=50)==raw_positive
    leave_agreement=None if leave_largest_breadth is None else (leave_largest_breadth>=50)==raw_positive
    source_volume_breadths=[_pct(flags,lambda x:x) for flags in (cg_flags,bn_flags,hl_flags) if flags]
    prior_feature_rows=connection.execute("SELECT captured_at,raw_json FROM market_feature_snapshots ORDER BY run_id DESC LIMIT 48").fetchall()
    captured_time=datetime.fromisoformat(captured)
    six_hour_row=next((row for row in prior_feature_rows if 5.5<=(captured_time-datetime.fromisoformat(row[0])).total_seconds()/3600<=6.5),None)
    six_hour_prior=json.loads(six_hour_row[1]) if six_hour_row else None
    current_breadth=_pct(changes["change24h"])
    volume_consensus=sum(source_volume_breadths)/len(source_volume_breadths) if source_volume_breadths else None
    features = {
        "breadth1h":_pct(changes["change1h"]),"breadth24h":_pct(changes["change24h"]),"breadth7d":_pct(changes["change7d"]),
        "median1h":_med(changes["change1h"]),"median24h":_med(changes["change24h"]),"median7d":_med(changes["change7d"]),
        "dispersion24h":pstdev(changes["change24h"]) if len(changes["change24h"])>1 else None,
        "top50Breadth24h":_pct(top50),"midCapBreadth24h":_pct(mid),"largeMidDivergence":(_pct(top50) or 0)-(_pct(mid) or 0),
        "moveConcentrationTop10":sum(sorted(absolute,reverse=True)[:10])/sum(absolute) if sum(absolute)>0 else None,
        "marketCapWeightedBreadth24h":weighted_breadth,"volumeWeightedBreadth24h":100*volume_positive/volume_total if volume_total else None,
        "marketCapLargestWeightShare":100*largest_cap["marketCap"]/cap_total if largest_cap and cap_total else None,
        "marketCapTopFiveWeightShare":100*sum(x["marketCap"] for x in cap_sorted[:5])/cap_total if cap_total else None,
        "marketCapLargestConstituent":largest_cap["symbol"] if largest_cap else None,
        "marketCapBreadthLeaveLargestOut":leave_largest_breadth,
        "marketCapBreadthLeaveLargestImpact":abs(weighted_breadth-leave_largest_breadth) if weighted_breadth is not None and leave_largest_breadth is not None else None,
        "marketCapBreadthAgreementFlip":original_agreement!=leave_agreement if original_agreement is not None and leave_agreement is not None else None,
        "breadthAcceleration6h":current_breadth-six_hour_prior["breadth24h"] if six_hour_prior and six_hour_prior.get("breadth24h") is not None and current_breadth is not None else None,
        "cgVolumeBreadth":_pct(cg_flags,lambda x:x),"binanceVolumeBreadth":_pct(bn_flags,lambda x:x),"hlVolumeBreadth":_pct(hl_flags,lambda x:x),
        "oiIncreasingBreadth":_pct(oi_changes),"medianOiChange":_med(oi_changes),
        "medianFunding":_med([x["hlFunding"] for x in records if x["hlFunding"] is not None]),
        "positiveFundingShare":_pct([x["hlFunding"] for x in records if x["hlFunding"] is not None]),
        "medianPremium":_med([x["hlPremium"] for x in records if x["hlPremium"] is not None]),
        "loserToWinnerShare":100*migrations["loserToWinner"]/migrations["comparable"] if migrations["comparable"] else None,
        "winnerToLoserShare":100*migrations["winnerToLoser"]/migrations["comparable"] if migrations["comparable"] else None,
        "priceVolumeDivergence":current_breadth-volume_consensus if current_breadth is not None and volume_consensus is not None else None,
        "universeCount":len(records),"binanceCoverage":100*sum(x["binanceSymbol"] is not None for x in records)/len(records),
        "hyperliquidCoverage":100*sum(x["hlCoin"] is not None for x in records)/len(records),
        "btcPrice":next((x["price"] for x in records if x["cgId"]=="bitcoin"),None),
    }
    lineage={
        "calculationVersion":CALCULATION_VERSION,
        "universe":{"definition":"point_in_time_risk_sensitive_top_200","members":len(records),"membershipArchived":True},
        "sources":{
            "coingecko":{"observedAt":captured,"sourceAt":cg_source_at,"matched":len(records)},
            "binance":{"observedAt":captured,"sourceAt":binance_source_at,"matched":sum(x["binanceSymbol"] is not None for x in records)},
            "hyperliquid":{"observedAt":captured,"sourceAt":None,"timestampPolicy":"provider_does_not_supply_snapshot_time","matched":sum(x["hlCoin"] is not None for x in records)},
        },
        "denominators":{
            "marketCapWeightedBreadth24h":len(cap_eligible),"volumeWeightedBreadth24h":len(volume_eligible),
            "cgVolumeBreadth":len(cg_flags),"binanceVolumeBreadth":len(bn_flags),"hlVolumeBreadth":len(hl_flags),
        },
        "missingPolicy":"Missing price change or weight is excluded. A source with no eligible relative-volume observations remains null and is never converted to zero.",
    }
    connection.execute("INSERT INTO market_feature_snapshots(run_id,captured_at,raw_json,lineage_json,calculation_version) VALUES(?,?,?,?,?)",(run_id,captured,json.dumps(features,separators=(",",":"),allow_nan=False),json.dumps(lineage,separators=(",",":"),allow_nan=False),CALCULATION_VERSION))
    connection.commit(); connection.close()
    from .metric_integrity import audit_metric_history
    integrity=audit_metric_history(database)
    return {"runId":run_id,"capturedAt":captured,"features":features,"assets":records,"integrity":integrity}


def load_feature_history(path: str | Path, limit: int = 20_000) -> list[dict[str, Any]]:
    connection=sqlite3.connect(path)
    _ensure_schema(connection)
    rows=connection.execute("SELECT run_id,captured_at,raw_json,lineage_json,calculation_version FROM market_feature_snapshots ORDER BY run_id DESC LIMIT ?",(limit,)).fetchall()[::-1]
    connection.close()
    return [{"runId":row[0],"capturedAt":row[1],**json.loads(row[2]),"lineage":json.loads(row[3]) if row[3] else None,"calculationVersion":row[4] or "market-internals-v1"} for row in rows]
