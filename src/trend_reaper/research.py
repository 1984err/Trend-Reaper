from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pandas as pd

from .backtest import simulate
from .config import StrategyConfig
from .data import load_ohlcv


SETUPS = ("ema_pullback", "ema_reclaim", "lane_rejection", "lane_reclaim", "breakout")


def comparison_grid(asset_paths: dict[str, str | Path], base: StrategyConfig | None = None) -> pd.DataFrame:
    base = base or StrategyConfig()
    records: list[dict] = []
    for asset, path in asset_paths.items():
        bars = load_ohlcv(path)
        for setup in SETUPS:
            for direction in ("long", "short"):
                config = replace(
                    base,
                    enabled_setups=(setup,),
                    allow_longs=direction == "long",
                    allow_shorts=direction == "short",
                )
                _, trades, summary = simulate(bars, config)
                records.append(
                    {
                        "asset": asset,
                        "setup": setup,
                        "direction": direction,
                        "bars": len(bars),
                        "trades": len(trades),
                        "win_rate": summary.get("win_rate"),
                        "expectancy_r": summary.get("expectancy_r"),
                        "profit_factor": summary.get("profit_factor"),
                        "net_pnl": summary["net_pnl"],
                    }
                )
    return pd.DataFrame(records)

