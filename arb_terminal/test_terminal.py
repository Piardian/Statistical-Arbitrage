import asyncio
import json
import math
from pathlib import Path
import numpy as np
import pytest
from engine import ROOT,Feed,Market,model_fit,now_ms,rounded
from broker import Broker,Journal


@pytest.fixture
def desk(tmp_path):
    c=json.loads((ROOT/'config.json').read_text())
    c['pairs']=[['ARBUSDT','OPUSDT']]
    c['sound']=False
    j=Journal(tmp_path/'test.sqlite')
    f=Feed(c,j)
    now=now_ms()
    for s,m in f.markets.items():
        m.bid=99.;m.ask=101.;m.bid_qty=m.ask_qty=10.;m.quote_t=m.depth_t=now
        m.bids=[[99.,10.],[98.,10.]];m.asks=[[101.,10.],[102.,10.]]
        f.filters[s]={'PRICE_FILTER':{'tickSize':'0.01'},'LOT_SIZE':{'stepSize':'0.001','minQty':'0.001','maxQty':'10000'},'MIN_NOTIONAL':{'notional':'5'}}
    class Client:
        connected=False
        hedge=False
    b=Broker(f,j,Client())
    return f,b


def test_ols_fit_and_step_rounding():
    x=np.exp(np.linspace(1,2,300));y=np.exp(.7+1.4*np.log(x)+.01*np.sin(np.arange(300)))
    m=model_fit(y,x)
    assert m is not None and abs(m['beta']-1.4)<.01
    assert m['cointegrated'] is True and m['half_life'] is not None and m['adf_stat']<-1.95
    x_bad=np.exp(np.linspace(1,2,240))
    y_bad=np.exp(np.log(x_bad)+0.2*np.sin(np.linspace(0,math.pi,240)))
    m_bad=model_fit(y_bad,x_bad)
    assert m_bad is not None and m_bad['cointegrated'] is False
    assert rounded('0.01099','0.001')=='0.010'
    assert rounded('1.001','0.01',up=True)=='1.01'
    assert model_fit(np.ones(40),np.ones(40)) is None


def test_flow_imbalance_and_tick_flow_score(desk):
    f,b=desk;name='ARBUSDT-OPUSDT'
    now=now_ms()
    f.models[name]=dict(alpha=-.03,beta=1.,mean=0.,sd=.01,cutoff_ms=now,half_life=5.0,adf_stat=-3.2,cointegrated=True,spark=[])
    ym,xm=f.markets['ARBUSDT'],f.markets['OPUSDT']
    ym.quote_t=ym.depth_t=xm.quote_t=xm.depth_t=now
    ym.tape.append(dict(id=1,t=now-1000,p=100.,q=1.,usd=100.,side='SELL'))
    ym.tape.append(dict(id=2,t=now-500,p=100.,q=1.,usd=300.,side='SELL'))
    xm.tape.append(dict(id=1,t=now-1000,p=100.,q=1.,usd=200.,side='BUY'))
    assert ym.flow_imbalance(now)==pytest.approx(-1.0)
    assert xm.flow_imbalance(now)==pytest.approx(1.0)
    f.tick()
    assert f.pairs[name]['flow_score']==pytest.approx(1.0)
    assert f.pairs[name]['cointegrated'] is True and f.pairs[name]['half_life']==5.0


def test_rvol_never_uses_current_bar_in_denominator():
    m=Market('X');m.current_minute=30*60000;m.current_volume=500
    for i in range(31):
        m.candles[i*60000]=dict(volume=100 if i<30 else 500,close=1)
    assert m.volume_ratio({'rvol_minutes':30})==5


def test_raw_z_alarm_has_no_cointegration_gate(desk):
    f,b=desk;name='ARBUSDT-OPUSDT'
    f.models[name]=dict(alpha=-.03,beta=1,mean=0.,sd=.01,cutoff_ms=now_ms(),spark=[])
    f.tick()
    assert f.pairs[name]['z']==pytest.approx(3)
    assert f.pairs[name]['above']
    assert len(f.alerts)==1
    f.tick()
    assert len(f.alerts)==1


def test_stale_quote_blocks_manual_order(desk):
    f,b=desk;f.markets['ARBUSDT'].quote_t=0
    with pytest.raises(ValueError,match='Güncel'):
        asyncio.run(b.place('ARBUSDT','BUY',100,'test-stale-001'))


def test_paper_order_size_idempotency_and_cancel(desk):
    f,b=desk
    o=asyncio.run(b.place('ARBUSDT','BUY',100,'test-place-001'))
    again=asyncio.run(b.place('ARBUSDT','BUY',100,'test-place-001'))
    assert o['id']==again['id'] and len(b.orders)==1
    assert o['qty']*o['price']<=100
    assert o['type']=='LIMIT GTX'
    asyncio.run(b.cancel(o['id']))
    assert o['status']=='CANCELED' and not b.positions


def test_paper_postonly_rejects_crossed_price(desk):
    f,b=desk;o=asyncio.run(b.place('ARBUSDT','BUY',100,'test-crossed-01'))
    m=f.markets['ARBUSDT'];m.bid=97.;m.ask=98.;m.quote_t=m.depth_t=now_ms()
    b.on_quote('ARBUSDT',o['active_after']+1)
    assert o['status']=='REJECTED' and not b.positions


