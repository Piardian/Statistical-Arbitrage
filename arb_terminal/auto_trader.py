"""One pair at a time, isolated PAPER account, frozen entry model, durable exits."""
import asyncio
from copy import deepcopy
from datetime import datetime
import math
import secrets
from zoneinfo import ZoneInfo
from engine import now_ms,public
from broker import Broker
from performance import rule_id

DEFAULTS=dict(entry_z=2.5,exit_z=.5,stop_z=4.,gross_usd=200.,max_trade_loss_usd=3.,
              daily_loss_usd=10.,max_holding_seconds=1800,entry_timeout_seconds=10,
              max_unhedged_seconds=2,cooldown_seconds=300,funding_buffer_seconds=60,
              taker_hedge=True,repeg_enabled=True,max_repegs=3,
              require_cointegration=True,max_half_life_minutes=45.,min_adf_stat=-1.95,
              min_flow_score=-0.30,flow_window_seconds=15,min_expected_edge_bps=20.0)


class PaperOnlyClient:
    connected=False
    hedge=False
    def request(self,*args,**kwargs):
        raise RuntimeError('PAPER otomasyonu hiçbir özel borsa ucuna erişemez.')


def day(t):
    return datetime.fromtimestamp(t/1000,ZoneInfo('Europe/Istanbul')).date().isoformat()


