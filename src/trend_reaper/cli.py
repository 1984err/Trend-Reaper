from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from .backtest import simulate
from .config import StrategyConfig
from .data import fetch_hyperliquid_candles, load_ohlcv


def main() -> None:
    parser = argparse.ArgumentParser(prog="trend-reaper")
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser("download-hyperliquid")
    download.add_argument("--coin", default="ETH")
    download.add_argument("--interval", default="4h")
    download.add_argument("--days", type=int, default=800)
    download.add_argument("--output", required=True)
    backtest = commands.add_parser("backtest")
    backtest.add_argument("--input", required=True)
    backtest.add_argument("--output", required=True)
    args = parser.parse_args()

    if args.command == "download-hyperliquid":
        end_ms = int(time.time() * 1000)
        start_ms = end_ms - args.days * 86_400_000
        frame = fetch_hyperliquid_candles(args.coin, args.interval, start_ms, end_ms)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(output, index_label="timestamp")
        print(json.dumps({"rows": len(frame), "start": str(frame.index.min()), "end": str(frame.index.max())}, indent=2))
        return

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    decisions, trades, summary = simulate(load_ohlcv(args.input), StrategyConfig())
    decisions.to_csv(output / "decisions.csv", index_label="timestamp")
    trades.to_csv(output / "trades.csv", index=False)
    (output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

