from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


def _json_request(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    max_attempts: int = 4,
) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request_headers = {"Accept": "application/json", "User-Agent": "TrendReaper/0.1", **(headers or {})}
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    for attempt in range(1, max_attempts + 1):
        request = urllib.request.Request(
            url,
            data=data,
            headers=request_headers,
            method="POST" if body is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            retryable = exc.code in (408, 425, 429) or 500 <= exc.code < 600
            if not retryable or attempt == max_attempts:
                raise
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            delay = float(retry_after) if retry_after and retry_after.isdigit() else 2 ** attempt
        except (urllib.error.URLError, TimeoutError):
            if attempt == max_attempts:
                raise
            delay = 2 ** attempt
        time.sleep(min(delay, 15))

    raise RuntimeError("JSON request exhausted its retry attempts")


def fetch_coingecko_markets(api_key: str, pages: int = 4, per_page: int = 250) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for page in range(1, pages + 1):
        query = urllib.parse.urlencode(
            {
                "vs_currency": "usd",
                "order": "market_cap_desc",
                "per_page": per_page,
                "page": page,
                "sparkline": "false",
                "price_change_percentage": "1h,24h,7d",
                "locale": "en",
            }
        )
        payload = _json_request(
            f"https://api.coingecko.com/api/v3/coins/markets?{query}",
            headers={"x-cg-demo-api-key": api_key},
        )
        records.extend(payload)
    return records


def fetch_coingecko_markets_by_ids(api_key: str, coin_ids: list[str]) -> list[dict[str, Any]]:
    """Refresh the known matched universe in one low-cost request."""
    if not coin_ids:
        return []
    query = urllib.parse.urlencode({
        "vs_currency": "usd", "ids": ",".join(sorted(set(coin_ids))),
        "order": "market_cap_desc", "per_page": 250, "page": 1,
        "sparkline": "false", "price_change_percentage": "1h,24h,7d", "locale": "en",
    })
    return _json_request(
        f"https://api.coingecko.com/api/v3/coins/markets?{query}",
        headers={"x-cg-demo-api-key": api_key},
    )


def fetch_hyperliquid_perp_markets() -> list[dict[str, Any]]:
    # Crypto research explicitly excludes HIP-3/sub-exchange markets, so query
    # only Hyperliquid's primary perpetual universe. This reduces the hourly
    # collector from one request per DEX group to a single info request.
    market_group = _json_request(
        "https://api.hyperliquid.xyz/info", body={"type": "metaAndAssetCtxs"}
    )
    records: list[dict[str, Any]] = []
    if not isinstance(market_group, list) or len(market_group) != 2 or not isinstance(market_group[0], dict):
        return records
    meta, contexts = market_group
    for asset, context in zip(meta.get("universe", []), contexts, strict=False):
        if asset.get("isDelisted"):
            continue
        coin = asset["name"]
        records.append(
            {
                "coin": coin, "dex": "", "symbol": coin,
                "max_leverage": asset.get("maxLeverage"),
                "mark_price": context.get("markPx"), "mid_price": context.get("midPx"),
                "previous_day_price": context.get("prevDayPx"),
                "day_notional_volume": context.get("dayNtlVlm"),
                "open_interest": context.get("openInterest"), "funding": context.get("funding"),
                "premium": context.get("premium"),
            }
        )
    return records


def fetch_binance_spot_tickers() -> list[dict[str, Any]]:
    """Fetch the complete public spot 24h ticker block in one request."""
    payload = _json_request("https://api.binance.com/api/v3/ticker/24hr")
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict) and str(item.get("symbol", "")).endswith("USDT")]
