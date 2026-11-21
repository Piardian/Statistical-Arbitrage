import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from research import features, simulate, parse_chart


def sample():
    cfg = json.loads((Path(__file__).parent / "protocol.json").read_text())
    cfg.update(lookback_sessions=5, entry_z=2, stop_z=10, max_holding_sessions=3)
    idx = pd.bdate_range("2024-01-01", periods=16)
    x = pd.DataFrame(dict(open=100., close=100., dividend=0., total_return_index=1.), index=idx)
    # Small oscillation forms a finite baseline; day six is an entry signal.
    ratio = np.array([0., .001, -.001, .001, -.001, .004, .004, .004, .004, .004, .004, .004, .004, .004, .004, .004])
    y = x.copy()
    y["total_return_index"] = np.exp(ratio)
    y["open"] = 100*np.exp(ratio)
    y["close"] = y.open
    return cfg, y, x


def test_future_changes_do_not_change_past_signals():
    cfg, y, x = sample()
    before = features(y, x, 5)
    y.loc[y.index[9]:, "total_return_index"] *= 2
    after = features(y, x, 5)
    pd.testing.assert_frame_equal(before.iloc[:9], after.iloc[:9])
    # Current close cannot enter its own rolling mean/dispersion.
    assert before.iloc[5]["mean"] == pytest.approx(np.log(y.total_return_index.iloc[:5]).mean())


def test_entry_is_next_session_and_size_uses_open():
    cfg, y, x = sample()
    summary, trades, _ = simulate(y, x, cfg, "2024-01-01", "2024-02-01")
    t = trades[0]
    assert t["signal_date"] == str(y.index[5].date())
    assert t["entry_date"] == str(y.index[6].date())
    assert abs(t["qy"]) == pytest.approx(5000/y.open.iloc[6])
    assert t["exit_date"] > t["exit_signal_date"]
    assert summary["closed_trades"] > 0


def test_cashflow_cost_identity_and_stress():
    cfg, y, x = sample()
    y.loc[y.index[7], "dividend"] = .2
    x.loc[x.index[7], "dividend"] = .1
    # Y is short; its distribution costs money; X is long.
    s1, trades1, _ = simulate(y, x, cfg, "2024-01-01", "2024-02-01", 1)
    s2, trades2, _ = simulate(y, x, cfg, "2024-01-01", "2024-02-01", 2)
    for t in trades1:
        assert t["net_pnl"] == pytest.approx(t["raw_price_pnl"] + t["dividend_pnl"] - t["commission"] - t["slippage"] - t["borrow"])
    assert trades1[0]["dividend_pnl"] == pytest.approx(trades1[0]["qy"]*.2 + trades1[0]["qx"]*.1)
    assert s2["realized_net_usd"] < s1["realized_net_usd"]
    assert len(trades1) == len(trades2)


def test_entry_exdate_has_no_entitlement_but_exit_exdate_does():
    cfg, y, x = sample()
    _, baseline, _ = simulate(y, x, cfg, "2024-01-01", "2024-02-01")
    t = baseline[0]
    y.loc[pd.Timestamp(t["entry_date"]), "dividend"] = 10
    y.loc[pd.Timestamp(t["exit_date"]), "dividend"] = .3
    _, trades, _ = simulate(y, x, cfg, "2024-01-01", "2024-02-01")
    assert trades[0]["dividend_pnl"] == pytest.approx(t["qy"] * .3)


def test_no_fake_end_of_period_liquidation():
    cfg, y, x = sample()
    s, trades, _ = simulate(y, x, cfg, "2024-01-01", str(y.index[6].date()))
    assert s["open_positions"] == 1
    assert trades == []
    assert s["realized_net_usd"] == 0
    assert s["unrealized_net_usd"] < 0


def test_borrow_uses_calendar_days_over_weekend():
    cfg, y, x = sample()
    cfg["max_holding_sessions"] = 5
    _, trades, _ = simulate(y, x, cfg, "2024-01-01", "2024-02-01")
    t = trades[0]
    days = (pd.Timestamp(t["exit_date"])-pd.Timestamp(t["entry_date"])).days
    assert days > t["holding_sessions"]
    assert t["borrow"] == pytest.approx(5000 * cfg["short_borrow_annual"] * days / 365)


def test_same_close_price_change_cannot_change_earlier_execution():
    cfg, y, x = sample()
    _, before, _ = simulate(y, x, cfg, "2024-01-01", "2024-02-01")
    y.loc[y.index[6], "close"] *= 1.5
    _, after, _ = simulate(y, x, cfg, "2024-01-01", "2024-02-01")
    assert before[0]["entry_y"] == after[0]["entry_y"]
    assert before[0]["qy"] == after[0]["qy"]


@pytest.mark.parametrize("problem", ["duplicate", "missing", "bad_ohlc", "identity", "split"])
def test_invalid_provider_data_is_rejected(problem):
    cfg, _, _ = sample()
    dates = pd.bdate_range("2018-01-02", "2026-11-06", tz="America/New_York") + pd.Timedelta(hours=9, minutes=30)
    stamps = [int(d.timestamp()) for d in dates]
    q = {k: [100.] * len(dates) for k in ("open", "high", "low", "close", "volume")}
    r = dict(meta=dict(symbol="SPY", currency="USD", instrumentType="ETF", exchangeTimezoneName="America/New_York"), timestamp=stamps, indicators=dict(quote=[q]), events={})
    if problem == "duplicate":
        stamps[1] = stamps[0]
    elif problem == "missing":
        q["close"][1] = None
    elif problem == "bad_ohlc":
        q["high"][1] = 90
    elif problem == "identity":
        r["meta"]["currency"] = "EUR"
    elif problem == "split":
        r["events"]["splits"] = {"event": {"numerator": 2}}
    with pytest.raises(ValueError):
        parse_chart(dict(chart=dict(result=[r], error=None)), "SPY", cfg)
