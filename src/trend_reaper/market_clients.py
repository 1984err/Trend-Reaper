from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any


def _json_request(url: str, *, headers: dict[str, str] | None = None, body: dict[str, Any] | None = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request_headers = {"Accept": "application/json", "User-Agent": "TrendReaper/0.1", **(headers or {})}
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url,
        data=data,
        headers=request_headers,
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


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


def fetch_hyperliquid_perp_markets() -> list[dict[str, Any]]:
    dex_payload = _json_request("https://api.hyperliquid.xyz/info", body={"type": "perpDexs"})
    dex_names = [""] + [item["name"] for item in dex_payload if isinstance(item, dict) and item.get("name")]
    records: list[dict[str, Any]] = []
    for dex_name in dex_names:
        market_group = _json_request(
            "https://api.hyperliquid.xyz/info", body={"type": "metaAndAssetCtxs", "dex": dex_name}
        )
        if not isinstance(market_group, list) or len(market_group) != 2 or not isinstance(market_group[0], dict):
            continue
        meta, contexts = market_group
        universe = meta.get("universe", [])
        for asset, context in zip(universe, contexts, strict=False):
            if asset.get("isDelisted"):
                continue
            coin = asset["name"]
            dex, symbol = coin.split(":", 1) if ":" in coin else ("", coin)
            records.append(
                {
                    "coin": coin,
                    "dex": dex,
                    "symbol": symbol,
                    "max_leverage": asset.get("maxLeverage"),
                    "mark_price": context.get("markPx"),
                    "mid_price": context.get("midPx"),
                    "previous_day_price": context.get("prevDayPx"),
                    "day_notional_volume": context.get("dayNtlVlm"),
                    "open_interest": context.get("openInterest"),
                    "funding": context.get("funding"),
                    "premium": context.get("premium"),
                }
            )
    return records
