"""Live scanner and Level-2 feed. Alerts are observations; no statistical trading gate."""
import asyncio
from collections import deque, Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING
import json
import math
from pathlib import Path
import time
import numpy as np
import requests
import websockets

ROOT=Path(__file__).resolve().parent
WORK=ROOT.parent.parent/'work'/'arb_terminal'
WORK.mkdir(parents=True,exist_ok=True)
REST='https://fapi.binance.com'


def now_ms():
    return time.time_ns()//1_000_000


def public(path,**params):
    for attempt in range(3):
        try:
            r=requests.get(REST+'/fapi/v1/'+path,params=params,headers={'Cache-Control':'no-cache'},timeout=15)
            if r.status_code in (418,429):
                raise RuntimeError('Veri sağlayıcı istek sınırı; bağlantı bekletiliyor.')
            r.raise_for_status()
            d=r.json()
            if isinstance(d,dict) and d.get('code',0)<0:
                raise RuntimeError('Piyasa verisi yanıtı geçersiz.')
            return d
        except requests.RequestException:
            if attempt==2:
                raise RuntimeError('Piyasa verisi bağlantısı kurulamadı.') from None
            time.sleep(1+attempt)


def rounded(value,step,up=False):
    value,step=Decimal(str(value)),Decimal(str(step))
    return format((value/step).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR)*step,'f')


def model_fit(y,x):
    y,x=np.asarray(y,dtype=float),np.asarray(x,dtype=float)
    if len(y)<30 or not np.isfinite(y).all() or not np.isfinite(x).all() or min(y.min(),x.min())<=0:
        return None
    ly,lx=np.log(y),np.log(x)
    variance=float(np.var(lx))
    if variance<1e-15:
        return None
    beta=float(np.mean((lx-lx.mean())*(ly-ly.mean()))/variance)
    alpha=float(ly.mean()-beta*lx.mean())
    residual=ly-alpha-beta*lx
    sd=float(np.std(residual,ddof=1))
    if not math.isfinite(sd) or sd<1e-10:
        return None
    r0,r1=residual[:-1]-residual[:-1].mean(),residual[1:]-residual[1:].mean()
    denom=float(np.dot(r0,r0))
    phi=float(np.dot(r0,r1)/denom) if denom>1e-15 else 1.0
    if not math.isfinite(phi):
        phi=1.0
    half_life=round(float(-math.log(2)/math.log(phi)),2) if 0.0<phi<1.0 else (0.5 if -1.0<phi<=0.0 else None)
    de=np.diff(residual)
    adf_stat=0.0
    if len(de)>=10:
        lhs=de[1:]
        rhs=np.column_stack([residual[1:-1],de[:-1]])
        coef,_,_,_=np.linalg.lstsq(rhs,lhs,rcond=None)
        err=lhs-rhs@coef
        dof=max(1,len(lhs)-rhs.shape[1])
        s2=float(np.dot(err,err)/dof)
        cov=s2*np.linalg.pinv(rhs.T@rhs)
        se=math.sqrt(max(float(cov[0,0]),1e-18))
        adf_stat=float(coef[0]/se)
        if not math.isfinite(adf_stat):
            adf_stat=0.0
        adf_stat=round(adf_stat,3)
    cointegrated=bool(half_life is not None and 0.1<=half_life<=45.0 and adf_stat<=-1.95)
    return dict(alpha=alpha,beta=beta,mean=float(residual.mean()),sd=sd,
                phi=round(phi,4),half_life=half_life,adf_stat=adf_stat,cointegrated=cointegrated,
                spark=[round(float(v/sd),3) for v in residual[-48:]])


class Market:
    def __init__(self,symbol):
        self.symbol=symbol
        self.bid=self.ask=0.
        self.bid_qty=self.ask_qty=0.
        self.quote_t=self.depth_t=0
        self.exchange_t=0
        self.bids=[]
        self.asks=[]
        self.tape=deque(maxlen=300)
        self.candles={}
        self.current_minute=None
        self.current_volume=0.
        self.last_trade_id=None
        self.last_depth_id=None
        self.rvol=None
        self.last_alert=0
        self.rvol_above=False
        self.status='Isınıyor'
        self.mark_t=0
        self.next_funding_ms=None
        self.funding_rate=None
        self.contract_type='PERPETUAL'

    def mid(self):
        return (self.bid+self.ask)/2 if 0<self.bid<self.ask else None

    def fresh(self,now,c):
        return self.mid() is not None and 0<=now-self.quote_t<c['quote_max_age_ms'] and 0<=now-self.depth_t<c['quote_max_age_ms']

    def flow_imbalance(self,now_exchange_ms,window_ms=15000):
        buy=sell=0.0
        for tr in self.tape:
            if now_exchange_ms-window_ms<=tr['t']<=now_exchange_ms+2000:
                if tr['side']=='BUY':
                    buy+=tr['usd']
                else:
                    sell+=tr['usd']
        total=buy+sell
        return round((buy-sell)/total,4) if total>0 else None

    def volume_ratio(self,c):
        closed=sorted((t,r) for t,r in self.candles.items() if self.current_minute is None or t<self.current_minute)[-c['rvol_minutes']:]
        if len(closed)<c['rvol_minutes']:
            self.rvol=None
            return None
        mean=float(np.mean([r['volume'] for _,r in closed]))
        self.rvol=self.current_volume/mean if mean>0 else None
        return self.rvol


