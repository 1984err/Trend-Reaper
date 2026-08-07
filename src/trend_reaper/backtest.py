from __future__ import annotations

from dataclasses import asdict

import pandas as pd

from .config import StrategyConfig
from .strategy import build_decision_log


def simulate(raw: pd.DataFrame, config: StrategyConfig) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    decisions = build_decision_log(raw, config)
    equity = config.initial_equity
    trades: list[dict] = []
    position = None
    pending = None
    friction = (config.fee_bps_per_side + config.slippage_bps_per_side) / 10_000

    for i, (timestamp, bar) in enumerate(decisions.iterrows()):
        if pending is not None and position is None:
            direction = pending["direction"]
            raw_entry = float(bar["open"])
            entry = raw_entry * (1 + friction * direction)
            signal_atr = pending["atr"]
            if direction == 1:
                stop = pending["low"] - config.stop_buffer_atr * signal_atr
                risk_per_unit = entry - stop
                target = entry + config.reward_r * risk_per_unit
            else:
                stop = pending["high"] + config.stop_buffer_atr * signal_atr
                risk_per_unit = stop - entry
                target = entry - config.reward_r * risk_per_unit
            if risk_per_unit > 0:
                position = {
                    **pending,
                    "entry_time": timestamp,
                    "entry": entry,
                    "stop": stop,
                    "target": target,
                    "units": equity * config.risk_fraction / risk_per_unit,
                    "entry_bar": i,
                }
            pending = None

        if position is not None:
            direction = position["direction"]
            stop_hit = bar["low"] <= position["stop"] if direction == 1 else bar["high"] >= position["stop"]
            target_hit = bar["high"] >= position["target"] if direction == 1 else bar["low"] <= position["target"]
            timed_out = i - position["entry_bar"] >= config.max_holding_bars
            exit_reason = None
            raw_exit = None
            if stop_hit:  # Conservative assumption when stop and target occur in the same bar.
                exit_reason, raw_exit = "stop", position["stop"]
            elif target_hit:
                exit_reason, raw_exit = "target", position["target"]
            elif timed_out:
                exit_reason, raw_exit = "time", float(bar["close"])
            if exit_reason:
                exit_price = raw_exit * (1 - friction * direction)
                pnl = (exit_price - position["entry"]) * position["units"] * direction
                initial_risk = equity * config.risk_fraction
                equity += pnl
                trades.append(
                    {
                        "signal_time": position["signal_time"],
                        "entry_time": position["entry_time"],
                        "exit_time": timestamp,
                        "direction": "long" if direction == 1 else "short",
                        "setup": position["setup"],
                        "entry": position["entry"],
                        "stop": position["stop"],
                        "target": position["target"],
                        "exit": exit_price,
                        "exit_reason": exit_reason,
                        "pnl": pnl,
                        "r_multiple": pnl / initial_risk,
                        "equity": equity,
                    }
                )
                position = None

        if position is None and pending is None and bool(bar["signal"]):
            pending = {
                "signal_time": timestamp,
                "direction": int(bar["direction"]),
                "setup": str(bar["setup"]),
                "high": float(bar["high"]),
                "low": float(bar["low"]),
                "atr": float(bar["atr"]),
            }

    trade_frame = pd.DataFrame(trades)
    if trade_frame.empty:
        summary = {"trades": 0, "net_pnl": 0.0, "ending_equity": equity}
    else:
        wins = trade_frame["pnl"] > 0
        gross_profit = trade_frame.loc[wins, "pnl"].sum()
        gross_loss = -trade_frame.loc[~wins, "pnl"].sum()
        summary = {
            "trades": len(trade_frame),
            "win_rate": float(wins.mean()),
            "net_pnl": float(trade_frame["pnl"].sum()),
            "ending_equity": float(equity),
            "expectancy_r": float(trade_frame["r_multiple"].mean()),
            "profit_factor": float(gross_profit / gross_loss) if gross_loss > 0 else None,
        }
    summary["config"] = asdict(config)
    return decisions, trade_frame, summary
