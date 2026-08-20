import json

from trend_reaper.market_clients import fetch_coingecko_markets, fetch_hyperliquid_perp_markets
from trend_reaper.settings import require_coingecko_key
from trend_reaper.snapshot_store import load_latest_market_context, save_market_context, save_snapshot, update_forward_outcomes
from trend_reaper.market_context import collect_market_context
from trend_reaper.universe import match_markets, rank_extremes
from trend_reaper.paper_simulator import update_probe_simulator
from trend_reaper.dashboard_export import export_dashboard
from trend_reaper.notifications import notify_run_events
from trend_reaper.prospective_scenarios import sync_prospective_scenarios
from trend_reaper.learning_engine import run_learning_engine


coingecko = fetch_coingecko_markets(require_coingecko_key())
hyperliquid = fetch_hyperliquid_perp_markets()
matches = match_markets(coingecko, hyperliquid)
ranked = rank_extremes(matches, limit=100)
if not hyperliquid:
    raise RuntimeError("Hyperliquid returned no active perpetual markets; snapshot not saved.")
if not matches:
    raise RuntimeError("No CoinGecko-to-Hyperliquid matches were found; snapshot not saved.")
previous_context = load_latest_market_context("data/collector/extremes.db")
run_id = save_snapshot("data/collector/extremes.db", len(coingecko), len(hyperliquid), ranked)
context = collect_market_context(previous=previous_context)
save_market_context("data/collector/extremes.db", run_id, context)
outcomes_added = update_forward_outcomes("data/collector/extremes.db")
market_prices = {
    item["coin"]: float(item.get("mark_price") or item.get("mid_price"))
    for item in hyperliquid
    if item.get("mark_price") or item.get("mid_price")
}
paper = update_probe_simulator("data/collector/extremes.db", run_id, market_prices=market_prices)
try:
    scenarios = sync_prospective_scenarios("data/collector/extremes.db", current_run_id=run_id)
except Exception as exc:
    # Scenario-path enrichment is supporting research. A temporary failure must
    # not prevent the primary snapshot, outcomes, or dashboard from updating.
    scenarios = {"inserted": 0, "enriched": 0, "failed": 0, "error": type(exc).__name__}
try:
    learning = run_learning_engine("data/collector/extremes.db")
    learning_status = {"strategies": len(learning["strategies"]), "setups": len(learning["gameplan"])}
except Exception as exc:
    # Learning is downstream research and must never block collection.
    learning_status = {"strategies": 0, "setups": 0, "error": type(exc).__name__}
export_dashboard("data/collector/extremes.db", "dashboard/public/data/dashboard.json")
try:
    telegram = notify_run_events("data/collector/extremes.db", run_id)
except Exception as exc:
    # Notification failures must never interrupt market collection.
    telegram = {"configured": True, "sent": 0, "error": type(exc).__name__}
print(json.dumps({"run_id": run_id, "coingecko": len(coingecko), "hyperliquid": len(hyperliquid), "matched": len(matches), "context": context, "outcomes_added": outcomes_added, "paper": paper, "scenarios": scenarios, "learning": learning_status, "telegram": telegram}, indent=2))
