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
 calculation_version TEXT, source_status_json TEXT
);
CREATE TABLE IF NOT EXISTS internals_assets (
 run_id INTEGER NOT NULL, captured_at TEXT NOT NULL, universe_rank INTEGER NOT NULL,
 cg_id TEXT NOT NULL, symbol TEXT NOT NULL, name TEXT NOT NULL,
 market_cap_rank INTEGER, price REAL, change_1h REAL, change_24h REAL, change_7d REAL,
 market_cap REAL, cg_volume REAL, binance_symbol TEXT, binance_price REAL,
 binance_quote_volume REAL, binance_trades REAL, hl_coin TEXT, hl_price REAL,
 hl_volume REAL, hl_open_interest REAL, hl_funding REAL, hl_premium REAL,
 cg_high_24h REAL, cg_low_24h REAL, cg_price_change_24h REAL,
 cg_market_cap_change_24h REAL, cg_market_cap_change_pct_24h REAL,
 binance_price_change_pct REAL, binance_weighted_avg_price REAL,
 binance_open_price REAL, binance_high_price REAL, binance_low_price REAL,
 binance_base_volume REAL, binance_bid_price REAL, binance_ask_price REAL,
 hl_mid_price REAL, hl_previous_day_price REAL, hl_max_leverage REAL,
 source_payload_json TEXT NOT NULL DEFAULT '{}',
 PRIMARY KEY(run_id,cg_id)
);
CREATE INDEX IF NOT EXISTS idx_internals_asset_history ON internals_assets(cg_id,run_id);
CREATE TABLE IF NOT EXISTS market_feature_snapshots (
 run_id INTEGER PRIMARY KEY, captured_at TEXT NOT NULL, raw_json TEXT NOT NULL,
 lineage_json TEXT, calculation_version TEXT
);
CREATE TABLE IF NOT EXISTS source_field_coverage (
 run_id INTEGER NOT NULL, source TEXT NOT NULL, field_name TEXT NOT NULL,
 storage_key TEXT NOT NULL, research_role TEXT NOT NULL, description TEXT NOT NULL,
 available_count INTEGER NOT NULL, universe_count INTEGER NOT NULL,
 coverage_pct REAL NOT NULL, PRIMARY KEY(run_id,source,field_name)
);
CREATE INDEX IF NOT EXISTS idx_source_field_coverage_run ON source_field_coverage(run_id,source);
CREATE TABLE IF NOT EXISTS universe_derivation_contracts (
 contract_version TEXT PRIMARY KEY, created_at TEXT NOT NULL,
 source_population TEXT NOT NULL, gate_order_json TEXT NOT NULL,
 maximum_market_cap_rank INTEGER NOT NULL, minimum_24h_volume_usd REAL NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','archived'))
);
CREATE TABLE IF NOT EXISTS universe_derivation_runs (
 run_id INTEGER PRIMARY KEY, contract_version TEXT NOT NULL,
 captured_at TEXT NOT NULL, received_rows INTEGER NOT NULL,
 top_300_rows INTEGER NOT NULL, eligible_rows INTEGER NOT NULL,
 excluded_rows INTEGER NOT NULL, exclusion_counts_json TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status='complete')
);
CREATE TABLE IF NOT EXISTS universe_derivation_rows (
 run_id INTEGER NOT NULL, source_position INTEGER NOT NULL,
 cg_id TEXT, symbol TEXT, name TEXT, provider_market_cap_rank INTEGER,
 current_price REAL, volume_24h_usd REAL,
 has_market_cap_rank INTEGER NOT NULL CHECK(has_market_cap_rank IN (0,1)),
 passes_top_300 INTEGER NOT NULL CHECK(passes_top_300 IN (0,1)),
 has_price INTEGER NOT NULL CHECK(has_price IN (0,1)),
 has_volume INTEGER NOT NULL CHECK(has_volume IN (0,1)),
 passes_volume_floor INTEGER NOT NULL CHECK(passes_volume_floor IN (0,1)),
 has_finite_24h_return INTEGER NOT NULL CHECK(has_finite_24h_return IN (0,1)),
 has_finite_7d_return INTEGER NOT NULL CHECK(has_finite_7d_return IN (0,1)),
 final_status TEXT NOT NULL CHECK(final_status IN ('eligible','excluded')),
 exclusion_reason TEXT CHECK(exclusion_reason IN ('missing_market_cap_rank','outside_top_300','missing_price','missing_volume','below_volume_floor')),
 eligible_ordinal INTEGER,
 PRIMARY KEY(run_id,source_position),
 CHECK((final_status='eligible' AND exclusion_reason IS NULL AND eligible_ordinal IS NOT NULL)
    OR (final_status='excluded' AND exclusion_reason IS NOT NULL AND eligible_ordinal IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_universe_derivation_run_status
 ON universe_derivation_rows(run_id,final_status,exclusion_reason);
"""

CALCULATION_VERSION = "market-internals-v4-extreme-top300"
UNIVERSE_DERIVATION_VERSION = "universe-derivation-v1"
EXTREME_UNIVERSE_MAX_RANK = 300
EXTREME_UNIVERSE_MIN_VOLUME = 50_000.0
UNIVERSE_GATE_ORDER = (
    "valid_provider_market_cap_rank",
    "provider_market_cap_rank_lte_300",
    "price_present_and_nonzero",
    "volume_present",
    "volume_gte_50000_usd",
)

# This manifest is the data contract between collection and future research.
# A field is not considered implemented merely because an API returns it: it
# must be declared here, persisted in source_payload_json, and receive a
# per-run coverage row. Typed columns are retained for fields expected to be
# used heavily by the exit-anchored feature study.
SOURCE_FIELD_CONTRACT: dict[str, tuple[dict[str, str], ...]] = {
    "coingecko": (
        {"field":"current_price","key":"price","column":"price","role":"active_outcome","description":"Point-in-time USD price"},
        {"field":"price_change_percentage_1h_in_currency","key":"change1h","column":"change_1h","role":"active_membership_context","description":"One-hour return"},
        {"field":"price_change_percentage_24h_in_currency","key":"change24h","column":"change_24h","role":"active_membership","description":"Twenty-four-hour extreme-list ranking return"},
        {"field":"price_change_percentage_7d_in_currency","key":"change7d","column":"change_7d","role":"active_membership","description":"Seven-day extreme-list ranking return"},
        {"field":"market_cap","key":"marketCap","column":"market_cap","role":"active_universe","description":"Market capitalization"},
        {"field":"total_volume","key":"volume24h","column":"cg_volume","role":"future_precursor","description":"Reported twenty-four-hour volume"},
        {"field":"high_24h","key":"high24h","column":"cg_high_24h","role":"future_precursor","description":"Twenty-four-hour high"},
        {"field":"low_24h","key":"low24h","column":"cg_low_24h","role":"future_precursor","description":"Twenty-four-hour low"},
        {"field":"price_change_24h","key":"priceChange24h","column":"cg_price_change_24h","role":"future_precursor","description":"Absolute twenty-four-hour price change"},
        {"field":"market_cap_change_24h","key":"marketCapChange24h","column":"cg_market_cap_change_24h","role":"future_precursor","description":"Absolute twenty-four-hour market-cap change"},
        {"field":"market_cap_change_percentage_24h","key":"marketCapChangePct24h","column":"cg_market_cap_change_pct_24h","role":"future_precursor","description":"Twenty-four-hour market-cap percentage change"},
    ),
    "binance": (
        {"field":"lastPrice","key":"lastPrice","column":"binance_price","role":"future_precursor","description":"Spot last price"},
        {"field":"quoteVolume","key":"quoteVolume24h","column":"binance_quote_volume","role":"future_precursor","description":"Spot quote volume"},
        {"field":"count","key":"tradeCount24h","column":"binance_trades","role":"future_precursor","description":"Spot trade count"},
        {"field":"priceChangePercent","key":"priceChangePct24h","column":"binance_price_change_pct","role":"future_precursor","description":"Spot twenty-four-hour return"},
        {"field":"weightedAvgPrice","key":"weightedAveragePrice24h","column":"binance_weighted_avg_price","role":"future_precursor","description":"Spot volume-weighted average price"},
        {"field":"openPrice","key":"openPrice24h","column":"binance_open_price","role":"future_precursor","description":"Spot twenty-four-hour open"},
        {"field":"highPrice","key":"highPrice24h","column":"binance_high_price","role":"future_precursor","description":"Spot twenty-four-hour high"},
        {"field":"lowPrice","key":"lowPrice24h","column":"binance_low_price","role":"future_precursor","description":"Spot twenty-four-hour low"},
        {"field":"volume","key":"baseVolume24h","column":"binance_base_volume","role":"future_precursor","description":"Spot base-asset volume"},
        {"field":"bidPrice","key":"bidPrice","column":"binance_bid_price","role":"future_precursor","description":"Best bid at collection"},
        {"field":"askPrice","key":"askPrice","column":"binance_ask_price","role":"future_precursor","description":"Best ask at collection"},
    ),
    "hyperliquid": (
        {"field":"mark_price","key":"markPrice","column":"hl_price","role":"future_precursor","description":"Perpetual mark price"},
        {"field":"mid_price","key":"midPrice","column":"hl_mid_price","role":"future_precursor","description":"Perpetual midpoint"},
        {"field":"previous_day_price","key":"previousDayPrice","column":"hl_previous_day_price","role":"future_precursor","description":"Provider previous-day price"},
        {"field":"day_notional_volume","key":"notionalVolume24h","column":"hl_volume","role":"future_precursor","description":"Perpetual notional volume"},
        {"field":"open_interest","key":"openInterest","column":"hl_open_interest","role":"future_precursor","description":"Perpetual open interest"},
        {"field":"funding","key":"funding","column":"hl_funding","role":"future_precursor","description":"Current funding rate"},
        {"field":"premium","key":"premium","column":"hl_premium","role":"future_precursor","description":"Current perpetual premium"},
        {"field":"max_leverage","key":"maxLeverage","column":"hl_max_leverage","role":"reference_only","description":"Venue maximum leverage"},
    ),
}

STABLE_SYMBOLS = {"usdt","usdc","dai","usde","usds","fdusd","tusd","usdd","frax","pyusd","gusd","lusd","susd","usdp","eurs","eurt","xaut","paxg"}
STABLE_IDS = {"tether","usd-coin","dai","ethena-usde","usds","first-digital-usd","true-usd","usdd","frax","paypal-usd","gemini-dollar","liquity-usd","pax-dollar","stasis-eurs","tether-gold","pax-gold"}
EXCLUDED_NAME_PARTS = ("wrapped ","bridged ","staked ","restaked ","tokenized ","treasury", "bond", "private credit", "gold", "stable", "money market", "t-bill", "t-bills", "government securities", "overnight swap", "institutional digital liquidity", "clo fund")


def _stable_or_tokenized_cash(coin_id: str, symbol: str, name: str) -> bool:
    compact_symbol=symbol.replace("-","").replace("_","")
    return (
        "usd" in compact_symbol
        or coin_id.startswith("usd") or coin_id.endswith("-usd") or "-usd-" in coin_id
        or name.endswith(" usd") or " usd " in name or " dollar" in name
        or any(part in name for part in EXCLUDED_NAME_PARTS)
        or name.endswith(" fund")
    )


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
        if coin_id in STABLE_IDS or symbol in STABLE_SYMBOLS or _stable_or_tokenized_cash(coin_id,symbol,name):
            continue
        if not item.get("market_cap_rank") or not item.get("current_price"):
            continue
        selected.append(item)
        if len(selected) == limit:
            break
    return selected


def derive_extreme_research_universe(coingecko: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Mirror the CoinGecko top-300 gainers/losers source population locally.

    Market-cap membership is fixed first; the volume floor is then applied.
    Stablecoins and wrapped assets are retained because silently removing them
    would change the public-list population the thesis is about.
    """
    staged=[]
    for source_position,item in enumerate(coingecko,1):
        raw_rank=item.get("market_cap_rank")
        rank=None
        if raw_rank:
            try:
                rank=int(raw_rank)
            except (TypeError,ValueError) as exc:
                raise RuntimeError(f"CoinGecko returned an invalid market-cap rank at source position {source_position}.") from exc
        price_present=bool(item.get("current_price"))
        volume = _number(item.get("total_volume"))
        if rank is None:
            reason="missing_market_cap_rank"
        elif rank>EXTREME_UNIVERSE_MAX_RANK:
            reason="outside_top_300"
        elif not price_present:
            reason="missing_price"
        elif volume is None:
            reason="missing_volume"
        elif volume<EXTREME_UNIVERSE_MIN_VOLUME:
            reason="below_volume_floor"
        else:
            reason=None
        staged.append({
            "sourcePosition":source_position,"item":item,"cgId":str(item.get("id") or "") or None,
            "symbol":str(item.get("symbol") or "").upper() or None,"name":str(item.get("name") or "") or None,
            "providerMarketCapRank":rank,"currentPrice":_number(item.get("current_price")),"volume24hUsd":volume,
            "hasMarketCapRank":rank is not None,"passesTop300":rank is not None and rank<=EXTREME_UNIVERSE_MAX_RANK,
            "hasPrice":price_present,"hasVolume":volume is not None,
            "passesVolumeFloor":volume is not None and volume>=EXTREME_UNIVERSE_MIN_VOLUME,
            "hasFinite24hReturn":_number(item.get("price_change_percentage_24h_in_currency")) is not None,
            "hasFinite7dReturn":_number(item.get("price_change_percentage_7d_in_currency")) is not None,
            "exclusionReason":reason,"eligibleOrdinal":None,
        })
    eligible=sorted(
        (row for row in staged if row["exclusionReason"] is None),
        key=lambda row:(row["providerMarketCapRank"],row["cgId"] or ""),
    )
    for ordinal,row in enumerate(eligible,1):
        row["eligibleOrdinal"]=ordinal
    return [row["item"] for row in eligible],staged


def extreme_research_universe(coingecko: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return derive_extreme_research_universe(coingecko)[0]


def _save_universe_derivation(
    connection: sqlite3.Connection, *, run_id: int, captured_at: str,
    derivation: list[dict[str, Any]], eligible_count: int,
) -> dict[str, Any]:
    connection.execute(
        "INSERT OR IGNORE INTO universe_derivation_contracts VALUES(?,?,?,?,?,?,?)",
        (UNIVERSE_DERIVATION_VERSION,datetime.now(timezone.utc).isoformat(),"coingecko_rows_received_for_the_run",json.dumps(UNIVERSE_GATE_ORDER,separators=(",",":")),EXTREME_UNIVERSE_MAX_RANK,EXTREME_UNIVERSE_MIN_VOLUME,"active"),
    )
    counts: dict[str,int]={}
    for row in derivation:
        reason=row["exclusionReason"] or "eligible"
        counts[reason]=counts.get(reason,0)+1
    top_300=sum(row["passesTop300"] for row in derivation)
    eligible=sum(row["exclusionReason"] is None for row in derivation)
    if eligible!=eligible_count:
        raise RuntimeError("Universe derivation eligible count does not match the persisted research universe.")
    connection.execute(
        "INSERT INTO universe_derivation_runs VALUES(?,?,?,?,?,?,?,?,?)",
        (run_id,UNIVERSE_DERIVATION_VERSION,captured_at,len(derivation),top_300,eligible,len(derivation)-eligible,json.dumps(counts,separators=(",",":"),sort_keys=True),"complete"),
    )
    connection.executemany(
        """INSERT INTO universe_derivation_rows(
        run_id,source_position,cg_id,symbol,name,provider_market_cap_rank,current_price,volume_24h_usd,
        has_market_cap_rank,passes_top_300,has_price,has_volume,passes_volume_floor,
        has_finite_24h_return,has_finite_7d_return,final_status,exclusion_reason,eligible_ordinal)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [(
            run_id,row["sourcePosition"],row["cgId"],row["symbol"],row["name"],row["providerMarketCapRank"],
            row["currentPrice"],row["volume24hUsd"],int(row["hasMarketCapRank"]),int(row["passesTop300"]),
            int(row["hasPrice"]),int(row["hasVolume"]),int(row["passesVolumeFloor"]),
            int(row["hasFinite24hReturn"]),int(row["hasFinite7dReturn"]),
            "eligible" if row["exclusionReason"] is None else "excluded",row["exclusionReason"],row["eligibleOrdinal"],
        ) for row in derivation],
    )
    return {"contractVersion":UNIVERSE_DERIVATION_VERSION,"receivedRows":len(derivation),"top300Rows":top_300,"eligibleRows":eligible,"excludedRows":len(derivation)-eligible,"exclusionCounts":counts}


def _pct(values: list[float], predicate=lambda value: value > 0) -> float | None:
    return 100 * sum(predicate(value) for value in values) / len(values) if values else None


def _med(values: list[float]) -> float | None:
    return median(values) if values else None


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    migrations={
        "internals_runs":{"cg_source_at":"TEXT","binance_source_at":"TEXT","hl_source_at":"TEXT","calculation_version":"TEXT","source_status_json":"TEXT"},
        "internals_assets":{
            "cg_high_24h":"REAL","cg_low_24h":"REAL","cg_price_change_24h":"REAL",
            "cg_market_cap_change_24h":"REAL","cg_market_cap_change_pct_24h":"REAL",
            "binance_price_change_pct":"REAL","binance_weighted_avg_price":"REAL",
            "binance_open_price":"REAL","binance_high_price":"REAL","binance_low_price":"REAL",
            "binance_base_volume":"REAL","binance_bid_price":"REAL","binance_ask_price":"REAL",
            "hl_mid_price":"REAL","hl_previous_day_price":"REAL","hl_max_leverage":"REAL",
            "source_payload_json":"TEXT NOT NULL DEFAULT '{}'",
        },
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
    captured_at: datetime | None = None, require_extreme_universe: bool = True,
    source_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    captured = (captured_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    universe,universe_derivation = derive_extreme_research_universe(coingecko)
    if require_extreme_universe and len(universe) < 60:
        raise RuntimeError(f"CoinGecko top-300 research universe has only {len(universe)} eligible assets; at least 60 are required for disjoint 30-asset tails.")
    bn_map = {str(item.get("symbol")): item for item in binance}
    hl_map = {}
    for item in hyperliquid:
        symbol, _ = normalized_symbol(str(item.get("symbol", "")))
        hl_map.setdefault(symbol, item)

    database = Path(path); database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database); connection.row_factory = sqlite3.Row
    _ensure_schema(connection)
    # Install the corrected ranked-extreme ledger before the source
    # transaction begins. The old sign-crossing tables remain read-only.
    from .extreme_turning_points import ensure_extreme_research_schema
    ensure_extreme_research_schema(connection)
    history_rows = connection.execute(
        "SELECT a.* FROM internals_assets a JOIN (SELECT id FROM internals_runs WHERE calculation_version=? ORDER BY id DESC LIMIT 672) r ON r.id=a.run_id ORDER BY a.run_id",
        (CALCULATION_VERSION,),
    ).fetchall()
    history: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in history_rows:
        history[row["cg_id"]].append(row)
    previous = {coin_id: rows[-1] for coin_id, rows in history.items() if rows}

    rows, records, payloads = [], [], []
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
            "cgHigh24h": _number(cg.get("high_24h")), "cgLow24h": _number(cg.get("low_24h")),
            "cgPriceChange24h": _number(cg.get("price_change_24h")),
            "cgMarketCapChange24h": _number(cg.get("market_cap_change_24h")),
            "cgMarketCapChangePct24h": _number(cg.get("market_cap_change_percentage_24h")),
            "binancePriceChangePct": _number((bn or {}).get("priceChangePercent")),
            "binanceWeightedAvgPrice": _number((bn or {}).get("weightedAvgPrice")),
            "binanceOpenPrice": _number((bn or {}).get("openPrice")),
            "binanceHighPrice": _number((bn or {}).get("highPrice")),
            "binanceLowPrice": _number((bn or {}).get("lowPrice")),
            "binanceBaseVolume": _number((bn or {}).get("volume")),
            "binanceBidPrice": _number((bn or {}).get("bidPrice")),
            "binanceAskPrice": _number((bn or {}).get("askPrice")),
            "hlMidPrice": _number((hl or {}).get("mid_price")),
            "hlPreviousDayPrice": _number((hl or {}).get("previous_day_price")),
            "hlMaxLeverage": _number((hl or {}).get("max_leverage")),
        }
        source_items = {"coingecko": cg, "binance": bn or {}, "hyperliquid": hl or {}}
        payload = {
            source: {spec["key"]: _number(source_items[source].get(spec["field"])) for spec in specs}
            for source, specs in SOURCE_FIELD_CONTRACT.items()
        }
        payloads.append(payload)
        records.append(record)
        rows.append((captured, universe_rank, record["cgId"], symbol, record["name"], record["marketCapRank"], record["price"], record["change1h"], record["change24h"], record["change7d"], record["marketCap"], record["cgVolume"], record["binanceSymbol"], record["binancePrice"], record["binanceQuoteVolume"], record["binanceTrades"], record["hlCoin"], record["hlPrice"], record["hlVolume"], record["hlOpenInterest"], record["hlFunding"], record["hlPremium"], record["cgHigh24h"], record["cgLow24h"], record["cgPriceChange24h"], record["cgMarketCapChange24h"], record["cgMarketCapChangePct24h"], record["binancePriceChangePct"], record["binanceWeightedAvgPrice"], record["binanceOpenPrice"], record["binanceHighPrice"], record["binanceLowPrice"], record["binanceBaseVolume"], record["binanceBidPrice"], record["binanceAskPrice"], record["hlMidPrice"], record["hlPreviousDayPrice"], record["hlMaxLeverage"], json.dumps(payload,separators=(",",":"),allow_nan=False)))

    cg_source_at=_latest_iso([item.get("last_updated") for item in coingecko])
    binance_times=[value for item in binance if (value:=_iso_from_milliseconds(item.get("closeTime"))) is not None]
    binance_source_at=max(binance_times) if binance_times else None
    effective_status = source_status or {
        "coingecko":{"status":"ok","records":len(coingecko)},
        "binance":{"status":"ok" if binance else "empty","records":len(binance)},
        "hyperliquid":{"status":"ok" if hyperliquid else "empty","records":len(hyperliquid)},
    }
    cursor = connection.execute("INSERT INTO internals_runs(legacy_run_id,captured_at,coingecko_count,universe_count,binance_count,hyperliquid_count,cg_source_at,binance_source_at,hl_source_at,calculation_version,source_status_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (legacy_run_id,captured,len(coingecko),len(records),sum(x["binanceSymbol"] is not None for x in records),sum(x["hlCoin"] is not None for x in records),cg_source_at,binance_source_at,None,CALCULATION_VERSION,json.dumps(effective_status,separators=(",",":"))))
    run_id = int(cursor.lastrowid)
    asset_columns = "run_id,captured_at,universe_rank,cg_id,symbol,name,market_cap_rank,price,change_1h,change_24h,change_7d,market_cap,cg_volume,binance_symbol,binance_price,binance_quote_volume,binance_trades,hl_coin,hl_price,hl_volume,hl_open_interest,hl_funding,hl_premium,cg_high_24h,cg_low_24h,cg_price_change_24h,cg_market_cap_change_24h,cg_market_cap_change_pct_24h,binance_price_change_pct,binance_weighted_avg_price,binance_open_price,binance_high_price,binance_low_price,binance_base_volume,binance_bid_price,binance_ask_price,hl_mid_price,hl_previous_day_price,hl_max_leverage,source_payload_json"
    connection.executemany(f"INSERT INTO internals_assets({asset_columns}) VALUES({','.join('?' for _ in asset_columns.split(','))})", [(run_id,*row) for row in rows])
    derivation_summary=_save_universe_derivation(connection,run_id=run_id,captured_at=captured,derivation=universe_derivation,eligible_count=len(records))

    coverage_rows=[]
    for source, specs in SOURCE_FIELD_CONTRACT.items():
        for spec in specs:
            available=sum(payload[source].get(spec["key"]) is not None for payload in payloads)
            coverage_rows.append((run_id,source,spec["field"],spec["column"],spec["role"],spec["description"],available,len(records),100*available/len(records) if records else 0.0))
    connection.executemany("INSERT INTO source_field_coverage VALUES(?,?,?,?,?,?,?,?,?)",coverage_rows)

    changes = {key: [x[key] for x in records if x[key] is not None] for key in ("change1h","change24h","change7d")}
    top50 = [x["change24h"] for x in records if x["universeRank"] <= 50 and x["change24h"] is not None]
    mid = [x["change24h"] for x in records if x["universeRank"] > 50 and x["change24h"] is not None]
    cg_flags=[]; bn_flags=[]; hl_flags=[]; oi_changes=[]
    for x in records:
        past = history.get(x["cgId"], [])
        for field, target in (("cg_volume",cg_flags),("binance_quote_volume",bn_flags),("hl_volume",hl_flags)):
            current = x[{"cg_volume":"cgVolume","binance_quote_volume":"binanceQuoteVolume","hl_volume":"hlVolume"}[field]]
            baseline = [_number(row[field]) for row in past[-96:]]; baseline=[v for v in baseline if v is not None and v>0]
            if current is not None and len(baseline)>=96: target.append(current > median(baseline))
        prior = previous.get(x["cgId"])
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
    prior_feature_rows=connection.execute("SELECT captured_at,raw_json FROM market_feature_snapshots WHERE calculation_version=? ORDER BY run_id DESC LIMIT 48",(CALCULATION_VERSION,)).fetchall()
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
        "priceVolumeDivergence":current_breadth-volume_consensus if current_breadth is not None and volume_consensus is not None else None,
        "universeCount":len(records),"binanceCoverage":100*sum(x["binanceSymbol"] is not None for x in records)/len(records),
        "hyperliquidCoverage":100*sum(x["hlCoin"] is not None for x in records)/len(records),
        "btcPrice":next((x["price"] for x in records if x["cgId"]=="bitcoin"),None),
    }
    lineage={
        "calculationVersion":CALCULATION_VERSION,
        "universe":{"definition":"point_in_time_coingecko_top_300_market_cap_with_50k_volume_floor","members":len(records),"membershipArchived":True,"assetPolicy":"top-300 market-cap membership first; retain assets with reported 24h volume of at least $50,000; no hidden asset-class exclusions"},
        "sources":{
            "coingecko":{"observedAt":captured,"sourceAt":cg_source_at,"matched":len(records),**effective_status.get("coingecko",{})},
            "binance":{"observedAt":captured,"sourceAt":binance_source_at,"matched":sum(x["binanceSymbol"] is not None for x in records),**effective_status.get("binance",{})},
            "hyperliquid":{"observedAt":captured,"sourceAt":None,"timestampPolicy":"provider_does_not_supply_snapshot_time","matched":sum(x["hlCoin"] is not None for x in records),**effective_status.get("hyperliquid",{})},
        },
        "fieldContract":{"version":"source-field-contract-v1","declaredFields":sum(len(items) for items in SOURCE_FIELD_CONTRACT.values()),"policy":"Every declared field is persisted in the per-asset source payload and receives per-run coverage. Future fields enter research only after declaration here."},
        "denominators":{
            "marketCapWeightedBreadth24h":len(cap_eligible),"volumeWeightedBreadth24h":len(volume_eligible),
            "cgVolumeBreadth":len(cg_flags),"binanceVolumeBreadth":len(bn_flags),"hlVolumeBreadth":len(hl_flags),
        },
        "missingPolicy":"Missing price change or weight is excluded. A source with no eligible relative-volume observations remains null and is never converted to zero.",
    }
    connection.execute("INSERT INTO market_feature_snapshots(run_id,captured_at,raw_json,lineage_json,calculation_version) VALUES(?,?,?,?,?)",(run_id,captured,json.dumps(features,separators=(",",":"),allow_nan=False),json.dumps(lineage,separators=(",",":"),allow_nan=False),CALCULATION_VERSION))
    # Ranked membership, origin episodes and turning-point attempts share the
    # source transaction. A derived-data failure cannot leave a successful
    # source snapshot without its required research lineage.
    from .extreme_turning_points import record_extreme_research_run
    try:
        extreme_research = record_extreme_research_run(connection, run_id) if require_extreme_universe else {"status":"bypassed_for_fixture","runId":run_id}
        connection.commit()
    except Exception:
        connection.rollback()
        connection.close()
        raise
    connection.close()
    from .metric_integrity import audit_metric_history
    integrity=audit_metric_history(database)
    return {"runId":run_id,"capturedAt":captured,"features":features,"assets":records,"integrity":integrity,"extremeResearch":extreme_research,"universeDerivation":derivation_summary}


def load_feature_history(path: str | Path, limit: int = 20_000) -> list[dict[str, Any]]:
    connection=sqlite3.connect(path)
    _ensure_schema(connection)
    rows=connection.execute("SELECT run_id,captured_at,raw_json,lineage_json,calculation_version FROM market_feature_snapshots ORDER BY run_id DESC LIMIT ?",(limit,)).fetchall()[::-1]
    connection.close()
    return [{"runId":row[0],"capturedAt":row[1],**json.loads(row[2]),"lineage":json.loads(row[3]) if row[3] else None,"calculationVersion":row[4] or "market-internals-v1"} for row in rows]


def load_source_inventory(path: str | Path, run_id: int | None = None) -> dict[str, Any]:
    """Expose what was collected, preserved, and currently interpreted.

    This is deliberately generated from the persisted coverage ledger rather
    than from documentation, so the dashboard cannot claim a field exists when
    the collector did not actually save it in that run.
    """
    connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
    _ensure_schema(connection)
    if run_id is None:
        run=connection.execute("SELECT * FROM internals_runs ORDER BY id DESC LIMIT 1").fetchone()
    else:
        run=connection.execute("SELECT * FROM internals_runs WHERE id=?",(run_id,)).fetchone()
    if run is None:
        connection.close()
        return {"status":"waiting","sources":{},"fields":[],"summary":{}}
    fields=[dict(row) for row in connection.execute(
        "SELECT source,field_name,storage_key,research_role,description,available_count,universe_count,coverage_pct FROM source_field_coverage WHERE run_id=? ORDER BY source,field_name",
        (run["id"],),
    ).fetchall()]
    if not fields:
        # Runs written before the coverage ledger can still report honestly
        # from their typed columns. Newly added fields will show zero rather
        # than being silently presented as unavailable infrastructure.
        for source, specs in SOURCE_FIELD_CONTRACT.items():
            for spec in specs:
                available=connection.execute(
                    f"SELECT COUNT(*) FROM internals_assets WHERE run_id=? AND {spec['column']} IS NOT NULL",
                    (run["id"],),
                ).fetchone()[0]
                fields.append({
                    "source":source,"field_name":spec["field"],"storage_key":spec["column"],
                    "research_role":spec["role"],"description":spec["description"],
                    "available_count":available,"universe_count":run["universe_count"],
                    "coverage_pct":100*available/run["universe_count"] if run["universe_count"] else 0.0,
                })
    statuses=json.loads(run["source_status_json"]) if run["source_status_json"] else {}
    matched={"coingecko":run["universe_count"],"binance":run["binance_count"],"hyperliquid":run["hyperliquid_count"]}
    received={"coingecko":run["coingecko_count"],"binance":statuses.get("binance",{}).get("records"),"hyperliquid":statuses.get("hyperliquid",{}).get("records")}
    sources={}
    for source in SOURCE_FIELD_CONTRACT:
        source_fields=[item for item in fields if item["source"]==source]
        sources[source]={
            "status":statuses.get(source,{}).get("status","historical_status_unrecorded"),
            "receivedRecords":received.get(source),"matchedAssets":matched[source],
            "universeAssets":run["universe_count"],
            "matchedCoveragePct":100*matched[source]/run["universe_count"] if run["universe_count"] else 0.0,
            "declaredFields":len(source_fields),
            "availableFields":sum(item["available_count"]>0 for item in source_fields),
            "missingMeaning":"An unmatched asset is not listed or not safely symbol-matched on this venue; it is not assigned a zero value.",
        }
    roles=defaultdict(int)
    for item in fields: roles[item["research_role"]]+=1
    connection.close()
    return {
        "status":"live","runId":run["id"],"capturedAt":run["captured_at"],
        "contractVersion":"source-field-contract-v1","sources":sources,"fields":fields,
        "summary":{
            "declaredFields":len(fields),"fieldsPresentThisRun":sum(item["available_count"]>0 for item in fields),
            "roles":dict(roles),
            "interpretation":"Active membership fields define the ranked lists. Future precursor fields are preserved but cannot influence conclusions until the controlled feature phase is enabled.",
        },
    }
