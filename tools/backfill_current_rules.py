from __future__ import annotations

import argparse
import sqlite3
import sys
import time
import urllib.parse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trend_reaper.data import fetch_hyperliquid_candles
from trend_reaper.market_clients import _json_request
from trend_reaper.retrospective import (
    prepare_history, reconstruct_signals, reconstruct_trades,
    save_retrospective, save_retrospective_signals,
)
from trend_reaper.settings import require_coingecko_key


def universe(database: Path, limit: int) -> list[tuple[str, str]]:
    with closing(sqlite3.connect(database)) as connection:
        return connection.execute(
            """SELECT coin, cg_id FROM extremes
               WHERE run_id=(SELECT MAX(id) FROM snapshot_runs)
               GROUP BY coin, cg_id ORDER BY MIN(market_cap_rank) LIMIT ?""",
            (limit,),
        ).fetchall()


def coingecko_history(cg_id: str, start: datetime, end: datetime, key: str) -> pd.DataFrame:
    query = urllib.parse.urlencode({"vs_currency": "usd", "from": int(start.timestamp()), "to": int(end.timestamp())})
    payload = _json_request(
        f"https://api.coingecko.com/api/v3/coins/{urllib.parse.quote(cg_id)}/market_chart/range?{query}",
        headers={"x-cg-demo-api-key": key}, max_attempts=6,
    )
    prices = pd.DataFrame(payload["prices"], columns=["timestamp", "cg_price"])
    volumes = pd.DataFrame(payload["total_volumes"], columns=["timestamp", "cg_volume"])
    frame = prices.merge(volumes, on="timestamp", how="left")
    frame["timestamp"] = pd.to_datetime(frame.timestamp, unit="ms", utc=True).dt.floor("h")
    return frame.drop_duplicates("timestamp", keep="last").set_index("timestamp")


def main() -> None:
    parser = argparse.ArgumentParser(description="Reconstruct the broad top/bottom-50 research catalog on historical hourly data.")
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--universe-limit", type=int, default=100)
    parser.add_argument("--database", default="data/collector/extremes.db")
    parser.add_argument("--cache", default="data/backfill/cache")
    args = parser.parse_args()
    database, cache = Path(args.database), Path(args.cache)
    cache.mkdir(parents=True, exist_ok=True)
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(days=args.days + 8)
    key = require_coingecko_key()
    histories: dict[str, pd.DataFrame] = {}
    markets = universe(database, args.universe_limit)
    print(f"Backfill universe: {len(markets)} currently matched markets; dataset remains retrospective and separate.", flush=True)
    for index, (coin, cg_id) in enumerate(markets, 1):
        safe = coin.replace(":", "_").replace("/", "_")
        prepared_path = cache / f"{safe}_{args.days}d.csv"
        try:
            if prepared_path.exists():
                frame = pd.read_csv(prepared_path, parse_dates=["timestamp"]).set_index("timestamp")
                frame.index = pd.to_datetime(frame.index, utc=True)
            else:
                cg = coingecko_history(cg_id, start, end, key)
                time.sleep(2.1)
                hl = fetch_hyperliquid_candles(coin, "1h", int(start.timestamp() * 1000), int(end.timestamp() * 1000))
                frame = prepare_history(cg, hl)
                frame.reset_index(names="timestamp").to_csv(prepared_path, index=False)
            histories[coin] = frame.loc[frame.index >= pd.Timestamp(end - timedelta(days=args.days))]
            print(f"[{index}/{len(markets)}] {coin}: {len(histories[coin])} aligned hours", flush=True)
        except Exception as exc:
            print(f"[{index}/{len(markets)}] {coin}: skipped ({type(exc).__name__}: {exc})", flush=True)
    signals = reconstruct_signals(histories)
    saved_signals = save_retrospective_signals(database, signals)
    trades = reconstruct_trades(histories)
    added = save_retrospective(database, trades)
    print(f"Saved {saved_signals} scenario signals and reconstructed {len(trades)} trades; inserted {added} new trade rows.", flush=True)


if __name__ == "__main__":
    main()
