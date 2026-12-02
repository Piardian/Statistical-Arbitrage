import gzip
import json
import math
from pathlib import Path
import numpy as np
import pytest
from common import config, get, ROOT
from formation import holm, fit
from market import Book, GapError, Tape, PassiveOrder, signal
from replay import PairRun, replay


def model():
    return dict(y="Y",x="X",beta=1.,intercept=0.,mean=0.,sd=.01,enabled=True)


def quotes(t):
    return {s:dict(b=99.,a=101.,B=100.,A=100.,t=t,exchange_age_ms=0.) for s in ("Y","X")}


def decision(z=2.5,flow=True,enabled=True):
    return dict(pair="Y-X",z=z,flow_pass=flow,enabled=enabled)


def test_holm_stops_after_first_failure():
    assert holm({"a":.001,"b":.03,"c":.04,"d":.2},.05)==dict(a=True,b=False,c=False,d=False)


def test_order_endpoints_are_impossible():
    with pytest.raises(ValueError):
        get("order",symbol="BTCUSDT")


def test_depth_snapshot_bridge_absolute_sizes_and_gap():
    b=Book()
    b.snapshot(dict(lastUpdateId=10,bids=[["99","5"]],asks=[["101","4"]]))
    assert not b.valid
    assert b.update(dict(U=9,u=11,pu=8,b=[["99","3"]],a=[]))
    assert b.bids[99]==3  # absolute, not delta
    assert b.update(dict(U=12,u=12,pu=11,b=[["98","0"]],a=[]))
    with pytest.raises(GapError):
        b.update(dict(U=15,u=15,pu=14,b=[],a=[]))
    assert not b.valid


def test_depth_first_event_must_cover_snapshot():
    b=Book()
    b.snapshot(dict(lastUpdateId=10,bids=[["99","5"]],asks=[["101","4"]]))
    assert not b.update(dict(U=1,u=9,pu=0,b=[],a=[]))
    with pytest.raises(GapError):
        b.update(dict(U=11,u=12,pu=10,b=[],a=[]))


def test_tape_side_dedup_and_gap_reset():
    t=Tape()
    d=dict(a=1,p="100",q="1",m=False)
    assert t.add(d,0)=="ok"
    assert t.add(d,1)=="duplicate"
    assert t.score(10000,10)==1
    assert t.add({**d,"a":3,"m":True},10001)=="gap"
    assert t.score(10002,10) is None


def test_passive_touch_never_fills_and_partial_queue():
    q=PassiveOrder(1,99.,2.,5.)
    assert q.trade(dict(p="99",q="3",m=True))==0
    assert q.trade(dict(p="99",q="3",m=False))==0
    assert q.trade(dict(p="98",q="99",m=True))==0
    assert q.trade(dict(p="99",q="3",m=True))==1
    assert q.remaining==1
    assert q.trade(dict(p="99",q="3",nq="0.5",m=True))==.5


def test_flow_filter_and_formation_gate():
    c=config()
    r=PairRun("Y-X",model(),True,False,c)
    r.on_signal(decision(flow=False),1000,quotes(1000))
    assert r.attempts==0
    r.on_signal(decision(enabled=False),1000,quotes(1000))
    assert r.attempts==0
    r.on_signal(decision(),1000,quotes(1000))
    assert r.attempts==1


def test_replay_cannot_override_rejected_formation():
    r=PairRun("Y-X",{**model(),"enabled":False},False,False,config())
    r.on_signal(decision(enabled=True),1000,quotes(1000))
    assert r.attempts==0


def test_liquidity_capacity_is_not_reused_without_new_quote():
    r=PairRun("Y-X",model(),False,False,config())
    r.on_signal(decision(),1000,quotes(1000))
    q=quotes(1251)
    q["Y"]["B"]=.1
    r.advance(1251,q,{"Y":True,"X":True})
    assert r.q["Y"]==pytest.approx(-.1)
    r.advance(1300,q,{"Y":True,"X":True})
    assert r.q["Y"]==pytest.approx(-.1)
    r.advance(1400,quotes(1400),{"Y":True,"X":True})
    assert r.q["Y"]<-.1


