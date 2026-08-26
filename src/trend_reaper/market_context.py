from __future__ import annotations

import csv
import io
import json
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from .data import fetch_hyperliquid_candles


FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"


def _fred_series(series: str) -> list[tuple[str, float]]:
    request = urllib.request.Request(
        FRED_CSV_URL.format(series=series),
        headers={"Accept": "text/csv", "User-Agent": "TrendReaper/0.2"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        text = response.read().decode("utf-8-sig")
    rows: list[tuple[str, float]] = []
    for row in csv.DictReader(io.StringIO(text)):
        value = row.get(series)
        if value not in (None, "", "."):
            rows.append((row["observation_date"], float(value)))
    if not rows:
        raise RuntimeError(f"FRED returned no usable {series} observations")
    return rows


def _fred_bundle() -> dict[str, list[tuple[str, float]]]:
    series_names = ("SP500", "VIXCLS", "DGS10")
    request = urllib.request.Request(
        FRED_CSV_URL.format(series=",".join(series_names)),
        headers={"Accept": "text/csv", "User-Agent": "TrendReaper/0.2"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        text = response.read().decode("utf-8-sig")
    result: dict[str, list[tuple[str, float]]] = {name: [] for name in series_names}
    for row in csv.DictReader(io.StringIO(text)):
        for name in series_names:
            value = row.get(name)
            if value not in (None, "", "."):
                result[name].append((row["observation_date"], float(value)))
    missing = [name for name, rows in result.items() if not rows]
    if missing:
        raise RuntimeError(f"FRED returned no usable observations for: {', '.join(missing)}")
    return result


def _yahoo_series(symbol: str) -> list[tuple[str, float]]:
    encoded = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=2y&interval=1d"
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0 TrendReaper/0.2"},
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        payload = json.load(response)
    result = payload["chart"]["result"][0]
    timestamps = result.get("timestamp", [])
    closes = result["indicators"]["quote"][0].get("close", [])
    rows = [
        (datetime.fromtimestamp(timestamp, timezone.utc).date().isoformat(), float(close))
        for timestamp, close in zip(timestamps, closes, strict=False)
        if close is not None
    ]
    if not rows:
        raise RuntimeError(f"Yahoo returned no usable {symbol} observations")
    return rows


def _traditional_bundle() -> dict[str, list[tuple[str, float]]]:
    symbols = {"SP500": "^GSPC", "VIXCLS": "^VIX", "DGS10": "^TNX"}
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {name: executor.submit(_yahoo_series, symbol) for name, symbol in symbols.items()}
        return {name: future.result() for name, future in futures.items()}


def _change(values: list[float], periods: int) -> float | None:
    if len(values) <= periods or values[-periods - 1] == 0:
        return None
    return values[-1] / values[-periods - 1] - 1


def _btc_context(now: datetime) -> dict[str, Any]:
    frame = fetch_hyperliquid_candles(
        "BTC",
        "4h",
        int((now - timedelta(days=100)).timestamp() * 1000),
        int(now.timestamp() * 1000),
    )
    close = frame["close"].astype(float)
    if len(close) < 200:
        raise RuntimeError(f"BTC context requires 200 4h candles; received {len(close)}")
    ema50 = close.ewm(span=50, adjust=False).mean().iloc[-1]
    ema200 = close.ewm(span=200, adjust=False).mean().iloc[-1]
    return {
        "observed_at": frame.index[-1].isoformat(),
        "price": float(close.iloc[-1]),
        "return_24h": _change(close.tolist(), 6),
        "return_7d": _change(close.tolist(), 42),
        "ema50_4h": float(ema50),
        "ema200_4h": float(ema200),
        "ema_regime": "bull" if ema50 > ema200 else "bear",
    }


def _sp500_context(rows: list[tuple[str, float]]) -> dict[str, Any]:
    values = [value for _, value in rows]
    sma50 = sum(values[-50:]) / 50 if len(values) >= 50 else None
    sma200 = sum(values[-200:]) / 200 if len(values) >= 200 else None
    return {
        "observed_at": rows[-1][0],
        "close": values[-1],
        "return_1d": _change(values, 1),
        "return_5d": _change(values, 5),
        "sma50": sma50,
        "sma200": sma200,
        "sma_regime": (
            "bull" if sma50 is not None and sma200 is not None and sma50 > sma200 else "bear"
        ) if sma200 is not None else None,
    }


def _level_context(rows: list[tuple[str, float]], change_periods: int) -> dict[str, Any]:
    values = [value for _, value in rows]
    return {
        "observed_at": rows[-1][0],
        "level": values[-1],
        f"change_{change_periods}d": _change(values, change_periods),
    }


def _can_reuse_traditional(previous: dict[str,Any] | None,captured: datetime,cache_hours: int) -> bool:
    if not previous:
        return False
    try:
        refreshed=datetime.fromisoformat(previous["traditional_refreshed_at"])
        return captured-refreshed<timedelta(hours=cache_hours)
    except (KeyError,TypeError,ValueError):
        # Older snapshots did not distinguish collection time from the time the
        # traditional feed was actually refreshed; force one clean refresh.
        return False


def collect_market_context(
    now: datetime | None = None,
    previous: dict[str, Any] | None = None,
    traditional_cache_hours: int = 6,
) -> dict[str, Any]:
    captured = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    context: dict[str, Any] = {"captured_at": captured.isoformat(), "errors": {}}

    reuse_traditional = _can_reuse_traditional(previous,captured,traditional_cache_hours)

    with ThreadPoolExecutor(max_workers=2 if not reuse_traditional else 1) as executor:
        btc_future = executor.submit(_btc_context, captured)
        traditional_future = None if reuse_traditional else executor.submit(_traditional_bundle)
        try:
            context["btc"] = btc_future.result()
        except Exception as exc:
            context["btc"] = None
            context["errors"]["btc"] = str(exc)
        if reuse_traditional:
            for name in ("sp500", "vix", "us10y"):
                context[name] = previous.get(name)
            context["traditional_refreshed_at"]=previous.get("traditional_refreshed_at")
        else:
            try:
                traditional = traditional_future.result()
                context["sp500"] = {"source": "yahoo:^GSPC", **_sp500_context(traditional["SP500"])}
                context["vix"] = {"source": "yahoo:^VIX", **_level_context(traditional["VIXCLS"], 1)}
                context["us10y"] = {"source": "yahoo:^TNX", **_level_context(traditional["DGS10"], 5)}
                context["traditional_refreshed_at"]=captured.isoformat()
            except Exception as exc:  # preserve the crypto snapshot if traditional feeds are unavailable
                for name in ("sp500", "vix", "us10y"):
                    context[name] = None
                    context["errors"][name] = str(exc)
                context["traditional_refreshed_at"]=None
    return context


def context_json(context: dict[str, Any]) -> str:
    return json.dumps(context, separators=(",", ":"), sort_keys=True)
