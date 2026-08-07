from pathlib import Path

from trend_reaper.research import comparison_grid


assets = {
    "BTC": "data/BTC_4h.csv",
    "GOLD": "data/GOLD_4h.csv",
    "XYZ100": "data/XYZ100_4h.csv",
}
result = comparison_grid(assets)
output = Path("outputs/research")
output.mkdir(parents=True, exist_ok=True)
result.to_csv(output / "pattern_grid.csv", index=False)
print(result.to_string(index=False))
