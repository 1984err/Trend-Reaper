from dataclasses import dataclass


@dataclass(frozen=True)
class StrategyConfig:
    fast_ema: int = 50
    slow_ema: int = 200
    atr_period: int = 14
    slope_lookback: int = 12
    min_ema_separation_atr: float = 0.25
    channel_lookback: int = 120
    channel_width_sigma: float = 1.75
    channel_touch_atr: float = 0.20
    breakout_lookback: int = 20
    stop_buffer_atr: float = 0.25
    reward_r: float = 2.0
    max_holding_bars: int = 30
    risk_fraction: float = 0.005
    fee_bps_per_side: float = 4.5
    slippage_bps_per_side: float = 2.0
    initial_equity: float = 10_000.0
    allow_longs: bool = True
    allow_shorts: bool = True
    enabled_setups: tuple[str, ...] = ("lane_rejection", "ema_pullback")