class Feed:
    def __init__(self,c,journal):
        self.c,self.journal=c,journal
        self.symbols=sorted({s for pair in c['pairs'] for s in pair})
        self.markets={s:Market(s) for s in self.symbols}
        self.models={}
        self.pairs={}
        self.filters={}
        self.alerts=deque(maxlen=100)
        self.messages=deque(maxlen=30)
        self.connections={'public':False,'market':False}
        self.counts=Counter()
        self.sound=c['sound']
        self.on_trade=None
        self.on_quote=None
        self.stop=asyncio.Event()
        self.clock_offset=0.
        self.model_revision=0
        self.tasks=[]
        self.last_audio=0
        self.needs_history_sync=False
        self.last_history_sync=0
        self.history_task=None
        self.history_lock=asyncio.Lock()

    def message(self,text,level='info'):
        self.messages.appendleft(dict(t=now_ms(),text=text,level=level))

    def alert(self,kind,text,**kwargs):
        row=dict(id=f'{now_ms()}-{len(self.alerts)}',t=now_ms(),kind=kind,text=text,**kwargs)
        self.alerts.appendleft(row)
        self.journal.event('alert',row)
        print(text,flush=True)
        if self.sound and now_ms()-self.last_audio>1200:
            self.last_audio=now_ms()
            asyncio.create_task(self.beep(kind))

    async def beep(self,kind='test'):
        try:
            import winsound
            await asyncio.to_thread(winsound.Beep,880 if kind=='rvol' else 660,160)
        except (ImportError,RuntimeError):
            pass

    async def initialize(self):
        info=await asyncio.to_thread(public,'exchangeInfo')
        available={s['symbol']:s for s in info['symbols'] if s['status']=='TRADING' and s['contractType'] in ('PERPETUAL','CURRENT_QUARTER','NEXT_QUARTER')}
        missing=set(self.symbols)-set(available)
        if missing:
            raise ValueError('İzleme listesindeki kontrat bulunamadı: '+', '.join(sorted(missing)))
        for s in self.symbols:
            self.filters[s]={f['filterType']:f for f in available[s]['filters']}
            self.markets[s].contract_type=available[s].get('contractType','PERPETUAL')
        t0=now_ms()
        clock=await asyncio.to_thread(public,'time')
        self.clock_offset=clock['serverTime']-(t0+now_ms())/2
        self.message(f'{len(self.symbols)} kontrat hazır. Geçmiş yükleniyor.')

    async def warmup(self):
        if self.history_lock.locked():
            return
        async with self.history_lock:
            await self._warmup()

    async def _warmup(self):
        self.last_history_sync=now_ms()
        self.needs_history_sync=False
        cutoff=int(now_ms()+self.clock_offset)//60000*60000
        sem=asyncio.Semaphore(3)
        async def load(s):
            async with sem:
                try:
                    rows=await asyncio.to_thread(public,'klines',symbol=s,interval='1m',limit=self.c['history_minutes']+1,endTime=cutoff+59999)
                    m=self.markets[s]
                    for row in rows:
                        t=int(row[0])
                        if t<cutoff:
                            m.candles[t]=dict(close=float(row[4]),volume=float(row[7]))
                        elif m.current_minute is None or t>=m.current_minute:
                            m.current_minute=t
                            m.current_volume=float(row[7])
                    self.trim(m)
                    m.status='Hazır'
                except Exception as exc:
                    m=self.markets[s]
                    m.status='Geçmiş bekleniyor'
                    self.message(f'{s}: {str(exc)[:100]}','error')
        await asyncio.gather(*(load(s) for s in self.symbols))
        self.refit()

    def trim(self,m):
        for t in sorted(m.candles)[:-self.c['history_minutes']]:
            del m.candles[t]

    def refit(self):
        for y,x in self.c['pairs']:
            a,b=self.markets[y],self.markets[x]
            times=sorted(a.candles.keys() & b.candles.keys())[-self.c['model_minutes']:]
            name=y+'-'+x
            # Gaps block only this model; no filled-forward pseudo observations.
            if len(times)<self.c['model_minutes'] or any(t2-t1!=60000 for t1,t2 in zip(times,times[1:])):
                self.models[name]=None
                self.needs_history_sync=True
                continue
            model=model_fit([a.candles[t]['close'] for t in times],[b.candles[t]['close'] for t in times])
            if model:
                model['cutoff_ms']=times[-1]+60000
            self.models[name]=model
        self.model_revision+=1

    def tick(self):
        now=now_ms()
        for y,x in self.c['pairs']:
            name=y+'-'+x
            m=self.models.get(name)
            ym,xm=self.markets[y],self.markets[x]
            row=self.pairs.get(name,dict(name=name,y=y,x=x,z=None,above=False,last_alert=0,spark=[]))
            good=m is not None and ym.fresh(now,self.c) and xm.fresh(now,self.c) and now+self.clock_offset-m['cutoff_ms']<120000
            z=None
            if good:
                z=(math.log(ym.mid())-m['alpha']-m['beta']*math.log(xm.mid())-m['mean'])/m['sd']
            above=z is not None and abs(z)>=self.c['z_threshold']
            direction='Sapma yok'
            if above:
                sign='+' if z>0 else ''
                if m['beta']>0:
                    direction=f"{y.removesuffix('USDT')} {'göreli pahalı' if z>0 else 'göreli ucuz'} · {x.removesuffix('USDT')} {'göreli ucuz' if z>0 else 'göreli pahalı'}"
                else:
                    direction='Spread sapması · negatif hedge oranı'
                if (not row.get('above') or now-row['last_alert']>=self.c['alarm_cooldown_seconds']*1000):
                    row['last_alert']=now
                    self.alert('zscore',f'{direction} — Fark: {sign}{z:.2f} sigma',pair=name,z=z)
            row.update(z=z,above=above,beta=m['beta'] if m else None,direction=direction,
                       ready=good,spark=m['spark'] if m else [],rvol_y=ym.volume_ratio(self.c),rvol_x=xm.volume_ratio(self.c),
                       half_life=m.get('half_life') if m else None,adf_stat=m.get('adf_stat') if m else None,
                       cointegrated=m.get('cointegrated') if m else None,flow_score=None)
            flow_win_ms=self.c.get('flow_window_seconds',15)*1000
            ofi_y=ym.flow_imbalance(now+self.clock_offset,flow_win_ms)
            ofi_x=xm.flow_imbalance(now+self.clock_offset,flow_win_ms)
            if m and ofi_y is not None and ofi_x is not None and z is not None and abs(z)>1e-9:
                side=-1.0 if z>0 else 1.0
                row['flow_score']=round(side*(ofi_y-m['beta']*ofi_x)/(1.0+abs(m['beta'])),4)
            self.pairs[name]=row
        for s,m in self.markets.items():
            rvol=m.volume_ratio(self.c)
            high=rvol is not None and rvol>=self.c['rvol_threshold']
            if high and m.fresh(now,self.c) and (not m.rvol_above or now-m.last_alert>=self.c['alarm_cooldown_seconds']*1000):
                m.last_alert=now
                self.alert('rvol',f'{s.removesuffix("USDT")} hacim patlaması — RVOL {rvol:.2f}x',symbol=s,rvol=rvol)
            m.rvol_above=high

    async def stream(self,route,kinds):
        streams=[s.lower()+'@'+kind for s in self.symbols for kind in kinds]
        url=f'wss://fstream.binance.com/{route}/stream?streams='+ '/'.join(streams)
        backoff=1
        while not self.stop.is_set():
            try:
                async with websockets.connect(url,ping_interval=20,ping_timeout=20,max_queue=4096) as ws:
                    self.connections[route]=True
                    self.message(f'{route.upper()} akışı bağlandı.')
                    backoff=1
                    # Recover missing candle history after a reconnect without blocking the reader.
                    if self.counts['reconnect_'+route]:
                        self.needs_history_sync=True
                    while not self.stop.is_set():
                        payload=json.loads(await asyncio.wait_for(ws.recv(),timeout=30))
                        d=payload.get('data',payload)
                        s=d.get('s')
                        if s not in self.markets:
                            continue
                        self.counts[route]+=1
                        m=self.markets[s]
                        now=now_ms()
                        if abs(now+self.clock_offset-int(d.get('E',now+self.clock_offset)))>self.c['quote_max_age_ms']:
                            self.counts['stale_events']+=1
                            continue
                        kind=d.get('e')
                        if kind=='bookTicker':
                            bid,ask=float(d['b']),float(d['a'])
                            if 0<bid<ask:
                                m.bid,m.ask=bid,ask
                                m.bid_qty,m.ask_qty=float(d['B']),float(d['A'])
                                m.quote_t=now
                                m.exchange_t=int(d['E'])
                                if self.on_quote:
                                    self.on_quote(s,now)
                        elif kind=='depthUpdate':
                            ident=int(d['u'])
                            if m.last_depth_id is not None and ident<=m.last_depth_id:
                                continue
                            m.last_depth_id=ident
                            # depth20 messages contain a complete top-N view, not a full diff stream.
                            m.bids=sorted([[float(p),float(q)] for p,q in d['b'] if float(q)>0],reverse=True)[:20]
                            m.asks=sorted([[float(p),float(q)] for p,q in d['a'] if float(q)>0])[:20]
                            if m.bids and m.asks and m.bids[0][0]<m.asks[0][0]:
                                m.depth_t=now
                        elif kind=='aggTrade':
                            ident=int(d['a'])
                            if m.last_trade_id is not None and ident<=m.last_trade_id:
                                continue
                            if m.last_trade_id is not None and ident!=m.last_trade_id+1:
                                self.counts['trade_gaps']+=1
                            m.last_trade_id=ident
                            tr=dict(id=ident,t=int(d['T']),p=float(d['p']),q=float(d.get('nq',d['q'])),
                                    usd=float(d['p'])*float(d['q']),side='SELL' if d['m'] else 'BUY')
                            m.tape.appendleft(tr)
                            if self.on_trade:
                                self.on_trade(s,tr,now)
                        elif kind=='kline':
                            k=d['k']; t=int(k['t'])
                            if m.current_minute is None or t>=m.current_minute:
                                m.current_minute=t
                                m.current_volume=float(k['q'])
                            if k['x']:
                                m.candles[t]=dict(close=float(k['c']),volume=float(k['q']))
                                self.trim(m)
                                self.refit()
                        elif kind=='markPriceUpdate':
                            m.mark_t=now
                            t_val,r_val=d.get('T'),d.get('r')
                            m.next_funding_ms=int(t_val) if t_val not in (None,'') else 0
                            m.funding_rate=float(r_val) if r_val not in (None,'') else 0.0
            except asyncio.CancelledError:
                raise
            except Exception:
                self.connections[route]=False
                self.counts['reconnect_'+route]+=1
                self.message(f'{route.upper()} bağlantısı koptu; yeniden bağlanılıyor.','error')
                for m in self.markets.values():
                    if route=='public':
                        m.quote_t=m.depth_t=0
                        m.last_depth_id=None
                    else:
                        m.last_trade_id=None
                await asyncio.sleep(backoff)
                backoff=min(backoff*2,15)

    async def run(self):
        while not self.stop.is_set():
            try:
                await self.initialize()
                break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.message(str(exc)[:150],'error')
                await asyncio.sleep(5)
        tasks=[asyncio.create_task(self.stream('public',['bookTicker','depth20@100ms'])),
               asyncio.create_task(self.stream('market',['aggTrade','kline_1m','markPrice@1s']))]
        self.tasks.extend(tasks)
        try:
            # Start readers before REST warmup, so a minute closing during warmup is not lost.
            await self.warmup()
            while not self.stop.is_set():
                if (self.needs_history_sync and now_ms()-self.last_history_sync>=15000
                    and (self.history_task is None or self.history_task.done())):
                    self.tasks=[t for t in self.tasks if not t.done()]
                    self.history_task=asyncio.create_task(self.warmup())
                    self.tasks.append(self.history_task)
                self.tick()
                await asyncio.sleep(.25)
        finally:
            for task in self.tasks:
                task.cancel()
            await asyncio.gather(*self.tasks,return_exceptions=True)

    def snapshot(self):
        now=now_ms()
        markets={}
        for s,m in self.markets.items():
            markets[s]=dict(symbol=s,bid=m.bid or None,ask=m.ask or None,mid=m.mid(),bids=m.bids,asks=m.asks,
                spread_bps=(m.ask-m.bid)/m.mid()*10000 if m.mid() else None,
                rvol=m.rvol,tape=list(m.tape)[:25],fresh=m.fresh(now,self.c),age_ms=now-m.quote_t if m.quote_t else None)
        return dict(t=now,connections=self.connections,counts=dict(self.counts),markets=markets,
                    pairs=list(self.pairs.values()),alerts=list(self.alerts),messages=list(self.messages),sound=self.sound,
                    thresholds={k:self.c[k] for k in ('z_threshold','rvol_threshold','order_usd','model_minutes')},
                    model_revision=self.model_revision)
