# AssetFeed market mood

An optional indicator that puts the [AssetFeed](https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=backtest-kit) Sentiment Index
of the whole market next to your price readings. The index runs from 0 (very bearish) to 100 (very
bullish), one value per day, and describes what people are saying. It is not a price and not a trading
signal. It is the same value for every ticker.

| Column | Contents |
|---|---|
| `af_mood` | the index |
| `af_mood_ch` | change from the day before |
| `AF_MOOD_STATE` | the API's own label, for example `Neutral` |

## Use

It is off until you list this folder. In `kit.toml`:

```toml
plugin_dirs = ["plugins/assetfeed"]
```

Get an [API key](https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=backtest-kit), put it in the `ASSETFEED_API_KEY` environment variable
and download the latest days:

```bash
uv run python plugins/assetfeed/indicators/assetfeed_mood.py
```

Then add `"assetfeed_mood"` to `indicators` in a study's `study.toml`. After the study has run,
`uv run kit columns <study>` lists the new columns (`h1_af_mood`, `D_af_mood`, ...).

## What to expect

- One download brings at most the last 7 days, and the newest of them can be two days old.
- Downloads are added to `data/assetfeed/market_mood.csv`. Run it at least once a week to build an
  unbroken history. Days you never downloaded stay empty.
- A bar reads the value dated two days before its close (UTC date), so a study never sees a value
  earlier than you would have.
- With only a few weeks saved, almost all of your history has no value. The columns are then useful for
  looking at recent bars, not for judging an idea.

The download is the only request: `GET /api/v2/get_market_index?days=7`. The indicator itself reads the
saved file.
