from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "research" / "top300_multisource" / "panel_close_aligned_funding_60d.pkl"
OUTPUT = ROOT / "data" / "research" / "major_trend_historical_features.json"


def pct(values: pd.Series) -> float | None:
    values = values.dropna()
    return float((values > 0).mean() * 100) if len(values) else None


def main() -> None:
    panel = pd.read_pickle(SOURCE).sort_values(["coin_id", "timestamp"]).copy()
    grouped = panel.groupby("coin_id", sort=False)
    panel["change1h"] = grouped["cg_price"].pct_change(1, fill_method=None) * 100
    panel["change24h"] = grouped["cg_price"].pct_change(24, fill_method=None) * 100
    panel["change7d"] = grouped["cg_price"].pct_change(168, fill_method=None) * 100
    for source, output in (("cg_volume", "cgVolumeHigh"), ("quote_volume", "bnVolumeHigh"), ("hl_volume", "hlVolumeHigh")):
        baseline = grouped[source].transform(lambda s: s.rolling(168, min_periods=24).median().shift(1))
        panel[output] = (panel[source] > baseline).astype(float)
        panel.loc[baseline.isna() | panel[source].isna(), output] = np.nan

    rows = []
    for timestamp, block in panel.groupby("timestamp", sort=True):
        c24 = block["change24h"].dropna()
        absolute = c24.abs().sort_values(ascending=False)
        top50 = block.loc[block["market_cap_rank"] <= 50, "change24h"]
        mid = block.loc[(block["market_cap_rank"] > 50) & (block["market_cap_rank"] <= 200), "change24h"]
        btc = block.loc[block["coin_id"] == "bitcoin", ["cg_price", "change24h"]]
        cap_total=block.loc[block["change24h"].notna(),"market_cap"].sum(); volume_total=block.loc[block["change24h"].notna(),"cg_volume"].sum()
        cap_positive=block.loc[block["change24h"]>0,"market_cap"].sum(); volume_positive=block.loc[block["change24h"]>0,"cg_volume"].sum()
        def bool_pct(field: str) -> float | None:
            values = block[field].dropna()
            return float(values.astype(bool).mean() * 100) if len(values) else None
        row = {
            "capturedAt": timestamp.isoformat(), "breadth1h": pct(block["change1h"]), "breadth24h": pct(c24), "breadth7d": pct(block["change7d"]),
            "median1h": float(block["change1h"].median()) if block["change1h"].notna().any() else None,
            "median24h": float(c24.median()) if len(c24) else None, "median7d": float(block["change7d"].median()) if block["change7d"].notna().any() else None,
            "dispersion24h": float(c24.std(ddof=0)) if len(c24)>1 else None,
            "top50Breadth24h": pct(top50), "midCapBreadth24h": pct(mid),
            "largeMidDivergence": (pct(top50) or 0)-(pct(mid) or 0),
            "moveConcentrationTop10": float(absolute.iloc[:10].sum()/absolute.sum()) if absolute.sum()>0 else None,
            "marketCapWeightedBreadth24h":float(100*cap_positive/cap_total) if cap_total else None,"volumeWeightedBreadth24h":float(100*volume_positive/volume_total) if volume_total else None,
            "cgVolumeBreadth": bool_pct("cgVolumeHigh"), "binanceVolumeBreadth": bool_pct("bnVolumeHigh"), "hlVolumeBreadth": bool_pct("hlVolumeHigh"),
            "takerBuyBreadth": pct(block["taker_buy_share"]-0.5),
            "medianFunding": float(block["hl_funding"].median()) if block["hl_funding"].notna().any() else None,
            "positiveFundingShare": pct(block["hl_funding"]), "medianPremium": float(block["hl_premium"].median()) if block["hl_premium"].notna().any() else None,
            "btcPrice": float(btc.iloc[0]["cg_price"]) if len(btc) else None, "btcReturn24h": float(btc.iloc[0]["change24h"]) if len(btc) else None,
            "assets": int(block["coin_id"].nunique()), "source": "historical_reconstruction",
        }
        rows.append({key: (None if isinstance(value, float) and not np.isfinite(value) else value) for key, value in row.items()})
    for index,row in enumerate(rows):
        row["breadthAcceleration6h"] = row["breadth24h"]-rows[index-6]["breadth24h"] if index>=6 and row["breadth24h"] is not None and rows[index-6]["breadth24h"] is not None else None
        volumes=[row[k] for k in ("cgVolumeBreadth","binanceVolumeBreadth","hlVolumeBreadth") if row.get(k) is not None]
        row["priceVolumeDivergence"] = row["breadth24h"]-sum(volumes)/len(volumes) if volumes and row["breadth24h"] is not None else None
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({"schemaVersion":1,"source":str(SOURCE.relative_to(ROOT)),"rows":rows},separators=(",",":"),allow_nan=False),encoding="utf-8")
    print(json.dumps({"rows":len(rows),"start":rows[0]["capturedAt"],"end":rows[-1]["capturedAt"],"output":str(OUTPUT)},indent=2))


if __name__ == "__main__":
    main()