def test_taker_waits_for_latency_and_new_quotes_then_pays_both_legs():
    c=config()
    r=PairRun("Y-X",model(),False,False,c)
    r.on_signal(decision(),1000,quotes(1000))
    r.advance(1249,quotes(1249),{"Y":True,"X":True})
    assert not r.fills
    r.advance(1251,quotes(1000),{"Y":True,"X":True})
    assert not r.fills
    r.advance(1251,quotes(1251),{"Y":True,"X":True})
    assert len(r.fills)==2
    assert r.q["Y"]<0<r.q["X"]
    r.on_signal(decision(z=0),1300,quotes(1300))
    r.advance(1551,quotes(1551),{"Y":True,"X":True})
    assert r.state=="flat" and len(r.closed)==1
    assert r.closed[0]["gross"]<0 and r.closed[0]["fees"]>0


def test_gap_cancels_unfilled_entries_and_keeps_partial_risk():
    r=PairRun("Y-X",model(),False,False,config())
    r.on_signal(decision(),1000,quotes(1000))
    q=quotes(1251)
    r.advance(1251,q,{"Y":True,"X":False})
    assert r.q["Y"]<0 and r.q["X"]==0
    r.exit(1300,"gap")
    assert all(a["reason"]=="exit:gap" for a in r.actions)
    r.advance(1551,quotes(1551),{"Y":True,"X":True})
    assert r.state=="flat"
    assert len(r.closed)==1
    assert r.closed[0]["is_full_pair"] is False


def test_maker_partial_fill_hedge_latency_and_late_trade_exclusion():
    r=PairRun("Y-X",model(),False,True,config())
    r.on_signal(decision(z=-2.5),1000,quotes(1000))
    q=quotes(1251)
    q["Y"]["B"]=.5
    r.advance(1251,q,{"Y":True,"X":True})
    r.on_trade(dict(p="99",q="1",m=True,T=1200),"Y",1300)
    assert not r.fills
    r.on_trade(dict(p="99",q="1",m=True,T=1400),"Y",1401)
    assert r.q["Y"]==.5 and r.q["X"]==0
    r.advance(1650,quotes(1650),{"Y":True,"X":True})
    assert r.q["X"]==0
    r.advance(1652,quotes(1652),{"Y":True,"X":True})
    assert r.q["X"]==pytest.approx(-.5)


def test_finite_formation_and_signal_definition():
    rng=np.random.default_rng(37)
    lx=5+np.cumsum(rng.normal(0,.001,2000))
    e=np.zeros(2000)
    for i in range(1,len(e)):
        e[i]=.9*e[i-1]+rng.normal(0,.0001)
    m=fit(np.exp(lx+e),np.exp(lx),config())
    assert m["pvalue"]<.05 and .8<m["beta"]<1.2
    assert 2<m["half_life_minutes"]<20
    assert math.isfinite(signal(m,np.exp(lx[-1]+e[-1]),np.exp(lx[-1])) )


def synthetic_capture(directory, funding=True):
    rows=[]
    def add(kind,data,t,s=None):
        rows.append(dict(seq=len(rows)+1,recv_ns=t*1000000,mono_ns=t*1000000,kind=kind,data=data,symbol=s))
    c=config()
    m=model()
    add("session_start",dict(config=c,models=dict(models={"Y-X":m})),1000)
    add("clock",dict(offset_ms=0),1001)
    for s in ("Y","X"):
        add("depth_applied",{},1002,s)
    for s in ("Y","X"):
        add("quote",quotes(1003)[s],1003,s)
    add("signal",decision(),1100)
    for s in ("Y","X"):
        add("quote",quotes(1400)[s],1400,s)
    add("signal",decision(z=0),1500)
    for s in ("Y","X"):
        add("quote",quotes(1800)[s],1800,s)
    # Funding hits while Y short and X long; check signed settlement cash flow.
    add("funding_settled",dict(fundingTime=1450,markPrice="100",fundingRate="0.001"),1850,"Y")
    add("session_end",dict(funding_fetch_complete=funding),1900)
    with gzip.open(directory/"events.jsonl.gz","wt",encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row)+"\n")


