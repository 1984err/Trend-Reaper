from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trend_reaper.data import fetch_hyperliquid_candles


DATABASE = Path("data/collector/extremes.db")
CACHE = Path("data/fast-monitor/analysis-cache")
OUTPUT = Path("data/research/reversal_speed.json")


def load_signals() -> list[dict]:
    with closing(sqlite3.connect(DATABASE)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """SELECT id,coin,signal_time,signal_rank,signal_change_24h
               FROM retrospective_signals WHERE signal_side='winner' ORDER BY signal_time"""
        ).fetchall()
    return [dict(row) for row in rows]


def candles_for_coin(coin: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{coin.replace(':','_')}_15m.csv"
    if path.exists():
        frame = pd.read_csv(path, parse_dates=["timestamp"]).set_index("timestamp")
        frame.index = pd.to_datetime(frame.index, utc=True)
        return frame
    frames = []
    cursor = start.floor("D")
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=20), end)
        frames.append(fetch_hyperliquid_candles(coin, "15m", int(cursor.timestamp()*1000), int(chunk_end.timestamp()*1000)))
        cursor = chunk_end
    frame = pd.concat(frames).sort_index()
    frame = frame[~frame.index.duplicated(keep="last")]
    frame.reset_index(names="timestamp").to_csv(path, index=False)
    return frame


def first_minutes(mask: pd.Series, start: pd.Timestamp) -> float | None:
    hits = mask[mask]
    return (hits.index[0] - start).total_seconds()/60 if len(hits) else None


def summarize(values: list[float | None]) -> dict:
    valid = np.array([value for value in values if value is not None], dtype=float)
    total = len(values)
    return {
        "samples": total, "hits": len(valid), "hitRate": len(valid)/total if total else None,
        "medianMinutes": float(np.median(valid)) if len(valid) else None,
        "p25Minutes": float(np.percentile(valid,25)) if len(valid) else None,
        "p75Minutes": float(np.percentile(valid,75)) if len(valid) else None,
        "within1h": float(np.mean(valid<=60)) if len(valid) else None,
        "within4h": float(np.mean(valid<=240)) if len(valid) else None,
        "within12h": float(np.mean(valid<=720)) if len(valid) else None,
    }


def main() -> None:
    signals = load_signals()
    grouped: dict[str,list[dict]] = {}
    for signal in signals: grouped.setdefault(signal["coin"],[]).append(signal)
    histories: dict[str,pd.DataFrame] = {}
    for index,(coin,items) in enumerate(grouped.items(),1):
        start = pd.Timestamp(items[0]["signal_time"]) - timedelta(hours=1)
        end = pd.Timestamp(items[-1]["signal_time"]) + timedelta(hours=25)
        try:
            histories[coin] = candles_for_coin(coin,start,end)
            print(f"[{index}/{len(grouped)}] {coin}: {len(histories[coin])} candles",flush=True)
        except Exception as exc:
            print(f"[{index}/{len(grouped)}] {coin}: skipped ({type(exc).__name__})",flush=True)
    measurements = {"drop1":[],"drop2":[],"drop3":[],"drop5":[],"rise1":[],"rise2":[],"drawdown1FromPeak":[],"firstBearishClose":[]}
    first_move = {"drop1First":0,"rise1First":0,"neither":0}
    used = 0
    for signal in signals:
        frame = histories.get(signal["coin"])
        if frame is None: continue
        signal_time = pd.Timestamp(signal["signal_time"])
        window = frame.loc[(frame.index>signal_time)&(frame.index<=signal_time+timedelta(hours=24))]
        if window.empty: continue
        used += 1
        entry_time,entry = window.index[0],float(window.iloc[0].open)
        times = {}
        for pct in (1,2,3,5):
            times[f"drop{pct}"] = first_minutes(window.low<=entry*(1-pct/100),entry_time)
        for pct in (1,2):
            times[f"rise{pct}"] = first_minutes(window.high>=entry*(1+pct/100),entry_time)
        peak = window.high.cummax()
        times["drawdown1FromPeak"] = first_minutes(window.close<=peak*.99,entry_time)
        times["firstBearishClose"] = first_minutes(window.close<window.open,entry_time)
        for key in measurements: measurements[key].append(times[key])
        drop,rise=times["drop1"],times["rise1"]
        if drop is not None and (rise is None or drop<rise): first_move["drop1First"]+=1
        elif rise is not None and (drop is None or rise<drop): first_move["rise1First"]+=1
        else: first_move["neither"]+=1
    payload={"generatedAt":pd.Timestamp.now(tz="UTC").isoformat(),"resolution":"15m","windowHours":24,"signalsAvailable":len(signals),"signalsMeasured":used,"metrics":{key:summarize(value) for key,value in measurements.items()},"firstOnePercentMove":first_move}
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    OUTPUT.write_text(json.dumps(payload,indent=2),encoding="utf-8")
    print(json.dumps(payload,indent=2))


if __name__ == "__main__": main()
