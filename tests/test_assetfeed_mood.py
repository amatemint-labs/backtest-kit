"""plugins/assetfeed: the market mood column, with the API mocked (no network, no real key)."""
import importlib.util
from datetime import date, timedelta
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import pytest

from kit import config, plugin
from kit.check import check_indicator
from kit.data import synthetic

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "plugins" / "assetfeed" / "indicators" / "assetfeed_mood.py"

spec = importlib.util.spec_from_file_location("assetfeed_mood_under_test", SOURCE)
mood = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mood)

# Seven days ending the day before yesterday, which is how late the latest point can be.
DAYS = [date.today() - timedelta(days=n) for n in range(8, 1, -1)]
VALUES = [40, 43, 41, 50, 58, 55, 61]
LABELS = ["Neutral", "Neutral", "Neutral", "Neutral", "Bullish", "Neutral", "Bullish"]


def answer(days=DAYS, values=VALUES, labels=LABELS):
    series = [{"day": d.isoformat(), "value": v, "label": lb} for d, v, lb in zip(days, values, labels)]
    return {"success": True, "data": {"name": "AssetFeed Sentiment Index", "scope": "market", "series": series}, "meta": None}


def mock(body, status=200, sent=None):
    def handle(request):
        if sent is not None:
            sent.append(request)
        return httpx.Response(status, json=body)
    return httpx.MockTransport(handle)


def bars_on(days, hour=16):
    """Flat bars closing at `hour`:00 New York on each day."""
    ts = pd.Series([pd.Timestamp(d.isoformat()).tz_localize(config.TZ) + pd.Timedelta(hours=hour) for d in days])
    return pd.DataFrame({"ts": ts, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0})


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("KIT_DATA", str(tmp_path))
    monkeypatch.setenv("ASSETFEED_API_KEY", "test-key")
    return tmp_path


def test_fetch_asks_for_seven_days_of_the_whole_market_with_the_key_in_a_header(data_dir):
    sent = []
    mood.fetch(transport=mock(answer(), sent=sent))
    assert len(sent) == 1
    r = sent[0]
    assert (r.method, r.url.host, r.url.path) == ("GET", "api.assetfeed.com", "/api/v2/get_market_index")
    assert dict(r.url.params) == {"days": "7"}
    assert r.headers["Authorization"] == "Bearer test-key"
    assert mood.load()["day"].tolist() == DAYS


def test_fetching_again_keeps_older_days_and_takes_the_newer_value(data_dir):
    older = [DAYS[0] - timedelta(days=1), DAYS[0]]
    mood.fetch(transport=mock(answer(older, [30, 31], ["Bearish", "Bearish"])))
    mood.fetch(transport=mock(answer()))
    saved = mood.load()
    assert saved["day"].tolist() == [older[0], *DAYS]
    assert saved["value"].tolist() == [30, *VALUES]        # DAYS[0] was 31, the later answer says 40


def test_days_without_a_value_are_not_saved(data_dir):
    mood.fetch(transport=mock(answer(values=[40, None, 41, 50, 58, 55, 61])))
    assert mood.load()["day"].tolist() == [DAYS[0], *DAYS[2:]]


def test_no_key_means_no_request(data_dir, monkeypatch):
    monkeypatch.delenv("ASSETFEED_API_KEY")
    sent = []
    with pytest.raises(SystemExit, match="ASSETFEED_API_KEY"):
        mood.fetch(transport=mock(answer(), sent=sent))
    assert sent == []


def test_an_api_error_is_reported_and_saves_nothing(data_dir):
    body = {"success": False, "error": {"code": "too_many_requests", "message": "Too many requests."}}
    with pytest.raises(SystemExit, match="429.*Too many requests"):
        mood.fetch(transport=mock(body, status=429))
    assert mood.load().empty


def test_a_bar_reads_the_value_dated_two_days_before_it(data_dir):
    mood.fetch(transport=mock(answer()))
    # bars from DAYS[0] up to today: 9 bars, the first two are older than any usable value
    days = [DAYS[0] + timedelta(days=n) for n in range(9)]
    out = mood.AssetFeedMood().compute(bars_on(days), None)
    nan = np.nan
    np.testing.assert_array_equal(out["af_mood"], [nan, nan, 40, 43, 41, 50, 58, 55, 61])
    # change on the previous day, by hand: 43-40, 41-43, 50-41, 58-50, 55-58, 61-55; the first day has none
    np.testing.assert_array_equal(out["af_mood_ch"], [nan, nan, nan, 3, -2, 9, 8, -3, 6])
    assert list(out["af_mood_label"])[2:] == LABELS
    assert list(out["af_mood_label"])[:2] == ["nan", "nan"]


def test_a_day_that_never_arrived_is_empty_not_carried_forward(data_dir):
    mood.fetch(transport=mock(answer()))
    later = [date.today() + timedelta(days=n) for n in (1, 30)]
    out = mood.AssetFeedMood().compute(bars_on(later), None)
    assert np.isnan(out["af_mood"]).all() and np.isnan(out["af_mood_ch"]).all()


def test_the_cut_is_on_the_utc_date(data_dir):
    mood.fetch(transport=mock(answer()))
    # 21:00 New York on DAYS[1] is already DAYS[2] in UTC, so DAYS[0] is two days back
    out = mood.AssetFeedMood().compute(bars_on([DAYS[1]], hour=21), None)
    assert out["af_mood"].tolist() == [40]


def test_readings_name_the_state(data_dir):
    mood.fetch(transport=mock(answer()))
    ind = mood.AssetFeedMood()
    bars = bars_on([DAYS[0], DAYS[6]])
    r = ind.readings(pd.DataFrame(ind.compute(bars, None)), bars)
    assert set(r) == {"af_mood", "af_mood_ch", "AF_MOOD_STATE"}
    assert r["AF_MOOD_STATE"].tolist() == ["nan", "Bullish"]


def test_off_by_default_and_passes_check_indicator_when_listed(data_dir, monkeypatch, tmp_path_factory):
    monkeypatch.delenv("KIT_PLUGINS", raising=False)
    assert "assetfeed_mood" not in plugin.registry(refresh=True)
    monkeypatch.setenv("KIT_PLUGINS", str(SOURCE.parents[1]))
    root = tmp_path_factory.mktemp("kitroot")
    s = config.Settings(root=root, data_dir=root / "data", studies_dir=root / "studies")
    synthetic.ensure(s.data_dir / "synthetic", s.timeframes, log=lambda m: None)
    try:
        r = check_indicator(s, "assetfeed_mood", ("1h", "1D"), log=lambda m: None)
        assert r["passed"], r["checks"]
    finally:
        monkeypatch.delenv("KIT_PLUGINS")
        plugin.registry(refresh=True)