def test_replay_fixed_fill_cost_stress_and_settled_funding(tmp_path):
    synthetic_capture(tmp_path)
    report=replay(tmp_path)
    r=report["variants"]["spread_taker"]["Y-X"]
    assert r["closed_pair_trades"]==1
    assert r["funding_cash_usd"]>0
    assert r["net_mtm_usd"]["2"]<r["net_mtm_usd"]["1.5"]<r["net_mtm_usd"]["1"]
    assert r["gross_mtm_usd"]==pytest.approx(r["closed"][0]["gross"])
    expected=r["gross_mtm_usd"]-r["fees_usd"]+r["funding_cash_usd"]
    assert r["net_mtm_usd"]["1"]==pytest.approx(expected)


def test_missing_funding_blocks_pnl(tmp_path):
    synthetic_capture(tmp_path,funding=False)
    report=replay(tmp_path)
    assert report["variants"]["spread_taker"]["Y-X"]["net_mtm_usd"]["1"] is None


def test_stale_mark_does_not_override_fresh_quote_mtm(tmp_path):
    rows=[]
    def add(kind,data,t,s=None):
        rows.append(dict(seq=len(rows)+1,recv_ns=t*1000000,mono_ns=t*1000000,kind=kind,data=data,symbol=s))
    c=config();c["max_holding_seconds"]=100000;m=model()
    add("session_start",dict(config=c,models=dict(models={"Y-X":m})),1000)
    add("clock",dict(offset_ms=0),1001)
    for s in ("Y","X"):
        add("depth_applied",{},1002,s)
    for s in ("Y","X"):
        add("quote",quotes(1003)[s],1003,s)
    add("signal",decision(),1100)
    for s in ("Y","X"):
        add("quote",quotes(1400)[s],1400,s)
    add("mark",dict(p="100"),1400,"Y")
    for s in ("Y","X"):
        q=quotes(14000)[s]
        q["b"],q["a"]=110.,110.01
        add("quote",q,14000,s)
    add("session_end",dict(funding_fetch_complete=True,capture_end_ms=15000),15000)
    with gzip.open(tmp_path/"events.jsonl.gz","wt",encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row)+"\n")
    report=replay(tmp_path)
    r=report["variants"]["spread_taker"]["Y-X"]
    traded=-sum(f["q"]*f["p"] for f in r["fills"])
    expected=traded+sum(q*110.005 for q in r["open_quantities"].values())
    assert r["stale_open_valuation"] is False
    assert r["pnl_valid"] is True
    assert r["gross_mtm_usd"]==pytest.approx(expected)



def test_tape_restarts_warmup_after_inactivity():
    t=Tape()
    d=dict(a=1,p="100",q="1",m=False)
    assert t.add(d,0)== "ok"
    assert t.score(10000,10)==1
    assert t.add({**d,"a":2},20001)== "idle_reset"
    assert t.score(20002,10) is None


def test_maker_hedge_timeout_unwinds_and_is_not_a_closed_pair():
    r=PairRun("Y-X",model(),False,True,config())
    r.on_signal(decision(z=-2.5),1000,quotes(1000))
    q=quotes(1251)
    q["Y"]["B"]=0.5
    r.advance(1251,q,{"Y":True,"X":True})
    r.on_trade(dict(p="99",q="2",m=True,T=1400),"Y",1401)
    assert r.queue is None
    assert r.state=="hedging"
    assert r.q["Y"]>0 and r.q["X"]==0
    # The X hedge quote is unavailable when the entry deadline expires.
    r.advance(r.deadline+1,quotes(r.deadline+1),{"Y":True,"X":False})
    # The Y unwind can complete immediately; no X hedge is left outstanding.
    assert r.state=="flat"
    assert len(r.closed)==1
    assert r.closed[0]["is_full_pair"] is False