def fill_paper(f,b):
    o=asyncio.run(b.place('ARBUSDT','BUY',100,'test-fill-0001'))
    b.on_quote('ARBUSDT',o['active_after']+1)
    assert o['status']=='NEW'
    t=o['active_after']+300
    b.on_trade('ARBUSDT',dict(p=99.,q=10.5,side='SELL',t=t),t+1)
    return o


def test_queue_partial_fill_and_panic_flatten(desk):
    f,b=desk;o=fill_paper(f,b)
    assert o['status']=='PARTIALLY_FILLED' and o['filled']==pytest.approx(.5)
    assert next(iter(b.positions.values()))['qty']==pytest.approx(.5)
    result=asyncio.run(b.panic())
    assert not result['errors'] and result['remaining_positions']==0 and b.paused
    assert not b.active() and len(b.fills)==2
    assert b.realized['PAPER']<0


def test_panic_keeps_unclosed_position_when_quote_stale(desk):
    f,b=desk;fill_paper(f,b);f.markets['ARBUSDT'].quote_t=0
    result=asyncio.run(b.panic())
    assert result['errors'] and result['remaining_positions']==1 and b.paused


def test_key_repeat_latched_by_panic(desk):
    f,b=desk;asyncio.run(b.panic())
    with pytest.raises(ValueError,match='Panik'):
        asyncio.run(b.place('ARBUSDT','SELL',100,'test-latched-01'))


class FakeLive:
    connected=True
    hedge=False
    def __init__(self,external=False):
        self.calls=[];self.external=external
    def request(self,method,path,**kw):
        self.calls.append((method,path,kw))
        if path=='/fapi/v3/positionRisk':
            return [dict(positionSide='BOTH',positionAmt='1' if self.external else '0')]
        if method=='POST':
            return dict(status='NEW',executedQty='0',cumQuote='0',orderId=123)
        return dict(status='CANCELED',executedQty='0',cumQuote='0',orderId=123)


def test_live_adapter_sends_gtx_with_owned_id_and_cancel(desk):
    f,b=desk;b.client=FakeLive();asyncio.run(b.set_mode('LIVE'))
    o=asyncio.run(b.place('ARBUSDT','SELL',100,'test-live-mock-1'))
    post=next(c for c in b.client.calls if c[0]=='POST')
    assert post[2]['timeInForce']=='GTX' and post[2]['newClientOrderId']==o['id'] and o['id'].startswith('rd')
    assert post[2]['type']=='LIMIT' and post[2]['positionSide']=='BOTH'
    asyncio.run(b.cancel(o['id']))
    assert o['status']=='CANCELED'
    assert not any(c[1].endswith('allOpenOrders') for c in b.client.calls)


def test_live_external_position_is_not_adopted(desk):
    f,b=desk;b.client=FakeLive(external=True);asyncio.run(b.set_mode('LIVE'))
    with pytest.raises(ValueError,match='terminal dışında'):
        asyncio.run(b.place('ARBUSDT','BUY',100,'test-external-1'))
    assert not any(c[0]=='POST' for c in b.client.calls)


def test_live_mode_needs_connection(desk):
    f,b=desk
    with pytest.raises(ValueError,match='API'):
        asyncio.run(b.set_mode('LIVE'))


def test_durable_journal_recovers_pending_order(desk):
    f,b=desk;o=asyncio.run(b.place('ARBUSDT','BUY',100,'test-durable-01'))
    b2=Broker(f,b.journal,b.client)
    assert b2.orders[o['id']]['status']=='PENDING'
    assert b2.mode=='PAPER'


def test_local_api_cookie_origin_and_secret_redaction():
    from fastapi.testclient import TestClient
    import app as module
    client=TestClient(module.app,base_url='http://127.0.0.1:8766')
    assert client.get('/api/state').status_code==401
    assert client.get('/').status_code==200
    assert client.get('/api/state').status_code==200
    assert client.post('/api/panic',json={}).status_code==403
    h={'Origin':'http://127.0.0.1:8766','X-Terminal-Token':module.APP_TOKEN}
    r=client.post('/api/credentials',json={'key':'secret-demo','secret':'private-demo'},headers=h)
    assert r.status_code==422
    assert 'secret-demo' not in r.text and 'private-demo' not in r.text
    assert client.post('/api/panic',json={},headers={**h,'Origin':'https://example.com'}).status_code==403


def test_journal_wal_and_trade_through_and_improved_book_activation(desk):
    f,b=desk
    assert b.journal.db.execute('PRAGMA journal_mode').fetchone()[0].lower()=='wal'
    o=asyncio.run(b.place('ARBUSDT','BUY',100,'test-improve-01'))
    m=f.markets['ARBUSDT']
    # Best bid drops below our limit price without crossing ask (post-only still valid at top of book)
    m.bid=98.;m.ask=101.;m.bids=[[98.,10.]];m.asks=[[101.,10.]]
    m.quote_t=m.depth_t=now_ms()
    b.on_quote('ARBUSDT',o['active_after']+1)
    assert o['status']=='NEW' and o['ahead']==0.
    t=o['active_after']+300
    # Trade prints strictly below our BUY limit price -> clears queue and fills at limit price
    b.on_trade('ARBUSDT',dict(p=98.5,q=o['qty'],side='SELL',t=t),t+1)
    assert o['status']=='FILLED' and o['filled']==pytest.approx(o['qty'])
    assert b.fills[0]['price']==pytest.approx(99.)
