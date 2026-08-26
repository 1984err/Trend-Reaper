from trend_reaper.market_dashboard_export import export_market_dashboard


payload = export_market_dashboard("data/collector/extremes.db", "dashboard/public/data/dashboard.json", ".")
trend = payload["majorTrend"]
print({"status": trend["status"], "run_id": trend.get("latest", {}).get("runId") if trend.get("latest") else None})
