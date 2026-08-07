from trend_reaper.dashboard_export import export_dashboard


payload = export_dashboard("data/collector/extremes.db", "dashboard/public/data/dashboard.json")
print({"status": payload["status"], "run_id": payload.get("latest", {}).get("runId") if payload.get("latest") else None})
