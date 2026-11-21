"""Manual paper/live GTX orders, isolated credentials and durable terminal-owned journal."""
import asyncio
from collections import deque
from decimal import Decimal
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from urllib.parse import urlencode
import requests
from engine import WORK, REST, now_ms, rounded, public


class Journal:
    def __init__(self,path=None):
        self.db=sqlite3.connect(path or WORK/'terminal.sqlite')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=NORMAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, t INTEGER, kind TEXT, payload TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, payload TEXT)')
        self.db.commit()

    def event(self,kind,data):
        self.db.execute('INSERT INTO events(t,kind,payload) VALUES(?,?,?)',(now_ms(),kind,json.dumps(data,allow_nan=False)))
        self.db.commit()

    def put(self,key,value):
        self.db.execute('INSERT OR REPLACE INTO state(key,payload) VALUES(?,?)',(key,json.dumps(value,allow_nan=False)))
        self.db.commit()

    def put_many(self,items):
        self.db.executemany('INSERT OR REPLACE INTO state(key,payload) VALUES(?,?)',
                            [(k,json.dumps(v,allow_nan=False)) for k,v in items.items()])
        self.db.commit()

    def load(self,key,default):
        row=self.db.execute('SELECT payload FROM state WHERE key=?',(key,)).fetchone()
        return json.loads(row[0]) if row else default


class ExchangeError(RuntimeError):
    def __init__(self,code,msg):
        self.code=code
        super().__init__(msg)


class BinanceClient:
    SERVICE='CodexRelativeDesk'
    def __init__(self):
        self._key=self._secret=None
        self.offset=0.
        self.connected=False
        self.hedge=False
        try:
            import keyring
            saved=keyring.get_password(self.SERVICE,'binance-usdm')
            if saved:
                data=json.loads(saved)
                self._key,self._secret=data['key'],data['secret']
        except Exception:
            pass

    def request(self,method,path,**params):
        allowed={('GET','/fapi/v1/positionSide/dual'),('GET','/fapi/v3/positionRisk'),
                 ('GET','/fapi/v1/order'),('POST','/fapi/v1/order'),('DELETE','/fapi/v1/order')}
        if (method,path) not in allowed:
            raise ValueError('Desteklenmeyen hesap işlemi.')
        if not self._key or not self._secret:
            raise ValueError('Önce API bağlantısını kur.')
        params.update(timestamp=int(now_ms()+self.offset),recvWindow=5000)
        query=urlencode(params)
        signature=hmac.new(self._secret.encode(),query.encode(),hashlib.sha256).hexdigest()
        try:
            r=requests.request(method,REST+path,params=query+'&signature='+signature,
                               headers={'X-MBX-APIKEY':self._key},timeout=12)
            data=r.json()
        except (requests.RequestException,ValueError):
            raise ExchangeError(-9999,'Borsa yanıtı alınamadı. Emir durumu sorgulanmalı.') from None
        if r.status_code>=400 or isinstance(data,dict) and data.get('code',0)<0:
            code=data.get('code',r.status_code) if isinstance(data,dict) else r.status_code
            msg=str(data.get('msg','Borsa isteği reddetti.'))[:160] if isinstance(data,dict) else 'Borsa isteği reddetti.'
            # Never include request URLs, headers, key values, signatures or response bodies in logs.
            for secret in (self._key,self._secret,signature):
                if secret:
                    msg=msg.replace(secret,'[gizli]')
            raise ExchangeError(code,msg)
        return data

    async def connect(self,key=None,secret=None,save=False):
        if key is not None and secret is not None:
            self._key,self._secret=key.strip(),secret.strip()
        self.connected=False
        t0=now_ms()
        clock=await asyncio.to_thread(public,'time')
        self.offset=clock['serverTime']-(t0+now_ms())/2
        data=await asyncio.to_thread(self.request,'GET','/fapi/v1/positionSide/dual')
        self.hedge=bool(data['dualSidePosition'])
        await asyncio.to_thread(self.request,'GET','/fapi/v3/positionRisk')
        self.connected=True
        if save:
            import keyring
            keyring.set_password(self.SERVICE,'binance-usdm',json.dumps(dict(key=self._key,secret=self._secret)))


