from datetime import datetime,timezone
import json
import math
from pathlib import Path

import pytest

from shadow import Shadow


BASE=datetime(2026,11,9,15,0,tzinfo=timezone.utc).timestamp()


def quotes(t,ratio=0.,ivv_size=40,event=None,spread=.001):
    result=[]
    for s,mid,size in [("SPY",100*math.exp(ratio),40),("IVV",100.,ivv_size)]:
        result.append(dict(symbol=s,valid_quote=True,bid=mid-spread/2,ask=mid+spread/2,bid_size_shares=size,ask_size_shares=size,size_units_verified=True,provider_time_utc=datetime.fromtimestamp(event if event is not None else t,timezone.utc).isoformat()))
    return result


def ready(tmp_path):
    rules=json.loads((Path(__file__).parent/"shadow_rules.json").read_text(encoding="utf-8"))
    rules["lookback_observations"]=5
    book=Shadow(tmp_path/"shadow.sqlite",rules)
    book.start(BASE)
    for i,r in enumerate([0.,.0002,-.0002,.0002,-.0002]):
        book.on_quotes(quotes(BASE+i*5,r),BASE+i*5)
    return book


def signal(book):
    t=BASE+25
    book.on_quotes(quotes(t,.0005),t)
    assert book.state["active"] is not None
    assert book.state["active"]["fills"]==[]
    return t


def test_future_fills_cashflow_and_monthly_counter(tmp_path):
    b=ready(tmp_path);t=signal(b)
    b.on_quotes(quotes(t+2,.0005),t+2)
    assert all(b.state["active"]["entry_filled"].values())
    b.on_quotes(quotes(t+4,0),t+4)
    assert b.state["active"]["exit_reason"]=="spread_target"
    b.on_quotes(quotes(t+6,0),t+6)
    a=b.closed()[0]
    assert a["entry_complete"] and a["accounting_complete"]
    assert len(a["fills"])==4
    assert a["net_usd"]==pytest.approx(sum(-f["qty"]*f["price"]-f["fee"] for f in a["fills"])-a["borrow"])
    assert a["fees"]>0 and a["borrow"]>0
    assert all(f["t"]>=t+1 for f in a["fills"])
    assert b.snapshot()["monthly"]["2026-11"]["closed"]==1
    assert b.snapshot()["real_broker_orders_enabled"] is False


def test_quote_older_than_decision_latency_cannot_fill(tmp_path):
    b=ready(tmp_path);t=signal(b)
    b.on_quotes(quotes(t+1.5,.0005,event=t+.5),t+1.5)
    assert b.state["active"]["fills"]==[]
    b.on_quotes(quotes(t+2,.0005),t+2)
    assert len(b.state["active"]["fills"])==2


def test_unhedged_leg_is_not_counted_as_full_pair(tmp_path):
    b=ready(tmp_path);t=signal(b)
    b.on_quotes(quotes(t+2,.0005,ivv_size=1),t+2)
    assert len(b.state["active"]["fills"])==1
    b.on_quotes(quotes(t+5,.0005,ivv_size=1),t+5)
    assert b.state["active"]["exit_reason"]=="hedge_timeout"
    b.on_quotes(quotes(t+7,.0005,ivv_size=1),t+7)
    a=b.closed()[0]
    assert not a["entry_complete"]
    assert a["net_usd"]<0
    assert b.snapshot()["full_pairs"]==0


def test_stale_quotes_do_not_liquidate_position(tmp_path):
    b=ready(tmp_path);t=signal(b)
    b.on_quotes(quotes(t+2,.0005),t+2)
    b.on_quotes(quotes(t+50,.0005,event=t+2),t+50)
    assert b.state["active"] is not None
    assert not b.closed()
    assert b.state["active"]["exit_reason"]=="data_gap"


def test_restart_preserves_risk_and_recovers_on_new_quotes(tmp_path):
    b=ready(tmp_path);t=signal(b)
    b.on_quotes(quotes(t+2,.0005),t+2)
    rules=b.rules
    b.db.close()
    restored=Shadow(tmp_path/"shadow.sqlite",rules)
    assert restored.state["active"] is not None
    restored.on_quotes(quotes(t+4,.0005),t+4)
    assert restored.closed()[0]["exit_reason"]=="restart_recovery"
    assert restored.state["active"] is None


def test_cost_gate_does_not_force_trade_to_fill_counter(tmp_path):
    b=ready(tmp_path);t=BASE+25
    b.on_quotes(quotes(t,.0005,spread=1.),t)
    assert b.state["active"] is None
    assert b.state["reason"]=="PROJECTED_MOVE_DOES_NOT_COVER_COSTS"


def test_current_observation_not_used_in_own_model(tmp_path):
    b=ready(tmp_path)
    previous=list(b.state["history"])
    signal(b)
    assert b.state["active"]["mean"]==pytest.approx(sum(previous)/len(previous))


def test_overnight_accounting_is_pending_not_final_profit(tmp_path):
    b=ready(tmp_path);t=signal(b)
    b.on_quotes(quotes(t+2,.0005),t+2)
    b.on_quotes(quotes(t+86400,.0005),t+86400)
    b.on_quotes(quotes(t+86402,.0005),t+86402)
    assert not b.closed()[0]["accounting_complete"]
    assert b.snapshot()["pending_accounting"]==1
    assert b.snapshot()["net_usd"]==0


def test_entry_timeout_without_fills_is_not_a_trade(tmp_path):
    b=ready(tmp_path);t=signal(b)
    b.on_quotes(quotes(t+16,.0005),t+16)
    b.on_quotes(quotes(t+18,.0005),t+18)
    assert b.snapshot()["no_fill_attempts"]==1
    assert b.closed()==[]


def test_non_spy_ivv_pair_signal_and_roundtrip(tmp_path):
    rules=json.loads((Path(__file__).parent/"shadow_rules.json").read_text(encoding="utf-8"))
    rules["symbols"]=["SPY","VOO"]
    rules["lookback_observations"]=5
    book=Shadow(tmp_path/"shadow_spy_voo.sqlite",rules)
    book.start(BASE)
    def pair_quotes(t,ratio):
        return [
            dict(symbol="SPY",valid_quote=True,bid=100*math.exp(ratio)-.0005,ask=100*math.exp(ratio)+.0005,bid_size_shares=40,ask_size_shares=40,size_units_verified=True,provider_time_utc=datetime.fromtimestamp(t,timezone.utc).isoformat()),
            dict(symbol="VOO",valid_quote=True,bid=100-.0005,ask=100+.0005,bid_size_shares=40,ask_size_shares=40,size_units_verified=True,provider_time_utc=datetime.fromtimestamp(t,timezone.utc).isoformat()),
        ]
    for i,r in enumerate([0.,.0002,-.0002,.0002,-.0002]):
        book.on_quotes(pair_quotes(BASE+i*5,r),BASE+i*5)
    t=BASE+25
    book.on_quotes(pair_quotes(t,.0005),t)
    assert book.state["active"] is not None
    book.on_quotes(pair_quotes(t+2,.0005),t+2)
    assert all(book.state["active"]["entry_filled"].values())
    book.on_quotes(pair_quotes(t+4,0.),t+4)
    assert book.state["active"]["exit_reason"]=="spread_target"
    book.on_quotes(pair_quotes(t+6,0.),t+6)
    assert len(book.closed())==1
    assert book.closed()[0]["entry_complete"]
