from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from observe import normalize, qualify


def fixture():
    policy=json.loads((Path(__file__).parent/"policy.json").read_text(encoding="utf-8"))
    now=datetime(2026,11,9,15,0,tzinfo=timezone.utc)
    records=[]
    for symbol in policy["symbols"]:
        common=dict(symbol=symbol,identity_verified=True,time_semantics_verified=True,real_time_verified=True,event_time_utc=now.isoformat(),received_at_utc=now.isoformat())
        records.append(dict(**common,kind="quote",bid=100,ask=100.01,bid_size=200,ask_size=200,size_units_verified=True,coverage="NBBO"))
        records.append(dict(**common,kind="iiv",value=100.005,value_basis="intraday_indicative_value"))
    return policy,now,records


def test_complete_data_can_only_qualify_for_readonly_analysis():
    p,now,r=fixture()
    result=qualify(r,p,now)
    assert result["data_gate_pass"]
    assert result["actionable"] is False
    assert result["executed"] is False
    assert result["realized_pnl"] is None


@pytest.mark.parametrize("field,value",[("identity_verified",False),("time_semantics_verified",False),("real_time_verified",False),("size_units_verified",False),("ask",float("inf")),("bid_size",0),("ask",99),("coverage","IEX_only")])
def test_bad_quote_or_missing_provenance_cannot_pass(field,value):
    p,now,r=fixture()
    r[0][field]=value
    assert not qualify(r,p,now)["data_gate_pass"]


def test_stale_quote_does_not_become_fresh_when_downloaded_now():
    p,now,r=fixture()
    r[0]["event_time_utc"]=(now-timedelta(minutes=15)).isoformat()
    r[0]["received_at_utc"]=now.isoformat()
    assert "SPY:quote:STALE" in qualify(r,p,now)["blocking_reasons"]


def test_individually_fresh_quotes_can_fail_pair_synchronization():
    p,now,r=fixture()
    r[0]["event_time_utc"]=(now-timedelta(seconds=1.5)).isoformat()
    result=qualify(r,p,now)
    assert "PAIR:QUOTE_TIME_SKEW" in result["blocking_reasons"]
    assert "SPY:quote:STALE" not in result["blocking_reasons"]


def test_future_clock_and_naive_timestamp_fail():
    p,now,r=fixture()
    r[0]["event_time_utc"]=(now+timedelta(seconds=1)).isoformat()
    assert "SPY:quote:FUTURE_CLOCK" in qualify(r,p,now)["blocking_reasons"]
    r[0]["event_time_utc"]="2026-11-09T15:00:00"
    assert "SPY:quote:EVENT_TIME_UNVERIFIED" in qualify(r,p,now)["blocking_reasons"]


def test_end_of_day_nav_is_not_intraday_value():
    p,now,r=fixture()
    r[1]["value_basis"]="previous_day_nav"
    assert "SPY:iiv:WRONG_VALUE_BASIS" in qualify(r,p,now)["blocking_reasons"]


def test_last_trade_chart_cannot_be_promoted_to_bid_ask():
    p,now,r=fixture()
    source=p["sources"][0]
    payload=dict(chart=dict(result=[dict(meta=dict(symbol="SPY",instrumentType="ETF",regularMarketPrice=100,regularMarketTime=now.timestamp(),bid=99,ask=101))]))
    out=normalize(payload,source,now.isoformat())
    assert out[0]["kind"]=="last_trade"
    assert out[0]["event_time_utc"] is None
    assert not qualify(out,p,now)["data_gate_pass"]


def test_wrong_fund_name_cannot_be_accepted_based_on_ticker():
    p,now,r=fixture()
    source=p["sources"][2]
    payload=dict(chart=dict(result=[dict(meta=dict(symbol="^SPY-IV",instrumentType="INDEX",longName="Northern Trust Quality Dividend",regularMarketPrice=100,regularMarketTime=now.timestamp()))]))
    out=normalize(payload,source,now.isoformat())[0]
    assert out["identity_verified"] is False
    assert out["identity_issue"]=="PROVIDER_NAME_REFERS_TO_ANOTHER_FUND"
    result=qualify([out],p,now)
    assert "SPY:iiv:EVENT_TIME_UNVERIFIED" in result["blocking_reasons"]
    assert not result["data_gate_pass"]


def test_duplicate_source_cannot_silently_select_favorable_quote():
    p,now,r=fixture()
    r.append(deepcopy(r[0]))
    assert "SPY:quote:MISSING_OR_AMBIGUOUS_RECORD" in qualify(r,p,now)["blocking_reasons"]
