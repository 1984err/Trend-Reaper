from __future__ import annotations

import json
import urllib.request
from pathlib import Path

import pandas as pd


def load_ohlcv(path: str | Path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    timestamp_column = "timestamp" if "timestamp" in frame.columns else "time"
    frame[timestamp_column] = pd.to_datetime(frame[timestamp_column], utc=True)
    frame = frame.set_index(timestamp_column)
    frame.columns = [column.lower() for column in frame.columns]
    return frame[["open", "high", "low", "close", "volume"]].astype(float)


def fetch_hyperliquid_candles(coin: str, interval: str, start_ms: int, end_ms: int) -> pd.DataFrame:
    body = json.dumps(
        {"type": "candleSnapshot", "req": {"coin": coin, "interval": interval, "startTime": start_ms, "endTime": end_ms}}
    ).encode("utf-8")
    request = urllib.request.Request(
        "https://api.hyperliquid.xyz/info", data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)
    frame = pd.DataFrame(payload).rename(
        columns={"t": "timestamp", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"}
    )
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], unit="ms", utc=True)
    return frame.set_index("timestamp")[["open", "high", "low", "close", "volume"]].astype(float).sort_index()

