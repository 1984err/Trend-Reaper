import json

from trend_reaper.market_clients import fetch_coingecko_markets, fetch_hyperliquid_perp_markets, fetch_binance_spot_tickers
from trend_reaper.settings import require_coingecko_key
from trend_reaper.snapshot_store import load_latest_market_context, save_market_context, save_snapshot
from trend_reaper.market_context import collect_market_context
from trend_reaper.universe import match_markets, rank_extremes
from trend_reaper.market_dashboard_export import export_market_dashboard
from trend_reaper.market_internals import save_market_internals
from trend_reaper.structure_alerts import process_primary_structure_alert


coingecko = fetch_coingecko_markets(require_coingecko_key(), pages=2)
source_status = {"coingecko":{"status":"ok","records":len(coingecko)}}
try:
    hyperliquid = fetch_hyperliquid_perp_markets()
    source_status["hyperliquid"]={"status":"ok" if hyperliquid else "empty","records":len(hyperliquid)}
except Exception as exc:
    hyperliquid = []
    source_status["hyperliquid"]={"status":"failed","records":0,"errorType":type(exc).__name__}
try:
    binance = fetch_binance_spot_tickers()
    source_status["binance"]={"status":"ok" if binance else "empty","records":len(binance)}
except Exception as exc:
    binance = []
    source_status["binance"]={"status":"failed","records":0,"errorType":type(exc).__name__}
matches = match_markets(coingecko, hyperliquid)
ranked = rank_extremes(matches, limit=100)
if not coingecko:
    raise RuntimeError("CoinGecko returned no ranked markets; snapshot not saved.")
previous_context = load_latest_market_context("data/collector/extremes.db")
run_id = save_snapshot("data/collector/extremes.db", len(coingecko), len(hyperliquid), ranked)
context = collect_market_context(previous=previous_context)
save_market_context("data/collector/extremes.db", run_id, context)
internals = save_market_internals("data/collector/extremes.db", legacy_run_id=run_id, coingecko=coingecko, binance=binance, hyperliquid=hyperliquid, source_status=source_status)
dashboard = export_market_dashboard("data/collector/extremes.db", "dashboard/public/data/dashboard.json", ".")
market_state = dashboard["majorTrend"].get("marketState") or {}
structure_alert = process_primary_structure_alert(
    "data/collector/extremes.db",
    run_id=internals["runId"],
    observed_at=dashboard["majorTrend"]["latest"]["capturedAt"],
    market_state={**market_state, "breadth7d": dashboard["majorTrend"]["latest"].get("breadth7d")},
)
print(json.dumps({"run_id": run_id, "internals_run_id": internals["runId"], "sources":source_status, "matched": len(matches), "universe_derivation":internals["universeDerivation"], "context": context, "features": internals["features"], "extreme_research": internals["extremeResearch"], "major_trend": dashboard["majorTrend"]["latest"], "structure_alert":structure_alert}, indent=2))
