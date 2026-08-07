from dataclasses import replace

import pandas as pd

from trend_reaper.backtest import simulate
from trend_reaper.config import StrategyConfig
from trend_reaper.data import load_ohlcv


candidates = [
    ("BTC", "ema_reclaim", "long"),
    ("GOLD", "lane_rejection", "short"),
    ("XYZ100", "lane_reclaim", "short"),
]
rows = []
for asset, setup, direction in candidates:
    bars = load_ohlcv(f"data/{asset}_4h.csv")
    config = replace(
        StrategyConfig(),
        enabled_setups=(setup,),
        allow_longs=direction == "long",
        allow_shorts=direction == "short",
    )
    _, trades, _ = simulate(bars, config)
    trades["entry_time"] = pd.to_datetime(trades["entry_time"], utc=True)
    cut = bars.index[int(len(bars) * 0.6)]
    for segment, sample in (("first_60pct", trades[trades.entry_time < cut]), ("last_40pct", trades[trades.entry_time >= cut])):
        rows.append(
            {
                "asset": asset,
                "setup": setup,
                "direction": direction,
                "segment": segment,
                "cutoff": cut,
                "trades": len(sample),
                "win_rate": (sample.pnl > 0).mean() if len(sample) else None,
                "expectancy_r": sample.r_multiple.mean() if len(sample) else None,
                "net_pnl": sample.pnl.sum(),
            }
        )

result = pd.DataFrame(rows)
result.to_csv("outputs/research/candidate_stability.csv", index=False)
print(result.to_string(index=False))