class Broker:
    ACTIVE={'PENDING','NEW','PARTIALLY_FILLED','UNKNOWN'}
    def __init__(self,feed,journal,client=None,namespace='',bind_feed=True,rate_limit_ms=250,paper_only=False):
        self.feed,self.journal=feed,journal
        self.namespace=namespace
        self.paper_only=paper_only
        self.rate_limit_ms=rate_limit_ms
        self.client=client or BinanceClient()
        self.mode='PAPER'
        self.paused=journal.load(namespace+'paused',False)
        self.orders=journal.load(namespace+'orders',{})
        self.positions=journal.load(namespace+'positions',{})
        self.fills=deque(journal.load(namespace+'fills',[]),maxlen=100)
        self.realized=journal.load(namespace+'realized',{'PAPER':0.,'LIVE':0.})
        self.lock=asyncio.Lock()
        self.last_action=0
        self.sync_error=None
        # Pending paper orders resume only after a fresh book; live orders remain tracked while paper selected.
        if bind_feed:
            feed.on_trade=self.on_trade
            feed.on_quote=self.on_quote

    def persist(self):
        self.journal.put_many({
            self.namespace+'orders':self.orders,
            self.namespace+'positions':self.positions,
            self.namespace+'fills':list(self.fills),
            self.namespace+'realized':self.realized,
            self.namespace+'paused':self.paused,
        })

    def active(self,mode=None):
        mode=mode or self.mode
        return [o for o in self.orders.values() if o['mode']==mode and o['status'] in self.ACTIVE]

    def position_key(self,mode,s,ps='BOTH'):
        return mode+':'+s+':'+ps

    def record_fill(self,o,quantity,price,maker,fee=None):
        if quantity<=0:
            return
        side=1 if o['side']=='BUY' else -1
        signed=side*quantity
        key=self.position_key(o['mode'],o['symbol'],o.get('positionSide','BOTH'))
        p=self.positions.setdefault(key,dict(mode=o['mode'],symbol=o['symbol'],positionSide=o.get('positionSide','BOTH'),qty=0.,avg=0.,realized=0.,fees=0.))
        old=p['qty']
        if old==0 or old*signed>0:
            p['avg']=(abs(old)*p['avg']+quantity*price)/(abs(old)+quantity)
        else:
            close=min(abs(old),quantity)
            pnl=close*(price-p['avg'])*(1 if old>0 else -1)
            p['realized']+=pnl
            self.realized[o['mode']]+=pnl
            if quantity>abs(old):
                p['avg']=price
        p['qty']+=signed
        if abs(p['qty'])<1e-10:
            p['qty']=0.
            p['avg']=0.
        # Live commission is unknown until reconciled with actual trade history; never label estimate as actual.
        if o['mode']=='PAPER':
            fee=quantity*price*(self.feed.c['paper_maker_fee_bps'] if maker else self.feed.c['paper_taker_fee_bps'])/10000
        if fee is not None:
            p['fees']+=fee
            self.realized[o['mode']]-=fee
        row=dict(t=now_ms(),order_id=o['id'],symbol=o['symbol'],side=o['side'],qty=quantity,price=price,
                 maker=maker,fee=fee,mode=o['mode'],group=o.get('group'),account=self.namespace or 'manual')
        self.fills.appendleft(row)
        self.journal.event('fill',row)

    def spec(self,s,side,usd):
        if s not in self.feed.markets:
            raise ValueError('Kontrat izleme listesinde yok.')
        m=self.feed.markets[s]
        if not m.fresh(now_ms(),self.feed.c):
            raise ValueError('Güncel fiyat/defter bekleniyor; emir gönderilmedi.')
        if not math_finite(usd) or not 0<usd<=self.feed.c['max_order_usd']:
            raise ValueError(f"Emir tutarı 0–{self.feed.c['max_order_usd']} USD aralığında olmalı.")
        filters=self.feed.filters[s]
        tick=filters['PRICE_FILTER']['tickSize']
        lot=filters['LOT_SIZE']
        price=rounded(m.bid if side=='BUY' else m.ask,tick,up=side=='SELL')
        quantity=rounded(Decimal(str(usd))/Decimal(price),lot['stepSize'])
        if Decimal(quantity)<Decimal(lot['minQty']) or Decimal(quantity)>Decimal(lot['maxQty']):
            raise ValueError('Tutar kontratın minimum/maksimum miktarına uymuyor.')
        minimum=filters.get('MIN_NOTIONAL',{}).get('notional','0')
        if Decimal(price)*Decimal(quantity)<Decimal(str(minimum)):
            raise ValueError(f'Yuvarlama sonrası tutar borsa minimumunun altında ({minimum} USD). Tutarı artır.')
        return price,quantity

    async def place(self,s,side,usd,request_id,group=None):
        async with self.lock:
            if self.paper_only and self.mode!='PAPER':
                raise ValueError('Bu hesap yalnız PAPER otomasyonuna ayrılmıştır.')
            if side not in ('BUY','SELL'):
                raise ValueError('Yön geçersiz.')
            if self.paused:
                raise ValueError('Panik kilidi açık. Önce emirleri yeniden etkinleştir.')
            # Idempotency survives HTTP retries and process restart.
            previous=next((o for o in self.orders.values() if o.get('request_id')==request_id),None)
            if previous:
                return previous
            if now_ms()-self.last_action<self.rate_limit_ms:
                raise ValueError('Tuş tekrarına karşı bekle; tekrar dene.')
            self.last_action=now_ms()
            price,qty=self.spec(s,side,usd)
            ps='BOTH'
            if self.mode=='LIVE':
                if not self.client.connected:
                    raise ValueError('Canlı hesap bağlı değil.')
                if self.sync_error:
                    raise ValueError('Hesap eşitleme hatası var. Önce yeniden bağlan.')
                if any(o['symbol']==s and o['status']=='UNKNOWN' for o in self.active('LIVE')):
                    raise ValueError('Bu kontratta durumu belirsiz emir var; sorgu bekleniyor.')
                if self.client.hedge:
                    ps='LONG' if side=='BUY' else 'SHORT'
                actual=await asyncio.to_thread(self.client.request,'GET','/fapi/v3/positionRisk',symbol=s)
                for a in actual:
                    if a.get('positionSide','BOTH')!=ps:
                        continue
                    owned=self.positions.get(self.position_key('LIVE',s,ps),{}).get('qty',0.)
                    if abs(float(a['positionAmt'])-owned)>max(float(qty)*1e-5,1e-9):
                        raise ValueError('Bu kontratta terminal dışında pozisyon var. Ayrı hesap/kontrat kullan.')
            ident='rd'+str(now_ms())+secrets.token_hex(4)
            o=dict(id=ident,request_id=request_id,mode=self.mode,symbol=s,side=side,price=float(price),
                   qty=float(qty),filled=0.,cum_quote=0.,status='PENDING',positionSide=ps,
                   t=now_ms(),active_after=now_ms()+self.feed.c['paper_latency_ms'],ahead=None,type='LIMIT GTX',group=group)
            self.orders[ident]=o
            self.persist()
            self.journal.event('order_intent',{k:v for k,v in o.items()})
            if self.mode=='LIVE':
                try:
                    reply=await asyncio.to_thread(self.client.request,'POST','/fapi/v1/order',symbol=s,side=side,
                          type='LIMIT',timeInForce='GTX',quantity=qty,price=price,positionSide=ps,newClientOrderId=ident,newOrderRespType='RESULT')
                    self.merge_live(o,reply)
                except ExchangeError as exc:
                    o['status']='UNKNOWN' if exc.code==-9999 else 'REJECTED'
                    o['error']=str(exc)
                    self.persist()
                    raise
            self.persist()
            return o

    async def place_market(self,s,side,qty,request_id,group=None):
        async with self.lock:
            if self.mode!='PAPER':
                raise ValueError('Otomatik taker hedge yalnız PAPER modunda çalışır.')
            if side not in ('BUY','SELL'):
                raise ValueError('Yön geçersiz.')
            if self.paused:
                raise ValueError('Panik kilidi açık. Önce emirleri yeniden etkinleştir.')
            previous=next((o for o in self.orders.values() if o.get('request_id')==request_id),None)
            if previous:
                return previous
            if s not in self.feed.markets:
                raise ValueError('Kontrat izleme listesinde yok.')
            m=self.feed.markets[s]
            now=now_ms()
            if not m.fresh(now,self.feed.c):
                raise ValueError('Güncel fiyat/defter bekleniyor; emir gönderilmedi.')
            if not math_finite(qty) or qty<=0:
                raise ValueError('Geçersiz miktar.')
            filters=self.feed.filters[s]
            lot=filters['LOT_SIZE']
            q_str=rounded(qty,lot['stepSize'])
            if Decimal(q_str)<Decimal(lot['minQty']) or Decimal(q_str)>Decimal(lot['maxQty']):
                raise ValueError('Tutar kontratın minimum/maksimum miktarına uymuyor.')
            target=float(q_str)
            remaining=target;total=0.;executed=0.
            for price,size in (m.asks if side=='BUY' else m.bids):
                take=min(remaining,float(size))
                total+=take*float(price);executed+=take;remaining-=take
                if remaining<1e-10:
                    break
            if remaining>=1e-10 or executed<=0:
                raise ValueError('Karşı bacakta anlık taker likiditesi yetersiz.')
            avg_price=total/executed
            minimum=filters.get('MIN_NOTIONAL',{}).get('notional','0')
            if executed*avg_price<float(minimum):
                raise ValueError(f'Yuvarlama sonrası tutar borsa minimumunun altında ({minimum} USD).')
            ident='rd'+str(now)+secrets.token_hex(4)
            o=dict(id=ident,request_id=request_id,mode='PAPER',symbol=s,side=side,price=avg_price,
                   qty=executed,filled=executed,cum_quote=total,status='FILLED',positionSide='BOTH',
                   t=now,active_after=now,ahead=0.,type='MARKET',group=group)
            self.orders[ident]=o
            self.record_fill(o,executed,avg_price,False)
            self.journal.event('order_intent',{k:v for k,v in o.items()})
            self.persist()
            return o

    def on_quote(self,s,now):
        m=self.feed.markets[s]
        if not m.fresh(now,self.feed.c):
            return
        changed=False
        for o in self.active('PAPER'):
            if o['symbol']!=s or o['status']!='PENDING' or now<o['active_after']:
                continue
            buy=o['side']=='BUY'
            if (buy and o['price']>=m.ask) or (not buy and o['price']<=m.bid):
                o['status']='REJECTED'; o['error']='Post-only emir karşı fiyatla kesişti.'
            else:
                levels=m.bids if buy else m.asks
                sizes=[q for p,q in levels if abs(p-o['price'])<1e-12]
                # Earlier terminal orders at the same price are ahead too.
                own_ahead=sum(p['qty']-p['filled'] for p in self.active('PAPER') if p['id']!=o['id'] and p['symbol']==s
                              and p['side']==o['side'] and abs(p['price']-o['price'])<1e-12 and p['t']<o['t'])
                if sizes:
                    o['ahead']=sizes[0]+own_ahead
                    o['status']='NEW'; o['activated']=now
                elif (buy and m.bids and o['price']>m.bids[0][0]) or (not buy and m.asks and o['price']<m.asks[0][0]):
                    o['ahead']=own_ahead
                    o['status']='NEW'; o['activated']=now
                else:
                    o['status']='REJECTED'; o['error']='Limit kademesi görünür defterden çıktı.'
            changed=True
        if changed:
            self.persist()

    def on_trade(self,s,tr,now):
        changed=False
        for o in sorted(self.active('PAPER'),key=lambda x:x['t']):
            if o['symbol']!=s or o['status'] not in ('NEW','PARTIALLY_FILLED'):
                continue
            at_limit=abs(o['price']-tr['p'])<1e-12
            through=(o['side']=='BUY' and tr['p']<o['price']-1e-12) or (o['side']=='SELL' and tr['p']>o['price']+1e-12)
            if not (at_limit or through):
                continue
            if tr['t']-100<=o.get('activated',now)+self.feed.clock_offset:
                continue
            if at_limit and tr['side']!=('SELL' if o['side']=='BUY' else 'BUY'):
                continue
            if through:
                o['ahead']=0.
            volume=tr['q']
            used=min(o['ahead'],volume)
            o['ahead']-=used
            fill=min(o['qty']-o['filled'],volume-used)
            if fill>0:
                self.record_fill(o,fill,o['price'],True)
                o['filled']+=fill
                o['status']='FILLED' if o['qty']-o['filled']<1e-10 else 'PARTIALLY_FILLED'
            changed=True
        if changed:
            self.persist()

    def merge_live(self,o,d):
        cumulative=float(d.get('executedQty',0))
        quote=float(d.get('cumQuote',0))
        if not quote and cumulative:
            quote=cumulative*float(d.get('avgPrice') or o['price'])
        delta=cumulative-o['filled']
        if delta>1e-12:
            price=(quote-o.get('cum_quote',0))/delta
            self.record_fill(o,delta,price,not o.get('panic',False))
        o.update(filled=cumulative,cum_quote=quote,status=d.get('status','UNKNOWN'),exchange_id=d.get('orderId'))

    async def cancel(self,ident):
        async with self.lock:
            await self._cancel(ident)

    async def _cancel(self,ident):
        o=self.orders.get(ident)
        if not o or o['status'] not in self.ACTIVE:
            return
        if self.paper_only and o['mode']!='PAPER':
            raise ValueError('PAPER otomasyonu gerçek emre erişemez.')
        if o['mode']=='PAPER':
            o['status']='CANCELED'
        else:
            try:
                d=await asyncio.to_thread(self.client.request,'DELETE','/fapi/v1/order',symbol=o['symbol'],origClientOrderId=ident)
                self.merge_live(o,d)
            except ExchangeError:
                # A cancel can race a fill. Always query before touching the associated exposure.
                d=await asyncio.to_thread(self.client.request,'GET','/fapi/v1/order',symbol=o['symbol'],origClientOrderId=ident)
                self.merge_live(o,d)
        self.journal.event('cancel',dict(id=ident,status=o['status'],mode=o['mode']))
        self.persist()

    async def panic(self):
        async with self.lock:
            self.paused=True
            errors=[]
            # Cancel every terminal order, including tracked LIVE orders while the UI is in PAPER.
            for o in list(self.orders.values()):
                if o['status'] in self.ACTIVE:
                    try:
                        await self._cancel(o['id'])
                    except Exception as exc:
                        errors.append(f"{o['symbol']}: iptal doğrulanamadı ({str(exc)[:100]})")
            for p in list(self.positions.values()):
                if abs(p['qty'])<1e-10:
                    continue
                s=p['symbol']; m=self.feed.markets.get(s)
                o=None
                try:
                    if any(o['symbol']==s and o['mode']==p['mode'] and o['status'] in self.ACTIVE for o in self.orders.values()):
                        raise ValueError('Açık emir iptali kesinleşmedi; pozisyon kapanışı bekliyor.')
                    side='SELL' if p['qty']>0 else 'BUY'
                    ident='rd'+str(now_ms())+secrets.token_hex(4)
                    o=dict(id=ident,mode=p['mode'],symbol=s,side=side,positionSide=p['positionSide'],qty=abs(p['qty']),
                           price=0.,filled=0.,cum_quote=0.,status='PENDING',t=now_ms(),type='MARKET',panic=True,
                           group=getattr(self,'exit_group',None))
                    self.orders[ident]=o
                    if p['mode']=='PAPER':
                        if not m or not m.fresh(now_ms(),self.feed.c):
                            raise ValueError('Güncel fiyat yok; açık pozisyon korunuyor.')
                        remaining=o['qty']; total=0.; executed=0.
                        for price,size in (m.bids if side=='SELL' else m.asks):
                            qty=min(remaining,size)
                            total+=qty*price; executed+=qty; remaining-=qty
                            if remaining<1e-10:
                                break
                        if executed:
                            self.record_fill(o,executed,total/executed,False)
                            o['filled']=executed
                        o['status']='FILLED' if remaining<1e-10 else 'PARTIAL_EXIT'
                        if remaining>=1e-10:
                            raise ValueError('Görünür likidite yetmedi; kalan pozisyon açık.')
                    else:
                        qty=rounded(abs(p['qty']),self.feed.filters[s]['LOT_SIZE']['stepSize'])
                        actual=await asyncio.to_thread(self.client.request,'GET','/fapi/v3/positionRisk',symbol=s)
                        a=next((a for a in actual if a.get('positionSide','BOTH')==p['positionSide']),None)
                        if a is None or float(a['positionAmt'])*p['qty']<=0 or abs(float(a['positionAmt']))+1e-10<float(qty):
                            raise ValueError('Hesap pozisyonu terminal defteriyle uyuşmuyor; eşitleme gerekli.')
                        args=dict(symbol=s,side=side,type='MARKET',quantity=qty,positionSide=p['positionSide'],newClientOrderId=ident,newOrderRespType='RESULT')
                        if p['positionSide']=='BOTH':
                            args['reduceOnly']='true'
                        self.persist()  # intent is durable before sending
                        d=await asyncio.to_thread(self.client.request,'POST','/fapi/v1/order',**args)
                        self.merge_live(o,d)
                        if o['status']!='FILLED':
                            raise ValueError('Kapanış henüz dolmadı; sorgu ile izleniyor.')
                except Exception as exc:
                    if o is not None and o.get('panic') and o['status']=='PENDING':
                        o['status']='UNKNOWN' if p['mode']=='LIVE' else 'REJECTED'
                    errors.append(s+': '+str(exc)[:160])
            self.persist()
            result=dict(paused=True,errors=errors,remaining_positions=sum(abs(p['qty'])>1e-10 for p in self.positions.values()))
            self.journal.event('panic',result)
            return result

    async def set_mode(self,mode):
        async with self.lock:
            if self.paper_only and mode!='PAPER':
                raise ValueError('Otomasyonun canlı emir modu yok; yalnız PAPER kullanılabilir.')
            if mode not in ('PAPER','LIVE'):
                raise ValueError('Mod geçersiz.')
            if mode==self.mode:
                return
            if self.active() or any(p['mode']==self.mode and abs(p['qty'])>1e-10 for p in self.positions.values()):
                raise ValueError('Önce bu moddaki açık emirleri ve pozisyonları kapat.')
            if mode=='LIVE':
                if not self.client.connected:
                    raise ValueError('Önce Binance API bağlantısını kur.')
                if self.sync_error:
                    raise ValueError('Canlı eşitleme hatası var; bağlantıyı yenile.')
            self.mode=mode
            self.journal.event('mode',dict(mode=mode))

    async def poll_live(self):
        while True:
            if self.client.connected:
                try:
                    async with self.lock:
                        for o in self.active('LIVE'):
                            d=await asyncio.to_thread(self.client.request,'GET','/fapi/v1/order',symbol=o['symbol'],origClientOrderId=o['id'])
                            self.merge_live(o,d)
                        self.persist()
                        self.sync_error=None
                except Exception as exc:
                    self.sync_error=str(exc)[:160]
            await asyncio.sleep(2)

    def snapshot(self):
        positions=[]
        for p in self.positions.values():
            if abs(p['qty'])<1e-10:
                continue
            m=self.feed.markets.get(p['symbol'])
            mid=m.mid() if m else None
            positions.append({**p,'unrealized':p['qty']*(mid-p['avg']) if mid else None,
                              'fresh':bool(m and m.fresh(now_ms(),self.feed.c))})
        return dict(mode=self.mode,paused=self.paused,connected=self.client.connected,hedge=self.client.hedge,
                    orders=sorted(self.orders.values(),key=lambda o:o['t'],reverse=True)[:100],positions=positions,
                    fills=list(self.fills),realized=self.realized,sync_error=self.sync_error,
                    live_fee_status='Canlı komisyon/funding bu ekranda uzlaştırılmadı.')


def math_finite(value):
    import math
    return isinstance(value,(int,float)) and math.isfinite(value)
