import asyncio
from copy import deepcopy
import math
import pytest
import engine
import broker as broker_module
import auto_trader as auto_module
from auto_trader import AutoTrader
from test_terminal import desk


@pytest.fixture
def system(desk,monkeypatch):
    feed,manual=desk
    clock=[engine.now_ms()]
    for module in (engine,broker_module,auto_module):
        monkeypatch.setattr(module,'now_ms',lambda:clock[0])
    name='ARBUSDT-OPUSDT'
    feed.models[name]=dict(alpha=-.03,beta=1.,mean=0.,sd=.01,cutoff_ms=clock[0],spark=[])
    feed.pairs[name]=dict(name=name,y='ARBUSDT',x='OPUSDT',z=3.,ready=True)
    auto=AutoTrader(feed,manual,feed.journal)
    def refresh(delta=0,y=100.,x=100.):
        clock[0]+=delta
        for s,mid in zip(('ARBUSDT','OPUSDT'),(y,x)):
            m=feed.markets[s]
            m.bid=mid-.01;m.ask=mid+.01;m.bid_qty=m.ask_qty=10
            m.quote_t=m.depth_t=m.mark_t=clock[0]
            m.bids=[[m.bid,10.],[m.bid-.01,10.]];m.asks=[[m.ask,10.],[m.ask+.01,10.]]
            m.next_funding_ms=clock[0]+8*3600000
        return clock[0]
    refresh()
    return feed,manual,auto,clock,refresh


def start(system):
    f,m,a,c,r=system
    asyncio.run(a.start());asyncio.run(a.step())
    return a.active


def fill_all(system):
    f,m,a,c,r=system
    active=start(system)
    r(151)
    for s in (active['y'],active['x']):
        a.paper.on_quote(s,c[0])
    r(150)
    for ident in active['orders']:
        o=a.paper.orders[ident]
        a.paper.on_trade(o['symbol'],dict(p=o['price'],q=100.,side='SELL' if o['side']=='BUY' else 'BUY',t=c[0]),c[0])
    asyncio.run(a.step())
    assert a.active['state']=='OPEN'
    return active


def finish_exit(system):
    f,m,a,c,r=system
    r(151,y=f.markets['ARBUSDT'].mid(),x=f.markets['OPUSDT'].mid())
    asyncio.run(a.step())
    assert a.active is None
    return a.trades[-1]


def test_pair_sizes_and_isolated_account(system):
    f,m,a,c,r=system
    f.models['ARBUSDT-OPUSDT'].update(beta=1.5,alpha=-.5*math.log(100)-.03)
    active=start(system)
    orders=[a.paper.orders[i] for i in active['orders']]
    notionals=[o['qty']*o['price'] for o in orders]
    assert sum(notionals)<=200
    assert notionals[1]/notionals[0]==pytest.approx(1.5,rel=.005)
    assert {o['side'] for o in orders}=={'BUY','SELL'}
    assert all(o['mode']=='PAPER' and o['group']==active['id'] for o in orders)
    assert not m.orders and not m.positions


def test_second_leg_validation_prevents_first_submission(system):
    f,m,a,c,r=system
    f.filters['OPUSDT']['MIN_NOTIONAL']['notional']='500'
    start(system)
    assert a.active is None and not a.paper.orders
    assert 'ARBUSDT-OPUSDT' in a.blocked


def test_frozen_model_and_full_roundtrip_accounting(system):
    f,m,a,c,r=system
    active=fill_all(system)
    f.models['ARBUSDT-OPUSDT']['alpha']=0.
    asyncio.run(a.step())
    assert a.active['state']=='OPEN' and a.frozen_z(active)==pytest.approx(3)
    r(y=100*math.exp(-.03))
    asyncio.run(a.step())
    assert a.active['exit_reason']=='Fark kapandı'
    t=finish_exit(system)
    assert t['had_fill'] and len(t['fills'])==4
    assert all(f['group']==t['id'] for f in t['fills'])
    assert t['net_usd']==pytest.approx(t['gross_usd']-t['fees_usd'])
    assert t['net_usd']==pytest.approx(a.paper.realized['PAPER'])
    assert not any(abs(p['qty'])>1e-10 for p in a.paper.positions.values())


def test_exit_waits_for_new_quote_after_latency(system):
    f,m,a,c,r=system
    fill_all(system);r(y=100*math.exp(-.03));asyncio.run(a.step())
    c[0]+=151
    asyncio.run(a.step())
    assert a.active is not None and a.active['state']=='EXITING'
    r(y=100*math.exp(-.03));asyncio.run(a.step())
    assert a.active is None


def test_partial_hedge_is_cancelled_and_flattened(system):
    f,m,a,c,r=system
    a.rules['taker_hedge']=False
    active=start(system);r(151)
    for s in (active['y'],active['x']):a.paper.on_quote(s,c[0])
    r(150);o=a.paper.orders[active['orders'][0]]
    a.paper.on_trade(o['symbol'],dict(p=o['price'],q=10.4,side='BUY',t=c[0]),c[0])
    asyncio.run(a.step())
    assert a.active['unhedged_since'] is not None
    r(2001);asyncio.run(a.step())
    assert 'hedge zaman aşımı' in a.active['exit_reason']
    trade=finish_exit(system)
    assert trade['had_fill'] and len(trade['fills'])==2
    assert not a.paper.active()


