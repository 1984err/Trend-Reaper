import numpy as np
import pandas as pd

from .config import StrategyConfig
from .indicators import atr, rolling_log_channel


REQUIRED_COLUMNS = ("open", "high", "low", "close", "volume")


def prepare_bars(raw: pd.DataFrame, config: StrategyConfig) -> pd.DataFrame:
    missing = [column for column in REQUIRED_COLUMNS if column not in raw.columns]
    if missing:
        raise ValueError(f"missing OHLCV columns: {', '.join(missing)}")
    bars = raw.copy().sort_index()
    if not bars.index.is_monotonic_increasing or bars.index.has_duplicates:
        raise ValueError("timestamps must be unique and increasing")
    bars["ema_fast"] = bars["close"].ewm(span=config.fast_ema, adjust=False).mean()
    bars["ema_slow"] = bars["close"].ewm(span=config.slow_ema, adjust=False).mean()
    bars["atr"] = atr(bars, config.atr_period)
    bars["ema_separation_atr"] = (bars["ema_fast"] - bars["ema_slow"]).abs() / bars["atr"]
    bars["slow_slope"] = bars["ema_slow"] - bars["ema_slow"].shift(config.slope_lookback)
    bars = bars.join(rolling_log_channel(bars["close"], config.channel_lookback, config.channel_width_sigma))
    return bars


def build_decision_log(raw: pd.DataFrame, config: StrategyConfig) -> pd.DataFrame:
    bars = prepare_bars(raw, config)
    ready = bars[["ema_fast", "ema_slow", "atr", "lane_lower", "lane_upper"]].notna().all(axis=1)
    separated = bars["ema_separation_atr"] >= config.min_ema_separation_atr
    bull = ready & separated & (bars["ema_fast"] > bars["ema_slow"]) & (bars["slow_slope"] > 0)
    bear = ready & separated & (bars["ema_fast"] < bars["ema_slow"]) & (bars["slow_slope"] < 0)
    bullish_candle = bars["close"] > bars["open"]
    bearish_candle = bars["close"] < bars["open"]

    ema_long_touch = bars["low"] <= bars["ema_fast"] + config.channel_touch_atr * bars["atr"]
    ema_short_touch = bars["high"] >= bars["ema_fast"] - config.channel_touch_atr * bars["atr"]
    ema_long_reject = ema_long_touch & (bars["close"] > bars["ema_fast"]) & bullish_candle
    ema_short_reject = ema_short_touch & (bars["close"] < bars["ema_fast"]) & bearish_candle

    lane_long_touch = bars["low"] <= bars["lane_lower"] + config.channel_touch_atr * bars["atr"]
    lane_short_touch = bars["high"] >= bars["lane_upper"] - config.channel_touch_atr * bars["atr"]
    lane_long_reject = lane_long_touch & (bars["close"] > bars["lane_lower"]) & bullish_candle & (bars["lane_slope"] > 0)
    lane_short_reject = lane_short_touch & (bars["close"] < bars["lane_upper"]) & bearish_candle & (bars["lane_slope"] < 0)

    lane_long_reclaim = lane_long_reject & (bars["close"].shift(1) <= bars["lane_lower"].shift(1))
    lane_short_reclaim = lane_short_reject & (bars["close"].shift(1) >= bars["lane_upper"].shift(1))
    ema_long_reclaim = bull & bullish_candle & (bars["close"].shift(1) <= bars["ema_fast"].shift(1)) & (bars["close"] > bars["ema_fast"])
    ema_short_reclaim = bear & bearish_candle & (bars["close"].shift(1) >= bars["ema_fast"].shift(1)) & (bars["close"] < bars["ema_fast"])
    prior_high = bars["high"].shift(1).rolling(config.breakout_lookback).max()
    prior_low = bars["low"].shift(1).rolling(config.breakout_lookback).min()
    breakout_long = bull & bullish_candle & (bars["close"] > prior_high)
    breakout_short = bear & bearish_candle & (bars["close"] < prior_low)

    direction = np.select([bull, bear], [1, -1], default=0)
    candidates = {
        "breakout": (breakout_long, breakout_short),
        "lane_reclaim": (bull & lane_long_reclaim, bear & lane_short_reclaim),
        "ema_reclaim": (ema_long_reclaim, ema_short_reclaim),
        "lane_rejection": (bull & lane_long_reject, bear & lane_short_reject),
        "ema_pullback": (bull & ema_long_reject, bear & ema_short_reject),
    }
    conditions: list[pd.Series] = []
    choices: list[str] = []
    for name in config.enabled_setups:
        if name not in candidates:
            raise ValueError(f"unknown setup: {name}")
        long_condition, short_condition = candidates[name]
        conditions.extend([long_condition, short_condition])
        choices.extend([name, name])
    setup = np.select(conditions, choices, default="")
    permitted = ((direction == 1) & config.allow_longs) | ((direction == -1) & config.allow_shorts)
    signal = (setup != "") & permitted

    reason = np.select(
        [~ready, ready & ~separated, ready & separated & (direction == 0), ready & (setup == ""), signal],
        ["warmup", "ema_too_close", "ema_slope_conflict", "no_confirmed_rejection", "accepted"],
        default="direction_disabled",
    )
    bars["regime"] = np.select([direction == 1, direction == -1], ["long", "short"], default="neutral")
    bars["setup"] = setup
    bars["signal"] = signal
    bars["direction"] = np.where(signal, direction, 0)
    bars["decision_reason"] = reason
    return bars
