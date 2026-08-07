import json

from trend_reaper.market_clients import fetch_coingecko_markets, fetch_hyperliquid_perp_markets
from trend_reaper.settings import require_coingecko_key
from trend_reaper.snapshot_store import save_market_context, save_snapshot, update_forward_outcomes
from trend_reaper.market_context import collect_market_context
from trend_reaper.universe import match_markets, rank_extremes
from trend_reaper.paper_simulator import update_probe_simulator
from trend_reaper.dashboard_export import export_dashboard


coingecko = fetch_coingecko_markets(require_coingecko_key())
hyperliquid = fetch_hyperliquid_perp_markets()
matches = match_markets(coingecko, hyperliquid)
ranked = rank_extremes(matches, limit=100)
if not hyperliquid:
    raise RuntimeError("Hyperliquid returned no active perpetual markets; snapshot not saved.")
if not matches:
    raise RuntimeError("No CoinGecko-to-Hyperliquid matches were found; snapshot not saved.")
run_id = save_snapshot("data/collector/extremes.db", len(coingecko), len(hyperliquid), ranked)
context = collect_market_context()
save_market_context("data/collector/extremes.db", run_id, context)
outcomes_added = update_forward_outcomes("data/collector/extremes.db")
paper = update_probe_simulator("data/collector/extremes.db", run_id)
export_dashboard("data/collector/extremes.db", "dashboard/public/data/dashboard.json")
print(json.dumps({"run_id": run_id, "coingecko": len(coingecko), "hyperliquid": len(hyperliquid), "matched": len(matches), "context": context, "outcomes_added": outcomes_added, "paper": paper}, indent=2))