def test_partial_fill_completes_via_taker_hedge(system):
    f,m,a,c,r=system
    active=start(system);r(151)
    for s in (active['y'],active['x']):a.paper.on_quote(s,c[0])
    r(150);o=a.paper.orders[active['orders'][0]]
    a.paper.on_trade(o['symbol'],dict(p=o['price'],q=10.+o['qty'],side='BUY',t=c[0]),c[0])
    asyncio.run(a.step())
    assert a.active['unhedged_since'] is not None
    r(2001);asyncio.run(a.step())
    assert a.active['state']=='OPEN'
    assert any(a.paper.orders[i]['type']=='MARKET' and a.paper.orders[i]['symbol']==active['x'] and a.paper.orders[i]['status']=='FILLED' for i in a.active['orders'])
    r(y=100*math.exp(-.03));asyncio.run(a.step())
    trade=finish_exit(system)
    assert trade['entry_complete'] is True and len(trade['fills'])==4
    assert not any(abs(p['qty'])>1e-10 for p in a.paper.positions.values())


def test_rejected_or_drifted_passive_leg_repegs_to_new_bbo(system):
    f,m,a,c,r=system
    active=start(system)
    r(151)
    ym=f.markets['ARBUSDT']
    # Drift BBO up so resting post-only SELL at 100.01 crosses bid and gets rejected, while Z remains in entry band.
    ym.bid=100.015;ym.ask=100.02;ym.bids=[[100.015,10.]];ym.asks=[[100.02,10.]]
    ym.quote_t=ym.depth_t=c[0]
    a.paper.on_quote('ARBUSDT',c[0])
    a.paper.on_quote('OPUSDT',c[0])
    asyncio.run(a.step())
    assert a.active is not None and a.active['state']=='ENTERING' and a.active['repegs']==1
    y_order=a.paper.orders[a.active['orders'][0]]
    assert y_order['status']=='PENDING' and y_order['price']==pytest.approx(100.02)


def test_cointegration_and_ofi_gates_block_bad_entries(system):
    f,m,a,c,r=system
    f.models['ARBUSDT-OPUSDT'].update(cointegrated=False,half_life=120.,adf_stat=-0.8)
    start(system)
    assert a.active is None and 'Eşbütünleşme' in a.blocked['ARBUSDT-OPUSDT']
    f.models['ARBUSDT-OPUSDT'].update(cointegrated=True,half_life=10.,adf_stat=-3.1)
    a.cooldowns.clear();a.blocked.clear()
    f.markets['ARBUSDT'].tape.append(dict(id=1,t=c[0]-500,p=100.,q=10.,usd=1000.,side='BUY'))
    f.markets['OPUSDT'].tape.append(dict(id=1,t=c[0]-500,p=100.,q=10.,usd=1000.,side='SELL'))
    asyncio.run(a.step())
    assert a.active is None and 'OFI' in a.blocked['ARBUSDT-OPUSDT']


def test_quarterly_basis_pair_ignores_zero_funding_time(system):
    f,m,a,c,r=system
    f.markets['ARBUSDT'].contract_type='CURRENT_QUARTER'
    f.markets['ARBUSDT'].next_funding_ms=0
    active=fill_all(system)
    assert active['funding_times']['ARBUSDT']==0
    r(y=100*math.exp(-.03));asyncio.run(a.step())
    trade=finish_exit(system)
    assert not trade['funding_pending'] and trade['net_usd'] is not None


def test_unfilled_attempt_not_counted_as_closed_pair(system):
    f,m,a,c,r=system
    start(system);r(10001);asyncio.run(a.step());trade=finish_exit(system)
    assert not trade['had_fill'] and trade['net_usd']==0
    assert a.snapshot()['closed_pair_trades']==0


def test_spread_stop(system):
    f,m,a,c,r=system
    fill_all(system);r(y=100*math.exp(.015));asyncio.run(a.step())
    assert a.active['exit_reason']=='Z-score stop'
    finish_exit(system)


def test_money_loss_trigger(system):
    f,m,a,c,r=system
    a.rules.update(stop_z=10,max_trade_loss_usd=.1)
    fill_all(system);r(y=102);asyncio.run(a.step())
    assert a.active['exit_reason']=='İşlem zarar sınırı'
    finish_exit(system)


def test_holding_time_trigger(system):
    f,m,a,c,r=system
    fill_all(system);r(1800001);asyncio.run(a.step())
    assert a.active['exit_reason']=='Süre sınırı'
    finish_exit(system)


def test_data_gap_does_not_invent_exit_price(system):
    f,m,a,c,r=system
    fill_all(system);c[0]+=7500;asyncio.run(a.step())
    assert a.active['exit_reason']=='Veri kesintisi'
    c[0]+=200;asyncio.run(a.step())
    assert a.active is not None
    r();asyncio.run(a.step())
    assert a.active is None


