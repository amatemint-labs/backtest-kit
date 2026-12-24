"""AssetFeed market mood — plug-in indicator. Off unless this folder is listed in `plugin_dirs`.

Adds the AssetFeed Sentiment Index of the whole market (0 very bearish .. 100 very bullish, one
value per UTC day) beside your price readings. See plugins/assetfeed/README.md.

Two halves:
  * run this file to download the latest days into data/assetfeed/market_mood.csv (the only request)
  * the indicator reads that file; compute() never touches the network

Port notes (no Pine source; data from https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=backtest-kit):
  af_mood        value dated two days before the bar's close (UTC date). The latest point can be that
                 late, so a study sees no more than you could have seen at that moment.
  af_mood_ch     that value minus the one for the day before it
  af_mood_label  the API's own label for that value ("nan" when there is none, as in Indicator.zones)
  A day that was never downloaded is left empty, not carried forward.
"""
import os

import httpx
import numpy as np
import pandas as pd

from kit import config
from kit.plugin import Indicator

URL = "https://api.assetfeed.com/api/v2/get_market_index"
DAYS = 7
LAG = pd.Timedelta(days=2)
COLUMNS = ["day", "value", "label"]


def cache_file():
    return config.load().data_dir / "assetfeed" / "market_mood.csv"


def load() -> pd.DataFrame:
    """The downloaded days, oldest first."""
    f = cache_file()
    if not f.exists():
        return pd.DataFrame(columns=COLUMNS)
    d = pd.read_csv(f, encoding="utf-8")
    d["day"] = pd.to_datetime(d["day"]).dt.date
    return d


def fetch(transport: httpx.BaseTransport | None = None) -> pd.DataFrame:
    """Download the last 7 days and merge them into the cache. Returns what is now saved."""
    key = os.environ.get("ASSETFEED_API_KEY")
    if not key:
        raise SystemExit("Set the ASSETFEED_API_KEY environment variable first.")
    try:
        with httpx.Client(transport=transport, timeout=30) as http:
            r = http.get(URL, params={"days": DAYS}, headers={"Authorization": f"Bearer {key}"})
        body = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise SystemExit(f"AssetFeed request failed: {type(e).__name__}: {e}") from None
    if r.status_code != 200 or not body.get("success"):
        raise SystemExit(f"AssetFeed answered {r.status_code}: {(body.get('error') or {}).get('message', 'no details')}")

    new = pd.DataFrame([{"day": pd.Timestamp(p["day"]).date(), "value": p["value"], "label": p["label"]}
                        for p in body["data"]["series"] if p["value"] is not None], columns=COLUMNS)
    old = load()
    parts = [d for d in (old, new) if len(d)]
    if not parts:
        return old
    out = pd.concat(parts).drop_duplicates("day", keep="last").sort_values("day").reset_index(drop=True)
    f = cache_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    out.to_csv(tmp, index=False, encoding="utf-8")
    tmp.replace(f)
    return out


class AssetFeedMood(Indicator):
    name = "assetfeed_mood"
    version = "AssetFeed market mood v1 (two days behind the bar)"

    def compute(self, bars, ctx):
        saved = load().set_index("day")
        day = (bars.ts.dt.tz_convert("UTC") - LAG).dt.date
        value = saved.value.reindex(day).to_numpy(float)
        before = saved.value.reindex(day - pd.Timedelta(days=1)).to_numpy(float)
        label = saved.label.reindex(day).fillna("nan").to_numpy(object)
        return {"af_mood": value, "af_mood_ch": value - before,
                "af_mood_label": label}

    def readings(self, out, bars):
        return {"af_mood": out["af_mood"].to_numpy(float),
                "af_mood_ch": out["af_mood_ch"].to_numpy(float),
                "AF_MOOD_STATE": out["af_mood_label"].to_numpy(object)}


if __name__ == "__main__":
    days = fetch()
    if len(days):
        print(f"{len(days)} days of market mood saved, {days.day.iloc[0]} .. {days.day.iloc[-1]}, in {cache_file()}")
    else:
        print("AssetFeed returned no values for these days; nothing saved.")
