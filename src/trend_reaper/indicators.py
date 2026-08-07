import numpy as np
import pandas as pd


def atr(frame: pd.DataFrame, period: int) -> pd.Series:
    previous_close = frame["close"].shift(1)
    true_range = pd.concat(
        [
            frame["high"] - frame["low"],
            (frame["high"] - previous_close).abs(),
            (frame["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return true_range.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def rolling_log_channel(close: pd.Series, lookback: int, width_sigma: float) -> pd.DataFrame:
    values = np.log(close.to_numpy(dtype=float))
    center = np.full(len(close), np.nan)
    lower = np.full(len(close), np.nan)
    upper = np.full(len(close), np.nan)
    slope = np.full(len(close), np.nan)
    x = np.arange(lookback, dtype=float)
    x_mean = x.mean()
    denominator = np.square(x - x_mean).sum()

    for end in range(lookback - 1, len(values)):
        window = values[end - lookback + 1 : end + 1]
        beta = ((x - x_mean) * (window - window.mean())).sum() / denominator
        fitted = window.mean() + beta * (x - x_mean)
        sigma = np.sqrt(np.mean(np.square(window - fitted)))
        center[end] = np.exp(fitted[-1])
        lower[end] = np.exp(fitted[-1] - width_sigma * sigma)
        upper[end] = np.exp(fitted[-1] + width_sigma * sigma)
        slope[end] = beta

    return pd.DataFrame(
        {"lane_center": center, "lane_lower": lower, "lane_upper": upper, "lane_slope": slope},
        index=close.index,
    )