def test_stop_closes_auto_only_and_does_not_restart(system):
    f,m,a,c,r=system
    fill_all(system)
    manual_order=asyncio.run(m.place('ARBUSDT','BUY',100,'manual-separate-1'))
    asyncio.run(a.stop(immediate=True))
    assert not a.enabled and a.active is None
    assert manual_order['status']=='PENDING'
    r(400000);asyncio.run(a.step())
    assert a.active is None


def test_paper_only_even_with_live_mode_tampering(system):
    f,m,a,c,r=system
    m.mode='LIVE'
    with pytest.raises(ValueError,match='PAPER'):asyncio.run(a.start())
    with pytest.raises(ValueError,match='canlı'):asyncio.run(a.paper.set_mode('LIVE'))
    a.paper.mode='LIVE'
    with pytest.raises(ValueError,match='PAPER'):asyncio.run(a.paper.place('ARBUSDT','BUY',100,'forbidden-auto-live'))


def test_daily_loss_and_panic_latch(system):
    f,m,a,c,r=system
    m.paused=True
    with pytest.raises(ValueError,match='Panik'):asyncio.run(a.start())
    m.paused=False
    a.trades.append(dict(closed_ms=c[0],net_usd=-11))
    with pytest.raises(ValueError,match='zarar'):asyncio.run(a.start())


def test_restart_recovers_position_without_new_entries(system):
    f,m,a,c,r=system
    fill_all(system);a.save()
    recovered=AutoTrader(f,m,f.journal)
    assert recovered.recovery and not recovered.enabled
    asyncio.run(recovered.step())
    assert recovered.active is None and not recovered.enabled
    assert not any(abs(p['qty'])>1e-10 for p in recovered.paper.positions.values())


def test_funding_proximity_blocks_entry(system):
    f,m,a,c,r=system
    for market in f.markets.values():market.next_funding_ms=c[0]+60000
    start(system)
    assert a.active is None and not a.paper.orders
    assert 'Funding' in a.blocked['ARBUSDT-OPUSDT']


def test_cooldown_and_signal_rearm(system):
    f,m,a,c,r=system
    fill_all(system);r(y=100*math.exp(-.03));asyncio.run(a.step());finish_exit(system)
    r(400000);asyncio.run(a.step())
    assert a.active is None  # same old 3-sigma event is not bought repeatedly
    p=f.pairs['ARBUSDT-OPUSDT'];p['z']=0.;asyncio.run(a.step())
    p['z']=3.;asyncio.run(a.step())
    assert a.active is not None


def test_crossed_funding_is_not_silently_zero(system,monkeypatch):
    f,m,a,c,r=system
    fill_all(system)
    ft=c[0]+1000
    a.active['funding_times']={s:ft for s in (a.active['y'],a.active['x'])}
    r(1001);asyncio.run(a.step());t=finish_exit(system)
    assert t['funding_pending'] and t['net_usd'] is None
    def settled(path,**kw):
        assert path=='fundingRate'
        return [dict(fundingTime=ft,markPrice='100',fundingRate='0.001')]
    monkeypatch.setattr(auto_module,'public',settled)
    a.last_funding_sync=0;asyncio.run(a.reconcile_funding(c[0]))
    assert not t['funding_pending']
    expected=0.
    for s in (t['y'],t['x']):
        q=sum(fill['qty']*(1 if fill['side']=='BUY' else -1) for fill in t['fills'] if fill['symbol']==s and fill['t']<ft)
        expected-=q*100*.001
    assert t['funding_usd']==pytest.approx(expected)
    assert t['net_usd']==pytest.approx(t['gross_usd']-t['fees_usd']+expected)


def test_missing_minute_requests_history_repair(system):
    f,m,a,c,r=system
    start=c[0]//60000*60000-300*60000
    for market in f.markets.values():
        for i in range(301):
            if i!=298:
                market.candles[start+i*60000]=dict(close=100+math.sin(i/7)+i*.01,volume=100)
    f.refit()
    assert f.models['ARBUSDT-OPUSDT'] is None and f.needs_history_sync
    # A real historical bar repairs the grid; never forward-fill its price.
    f.markets['ARBUSDT'].candles[start+298*60000]=dict(close=105,volume=100)
    f.markets['OPUSDT'].candles[start+298*60000]=dict(close=103,volume=100)
    f.needs_history_sync=False
    f.refit()
    assert f.models['ARBUSDT-OPUSDT'] is not None
    assert not f.needs_history_sync


def test_market_readers_start_before_warmup(system,monkeypatch):
    f,m,a,c,r=system
    flags=set()
    async def initialize():
        pass
    async def stream(route,kinds):
        flags.add(route)
        await asyncio.Event().wait()
    async def warmup():
        await asyncio.sleep(0)
        assert flags=={'public','market'}
        f.stop.set()
    monkeypatch.setattr(f,'initialize',initialize)
    monkeypatch.setattr(f,'stream',stream)
    monkeypatch.setattr(f,'warmup',warmup)
    asyncio.run(f.run())