class AutoTrader:
    def __init__(self,feed,manual,journal):
        self.feed,self.manual,self.journal=feed,manual,journal
        self.paper=Broker(feed,journal,PaperOnlyClient(),namespace='auto_',bind_feed=False,rate_limit_ms=0,paper_only=True)
        self.rules={**DEFAULTS,**journal.load('auto_rules',{})}
        self.enabled=False
        self.active=journal.load('auto_active',None)
        self.trades=journal.load('auto_trades',[])
        self.cooldowns=journal.load('auto_cooldowns',{})
        self.armed={}
        self.blocked={}
        self.lock=asyncio.Lock()
        self.message='Başlatılmadı · yalnız PAPER'
        self.last_error=None
        self.recovery=bool(self.active or self.paper.active() or any(abs(p['qty'])>1e-10 for p in self.paper.positions.values()))
        self.last_funding_sync=0
        self.last_persist=0
        self.funding_task=None

    def save(self,trades=False):
        items={'auto_active':self.active,'auto_cooldowns':self.cooldowns,
               'auto_orders':self.paper.orders,'auto_positions':self.paper.positions,
               'auto_fills':list(self.paper.fills),'auto_realized':self.paper.realized,
               'auto_paused':self.paper.paused}
        sig=(len(self.trades),id(self.trades[-1]) if self.trades else 0,sum(1 for t in self.trades if t.get('funding_pending')))
        if trades or sig!=getattr(self,'_trades_sig',None):
            items['auto_trades']=self.trades
            self._trades_sig=sig
        self.journal.put_many(items)
        self.last_persist=now_ms()

    def fills(self,trade):
        # Read the durable full journal; the UI's last-100-fill ring is not an accounting source.
        rows=self.journal.db.execute("SELECT payload FROM events WHERE kind='fill' AND id>? ORDER BY id",(trade['event_start'],))
        import json
        return [r for (payload,) in rows if (r:=json.loads(payload)).get('group')==trade['id']]

    def pnl(self,trade):
        fills=self.fills(trade)
        cash=0.;qty={}
        fees=0.
        for f in fills:
            q=f['qty']*(1 if f['side']=='BUY' else -1)
            qty[f['symbol']]=qty.get(f['symbol'],0.)+q
            cash-=q*f['price'];fees+=f['fee'] or 0.
        for s,q in qty.items():
            if abs(q)>1e-10:
                mid=self.feed.markets[s].mid()
                if mid is None:
                    return None
                cash+=q*mid
        return cash-fees

    def daily(self,now):
        return sum(t['net_usd'] for t in self.trades if day(t['closed_ms'])==day(now) and t.get('net_usd') is not None)

    def has_pending_funding(self):
        return any(t.get('funding_pending') for t in self.trades)

    async def start(self):
        async with self.lock:
            if self.manual.mode!='PAPER':
                raise ValueError('Otomasyon yalnız PAPER modunda başlatılabilir.')
            if self.manual.paused:
                raise ValueError('Panik kilidi açık. Önce “Emirleri yeniden aç” düğmesine bas.')
            if self.recovery or self.active:
                raise ValueError('Önce kalan otomatik işlem kapatılmalı.')
            if self.daily(now_ms())<=-self.rules['daily_loss_usd']:
                raise ValueError('Bugünkü sanal zarar sınırına ulaşıldı.')
            if self.has_pending_funding():
                raise ValueError('Önce funding hesaplamasının tamamlanması bekleniyor.')
            self.enabled=True
            self.paper.paused=False
            self.message='Açık · uygun çift sinyali bekleniyor'
            self.last_error=None
            self.journal.event('auto_started',dict(rules=self.rules,mode='PAPER'))
            self.save()

    async def stop(self,immediate=False):
        async with self.lock:
            self.enabled=False
            if self.active:
                await self.begin_exit('Kullanıcı durdurdu',now_ms(),immediate=immediate)
                if immediate:
                    await self.close(now_ms())
            else:
                result=await self.paper.panic()
                self.message='Kapalı' if not result['errors'] else 'Kapalı · kalan risk için fiyat bekleniyor'
                self.recovery=bool(result['remaining_positions'] or result['errors'])
            self.save()
            return self.snapshot()

    async def configure(self,values):
        async with self.lock:
            if self.enabled or self.active:
                raise ValueError('Kuralları değiştirmek için önce otomasyonu durdur.')
            candidate={**self.rules,**values}
            if not 0<candidate['exit_z']<candidate['entry_z']<candidate['stop_z']:
                raise ValueError('Eşik sırası: çıkış < giriş < stop olmalı.')
            self.rules=candidate
            self.journal.put('auto_rules',candidate)
            return candidate

    async def open(self,p,now):
        if self.paper.mode!='PAPER' or self.manual.mode!='PAPER':
            raise ValueError('Yalnız PAPER otomasyonu kullanılabilir.')
        y,x=p['y'],p['x']
        model=deepcopy(self.feed.models.get(p['name']))
        if not model or not .1<=model['beta']<=5:
            raise ValueError('Pozitif ve uygulanabilir hedge oranı bekleniyor.')
        if self.rules.get('require_cointegration',True):
            if 'cointegrated' in model and not model['cointegrated']:
                raise ValueError('Eşbütünleşme/yarı ömür filtresi geçmedi.')
            if model.get('half_life') is not None and model['half_life']>self.rules.get('max_half_life_minutes',45.):
                raise ValueError('Yarı ömür sınırı aşıldı.')
            if model.get('adf_stat') is not None and model['adf_stat']>self.rules.get('min_adf_stat',-1.95):
                raise ValueError('ADF durağanlık testi geçmedi.')
        beta=model['beta']
        expected_edge_bp=abs(abs(p['z'])-self.rules['exit_z'])*model.get('sd',0)*10000
        if expected_edge_bp<self.rules.get('min_expected_edge_bps',20.0):
            raise ValueError(f'Beklenen marj ({expected_edge_bp:.1f} bp) komisyon eşiğinin ({self.rules.get("min_expected_edge_bps",20.0):.1f} bp) altında.')
        ym,xm=self.feed.markets[y],self.feed.markets[x]
        for m in (ym,xm):
            if not m.fresh(now,self.feed.c):
                raise ValueError('İki bacak için güncel kotasyon gerekli.')
            if getattr(m,'contract_type','PERPETUAL')=='PERPETUAL':
                if not m.next_funding_ms or now-m.mark_t>5000:
                    raise ValueError('Funding zaman bilgisi bekleniyor.')
                if m.next_funding_ms-(now+self.feed.clock_offset)<(self.rules['max_holding_seconds']+self.rules['funding_buffer_seconds'])*1000:
                    raise ValueError('Funding saatine yakın; yeni işlem açılmıyor.')
        win_ms=self.rules.get('flow_window_seconds',15)*1000
        ofi_y=ym.flow_imbalance(now+self.feed.clock_offset,win_ms)
        ofi_x=xm.flow_imbalance(now+self.feed.clock_offset,win_ms)
        if ofi_y is not None and ofi_x is not None:
            sig_side=-1.0 if p['z']>0 else 1.0
            flow_score=sig_side*(ofi_y-beta*ofi_x)/(1.0+abs(beta))
            if flow_score<self.rules.get('min_flow_score',-0.30):
                raise ValueError('Agresif emir akışı ters yönde (OFI filtresi).')
        side_y='BUY' if p['z']<0 else 'SELL'
        side_x='SELL' if side_y=='BUY' else 'BUY'
        usd_y=self.rules['gross_usd']/(1+beta)
        usd_x=self.rules['gross_usd']-usd_y
        # Validate both legs before submitting either one. Never round a small leg up beyond budget.
        py,qy=self.paper.spec(y,side_y,usd_y)
        px,qx=self.paper.spec(x,side_x,usd_x)
        # Do not start a passive pair when either displayed top-of-book level
        # cannot cover the complete leg. This is only a pre-trade liquidity
        # gate; it does not claim queue priority or guarantee a fill.
        def visible_at(m,side,price):
            levels=m.bids if side=='BUY' else m.asks
            return sum(float(size) for level_price,size in levels if abs(float(level_price)-float(price))<1e-12)
        if visible_at(ym,side_y,py)+1e-12<float(qy) or visible_at(xm,side_x,px)+1e-12<float(qx):
            raise ValueError('İki pasif bacak için görünür üst kademe likiditesi yetersiz.')
        realized_ratio=float(px)*float(qx)/(float(py)*float(qy))
        if abs(realized_ratio/beta-1)>.05:
            raise ValueError('Borsa miktar adımları hedge oranını %5 üzerinde bozuyor.')
        ident='auto'+str(now)+secrets.token_hex(3)
        event_start=self.journal.db.execute('SELECT COALESCE(MAX(id),0) FROM events').fetchone()[0]
        self.active=dict(id=ident,pair=p['name'],y=y,x=x,model=model,state='ENTERING',opened_ms=now,
                         entry_z=p['z'],side=1 if side_y=='BUY' else -1,orders=[],event_start=event_start,
                         unhedged_since=None,first_fill_ms=None,exit_reason=None,exit_due=None,repegs=0,
                         funding_times={y:ym.next_funding_ms or 0,x:xm.next_funding_ms or 0},clock_offset=self.feed.clock_offset)
        self.active.update(rules_at_entry=deepcopy(self.rules),rule_version=rule_id(self.rules))
        self.paper.paused=False
        try:
            for s,side,usd in ((y,side_y,usd_y),(x,side_x,usd_x)):
                o=await self.paper.place(s,side,usd,ident+'-'+s,group=ident)
                self.active['orders'].append(o['id'])
        except Exception:
            await self.begin_exit('İki bacak girişi tamamlanamadı',now,immediate=True)
            raise
        self.armed[p['name']]=False
        self.message=p['name'].replace('USDT','')+' · iki pasif bacak bekliyor'
        self.journal.event('auto_pair_open',deepcopy(self.active))
        self.save()

    def frozen_z(self,trade):
        ym,xm=self.feed.markets[trade['y']],self.feed.markets[trade['x']]
        if ym.mid() is None or xm.mid() is None:
            return None
        m=trade['model']
        return (math.log(ym.mid())-m['alpha']-m['beta']*math.log(xm.mid())-m['mean'])/m['sd']

    async def begin_exit(self,reason,now,immediate=False):
        a=self.active
        if not a:
            return
        if a['state']!='EXITING':
            a.update(state='EXITING',exit_reason=reason,exit_due=now+(0 if immediate else self.feed.c['paper_latency_ms']),exit_immediate=immediate)
            for ident in a['orders']:
                await self.paper.cancel(ident)
            self.message=reason+' · iki bacak kapatılıyor'
            self.save()
        elif immediate:
            a['exit_due']=min(a['exit_due'],now)
            a['exit_immediate']=True

    async def close(self,now):
        a=self.active
        if not a or now<a['exit_due']:
            return
        # An order is only filled at quotes received after the modeled exit delay.
        for p in self.paper.positions.values():
            if abs(p['qty'])<1e-10:
                continue
            m=self.feed.markets[p['symbol']]
            if not m.fresh(now,self.feed.c) or (not a.get('exit_immediate') and m.quote_t<a['exit_due']):
                self.message=a['exit_reason']+' · güncel kapanış fiyatı bekleniyor'
                return
        # Tag the market-exit fills with the same pair group for exact trade accounting.
        self.paper.exit_group=a['id']
        result=await self.paper.panic()
        self.paper.exit_group=None
        if result['remaining_positions'] or result['errors']:
            self.last_error=' / '.join(result['errors'])
            self.message='Kısmi kapanış · kalan miktar için tekrar deneniyor'
            self.save()
            return
        self.paper.paused=False
        fills=self.fills(a)
        gross=0.;fees=0.
        for f in fills:
            signed=f['qty']*(1 if f['side']=='BUY' else -1)
            gross-=signed*f['price'];fees+=f['fee'] or 0.
        trade={**a,'state':'CLOSED','closed_ms':now,'fills':fills,'gross_usd':gross,'fees_usd':fees,
               'funding_usd':0.,'funding_pending':False,'net_usd':gross-fees,
               'had_fill':bool(fills),'exit_z':self.frozen_z(a),
               'entry_complete':bool(a.get('entry_complete') or (len(a['orders'])>=2 and all(self.paper.orders[i]['filled']>=self.paper.orders[i]['qty']-1e-10 for i in a['orders'])))}
        crossed=any(ft>0 and ft<=now+a['clock_offset'] for ft in a['funding_times'].values()) and bool(fills)
        if crossed:
            trade.update(funding_pending=True,net_usd=None)
        self.trades.append(trade)
        self.cooldowns[a['pair']]=now+self.rules['cooldown_seconds']*1000
        self.active=None
        self.recovery=False
        self.message='Açık · yeni sinyal bekleniyor' if self.enabled else 'Kapalı'
        self.journal.event('auto_pair_closed',deepcopy(trade))
        self.save(trades=True)

    async def reconcile_funding(self,now):
        if now-self.last_funding_sync<30000:
            return
        self.last_funding_sync=now
        for trade in self.trades:
            if not trade.get('funding_pending'):
                continue
            total=0.;complete=True
            for s in (trade['y'],trade['x']):
                expected=trade['funding_times'].get(s) or 0
                if expected<=0:
                    continue
                try:
                    rows=await asyncio.to_thread(public,'fundingRate',symbol=s,
                         startTime=int(trade['opened_ms']+trade['clock_offset']),
                         endTime=int(trade['closed_ms']+trade['clock_offset']),limit=1000)
                    q_expected=sum(f['qty']*(1 if f['side']=='BUY' else -1) for f in trade['fills']
                                   if f['symbol']==s and f['t']+trade['clock_offset']<expected)
                    if expected<=trade['closed_ms']+trade['clock_offset'] and abs(q_expected)>1e-10 and not any(int(r['fundingTime'])==expected for r in rows):
                        complete=False
                    for r in rows:
                        ft=int(r['fundingTime'])
                        q=sum(f['qty']*(1 if f['side']=='BUY' else -1) for f in trade['fills']
                              if f['symbol']==s and f['t']+trade['clock_offset']<ft)
                        if abs(q)<1e-10:
                            continue
                        if not r.get('markPrice'):
                            complete=False
                            continue
                        total-=q*float(r['markPrice'])*float(r['fundingRate'])
                except Exception:
                    complete=False
            if complete:
                trade.update(funding_usd=total,funding_pending=False,net_usd=trade['gross_usd']-trade['fees_usd']+total)
                self.journal.event('auto_funding_reconciled',dict(id=trade['id'],funding_usd=total))
                self.save(trades=True)

    async def repeg_order(self,a,idx,o,now):
        if not self.rules.get('repeg_enabled',True) or a.get('repegs',0)>=self.rules.get('max_repegs',3):
            return False
        if o['filled']>1e-10:
            return False
        z=self.frozen_z(a)
        if z is None or abs(z)<self.rules['entry_z']*0.9 or z*a['entry_z']<=0:
            return False
        usd_leg=o['qty']*o['price']
        await self.paper.cancel(o['id'])
        try:
            p_new,q_new=self.paper.spec(o['symbol'],o['side'],usd_leg)
            m=self.feed.markets[o['symbol']]
            levels=m.bids if o['side']=='BUY' else m.asks
            vis=sum(float(sz) for lp,sz in levels if abs(float(lp)-float(p_new))<1e-12)
            if vis+1e-12<float(q_new):
                return False
            repeg_num=a.get('repegs',0)+1
            new_o=await self.paper.place(o['symbol'],o['side'],usd_leg,f"{a['id']}-repeg-{repeg_num}-{o['symbol']}",group=a['id'])
        except ValueError:
            return False
        a['orders'][idx]=new_o['id']
        a['repegs']=repeg_num
        self.message=a['pair'].replace('USDT','')+f' · BBO güncellendi (#{repeg_num})'
        self.journal.event('auto_pair_repeg',dict(id=a['id'],symbol=o['symbol'],repeg=repeg_num,price=new_o['price']))
        self.save()
        return True

    async def complete_with_taker_hedge(self,a,now):
        if len(a['orders'])!=2:
            return False
        for ident in list(a['orders']):
            await self.paper.cancel(ident)
        orders=[self.paper.orders[i] for i in a['orders']]
        fracs=[o['filled']/o['qty'] for o in orders]
        lead_idx=0 if fracs[0]>=fracs[1] else 1
        lag_idx=1-lead_idx
        lead,lag=orders[lead_idx],orders[lag_idx]
        if lead['filled']<=1e-10:
            return False
        target_fraction=lead['filled']/lead['qty']
        missing_qty=max(0.,lag['qty']*target_fraction-lag['filled'])
        if missing_qty<=1e-10:
            lead['qty']=lead['filled']
            lead['status']='FILLED'
            self.paper.persist()
            return True
        try:
            hedge_o=await self.paper.place_market(lag['symbol'],lag['side'],missing_qty,f"{a['id']}-hedge-{lag['symbol']}-{now}",group=a['id'])
        except ValueError as exc:
            self.last_error=str(exc)
            return False
        lead['qty']=lead['filled']
        lead['status']='FILLED'
        if lag['filled']<=1e-10:
            a['orders'][lag_idx]=hedge_o['id']
        else:
            lag['qty']=lag['filled']
            lag['status']='FILLED'
            a['orders'].append(hedge_o['id'])
        self.paper.persist()
        self.journal.event('auto_taker_hedge',dict(id=a['id'],symbol=lag['symbol'],qty=hedge_o['qty'],price=hedge_o['price']))
        return True

    async def step(self):
        async with self.lock:
            now=now_ms()
            if self.recovery:
                self.enabled=False
                if self.active:
                    await self.begin_exit('Yeniden başlatma sonrası kalan risk',now,immediate=True)
                else:
                    result=await self.paper.panic()
                    self.recovery=bool(result['remaining_positions'] or result['errors'])
                    self.message='Kalan risk için fiyat bekleniyor' if self.recovery else 'Kapalı · yeniden başlatma tamamlandı'
            a=self.active
            if a:
                if self.manual.mode!='PAPER' or self.manual.paused or self.paper.mode!='PAPER':
                    self.enabled=False
                    await self.begin_exit('Mod/panik kilidi',now)
                fresh=all(self.feed.markets[s].fresh(now,self.feed.c) for s in (a['y'],a['x']))
                z=self.frozen_z(a) if fresh else None
                pnl=self.pnl(a)
                if a['state']!='EXITING':
                    reason=None
                    if not fresh:
                        reason='Veri kesintisi'
                    elif z is not None and abs(z)>=self.rules['stop_z']:
                        reason='Z-score stop'
                    elif z is not None and (abs(z)<=self.rules['exit_z'] or a['side']*z>=0):
                        reason='Fark kapandı'
                    elif pnl is not None and pnl<=-self.rules['max_trade_loss_usd']:
                        reason='İşlem zarar sınırı'
                    elif self.daily(now)+(pnl or 0.)<=-self.rules['daily_loss_usd']:
                        self.enabled=False;reason='Günlük zarar sınırı'
                    elif now-a['opened_ms']>=self.rules['max_holding_seconds']*1000:
                        reason='Süre sınırı'
                    elif any(ft>0 and now+a['clock_offset']>=ft-self.rules['funding_buffer_seconds']*1000 for ft in a['funding_times'].values()):
                        reason='Funding öncesi kapanış'
                    if reason:
                        await self.begin_exit(reason,now)
                    elif a['state']=='ENTERING':
                        orders=[self.paper.orders[i] for i in a['orders']]
                        fractions=[o['filled']/o['qty'] for o in orders]
                        if len(orders)==2 and all(o['status']=='FILLED' for o in orders):
                            a['state']='OPEN';self.message=a['pair'].replace('USDT','')+' · iki bacak açık';self.save()
                        elif fractions and max(fractions)>0:
                            if max(fractions)-min(fractions)>.1:
                                if a['unhedged_since'] is None:
                                    a['unhedged_since']=now
                                if now-a['unhedged_since']>=self.rules['max_unhedged_seconds']*1000 or any(o['status'] in ('REJECTED','CANCELED') for o in orders):
                                    if self.rules.get('taker_hedge',True) and await self.complete_with_taker_hedge(a,now):
                                        a['state']='OPEN'
                                        a['unhedged_since']=None
                                        a['entry_complete']=True
                                        self.message=a['pair'].replace('USDT','')+' · iki bacak açık (taker hedge)'
                                        self.save()
                                    else:
                                        await self.begin_exit('Tek bacak/kısmi hedge zaman aşımı',now)
                            else:
                                a['unhedged_since']=None
                                if now-a['opened_ms']>=self.rules['entry_timeout_seconds']*1000:
                                    await self.begin_exit('Dolum zaman aşımı',now)
                        else:
                            if now-a['opened_ms']>=self.rules['entry_timeout_seconds']*1000:
                                await self.begin_exit('Dolum zaman aşımı',now)
                            else:
                                for idx,o in enumerate(orders):
                                    m=self.feed.markets[o['symbol']]
                                    best=m.bid if o['side']=='BUY' else m.ask
                                    drifted=o['status']=='NEW' and now-o.get('activated',now)>=1000 and best>0 and abs(best-o['price'])>1e-12
                                    if o['status'] in ('REJECTED','CANCELED') or drifted:
                                        if await self.repeg_order(a,idx,o,now):
                                            break
                                        if o['status'] in ('REJECTED','CANCELED'):
                                            await self.begin_exit('Pasif bacak reddedildi',now)
                                            break
                if self.active and self.active['state']=='EXITING':
                    await self.close(now)
                elif now-self.last_persist>1000:
                    self.save()
                return
            if not self.enabled:
                return
            if self.manual.mode!='PAPER' or self.manual.paused:
                self.enabled=False;self.message='Mod/panik kilidi nedeniyle durdu';return
            if self.daily(now)<=-self.rules['daily_loss_usd']:
                self.enabled=False;self.message='Günlük sanal zarar sınırında durdu';return
            if self.has_pending_funding():
                self.message='Funding hesabı tamamlanmadan yeni işlem açılmıyor';return
            candidates=[]
            for p in self.feed.pairs.values():
                z=p.get('z')
                if z is not None and abs(z)<self.rules['entry_z']*.8:
                    self.armed[p['name']]=True
                if (p.get('ready') and z is not None and self.rules['entry_z']<=abs(z)<self.rules['stop_z']
                    and self.armed.get(p['name'],True) and now>=self.cooldowns.get(p['name'],0)):
                    candidates.append(p)
            for p in sorted(candidates,key=lambda p:abs(p['z']),reverse=True):
                try:
                    await self.open(p,now)
                    self.blocked.pop(p['name'],None)
                    return
                except ValueError as exc:
                    self.blocked[p['name']]=str(exc)
                    self.cooldowns[p['name']]=now+60000
                    if self.active:
                        return
            self.message='Açık · uygun sinyal/dolum koşulları bekleniyor'

    async def run(self):
        try:
            while True:
                try:
                    await self.step()
                    # Public funding queries must never hold the emergency-control lock.
                    if (not self.active and self.has_pending_funding() and now_ms()-self.last_funding_sync>=30000
                        and (self.funding_task is None or self.funding_task.done())):
                        self.funding_task=asyncio.create_task(self.reconcile_funding(now_ms()))
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.enabled=False
                    self.last_error=str(exc)[:200]
                    self.message='Hata nedeniyle yeni girişler durdu; kalan risk izleniyor'
                    if self.active:
                        async with self.lock:
                            await self.begin_exit('Otomasyon hatası',now_ms(),immediate=True)
                    self.save()
                await asyncio.sleep(.25)
        finally:
            if self.funding_task is not None:
                self.funding_task.cancel()
                await asyncio.gather(self.funding_task,return_exceptions=True)

    def snapshot(self):
        a=deepcopy(self.active)
        if a:
            a['current_z']=self.frozen_z(a)
            a['pnl_usd']=self.pnl(a)
        completed=[t for t in self.trades if t['had_fill']]
        return dict(enabled=self.enabled,mode='PAPER',message=self.message,rules=self.rules,active=a,
                    last_error=self.last_error,blocked=self.blocked,closed_pair_trades=len(completed),
                    daily_net_usd=self.daily(now_ms()),funding_pending=self.has_pending_funding(),
                    total_net_usd=sum(t['net_usd'] for t in completed if t.get('net_usd') is not None),
                    trades=[{k:v for k,v in t.items() if k not in ('model','fills')} for t in reversed(self.trades[-100:])],
                    broker=self.paper.snapshot(),recovery=self.recovery)
