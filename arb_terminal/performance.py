"""Read-only, cost-reconciled reporting over the complete durable pair history."""
from collections import Counter,defaultdict
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import sqlite3
from engine import WORK,now_ms

TZ=ZoneInfo('Europe/Istanbul')
LABELS={'target':'Hedef / fark kapandı','stop':'Stop / zarar sınırı','time':'Süre doldu',
        'execution':'Dolum / hedge sorunu','data':'Veri kesintisi','manual':'Kullanıcı / panik',
        'system':'Yeniden başlatma / hata','funding':'Funding öncesi','other':'Diğer'}


def reason_kind(reason):
    if reason=='Fark kapandı':return 'target'
    if reason in ('Z-score stop','İşlem zarar sınırı','Günlük zarar sınırı'):return 'stop'
    if reason=='Süre sınırı':return 'time'
    if reason in ('Pasif bacak reddedildi','Dolum zaman aşımı','Tek bacak/kısmi hedge zaman aşımı','İki bacak girişi tamamlanamadı'):return 'execution'
    if reason=='Veri kesintisi':return 'data'
    if reason in ('Kullanıcı durdurdu','Mod/panik kilidi'):return 'manual'
    if reason in ('Yeniden başlatma sonrası kalan risk','Otomasyon hatası'):return 'system'
    if reason=='Funding öncesi kapanış':return 'funding'
    return 'other'


def rule_id(rules):
    return hashlib.sha256(json.dumps(rules,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()[:12]


def finite(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)


def local_iso(t):
    return datetime.fromtimestamp(t/1000,TZ).isoformat(timespec='seconds')


def date_range(period,now,from_date=None,to_date=None):
    local=datetime.fromtimestamp(now/1000,TZ)
    if period=='all':return None,now+1
    if period=='today':return int(local.replace(hour=0,minute=0,second=0,microsecond=0).timestamp()*1000),now+1
    if period in ('7d','30d'):return now-int(period[:-1])*86400000,now+1
    if period=='custom':
        if not from_date or not to_date:raise ValueError('Başlangıç ve bitiş tarihini seç.')
        try:
            start=datetime.strptime(from_date,'%Y-%m-%d').replace(tzinfo=TZ)
            end=datetime.strptime(to_date,'%Y-%m-%d').replace(tzinfo=TZ)+timedelta(days=1)
        except ValueError:
            raise ValueError('Tarih biçimi YYYY-AA-GG olmalı.') from None
        if start>=end:raise ValueError('Bitiş başlangıçtan önce olamaz.')
        return int(start.timestamp()*1000),min(int(end.timestamp()*1000),now+1)
    raise ValueError('Geçersiz rapor dönemi.')


def normalize(t,orders):
    filled=bool(t.get('had_fill'))
    gross,fees,funding,net=(t.get(k) for k in ('gross_usd','fees_usd','funding_usd','net_usd'))
    complete=filled and not t.get('funding_pending') and all(finite(v) for v in (gross,fees,funding,net))
    accounting_error=complete and abs(net-(gross-fees+funding))>1e-6
    if accounting_error:complete=False
    entry_complete=t.get('entry_complete')
    if entry_complete is None and t.get('orders'):
        records=[orders.get(i) for i in t['orders']]
        if all(o is not None for o in records):
            entry_complete=len(records)==2 and all(o['filled']>=o['qty']-1e-10 for o in records)
    return dict(id=t['id'],pair=t.get('pair','?'),opened_ms=t['opened_ms'],closed_ms=t['closed_ms'],
        opened_at=local_iso(t['opened_ms']),closed_at=local_iso(t['closed_ms']),
        holding_seconds=max(0,(t['closed_ms']-t['opened_ms'])/1000),
        had_fill=filled,entry_complete=entry_complete,entry_z=t.get('entry_z'),exit_z=t.get('exit_z'),
        exit_reason=t.get('exit_reason','Bilinmiyor'),category=reason_kind(t.get('exit_reason')),
        gross_usd=gross if finite(gross) else None,fees_usd=fees if finite(fees) else None,
        funding_usd=funding if finite(funding) else None,net_usd=net if complete else (0. if not filled else None),
        accounting_complete=bool(complete),accounting_error=bool(accounting_error),
        funding_pending=bool(t.get('funding_pending')),rule_version=t.get('rule_version','legacy'),
        beta=t.get('model',{}).get('beta'),rules_json=json.dumps(t.get('rules_at_entry'),ensure_ascii=False,sort_keys=True) if t.get('rules_at_entry') else None,
        outcome=('no_fill' if not filled else 'pending' if not complete else 'win' if net>1e-9 else 'loss' if net< -1e-9 else 'flat'))


def summarize(rows):
    fills=[r for r in rows if r['had_fill']]
    settled=[r for r in fills if r['accounting_complete']]
    pending=len(fills)-len(settled)
    positives=[r['net_usd'] for r in settled if r['outcome']=='win']
    negatives=[r['net_usd'] for r in settled if r['outcome']=='loss']
    profit=sum(positives);loss=-sum(negatives);known=sum(r['net_usd'] for r in settled)
    reasons=Counter(r['category'] for r in fills)
    curve=peak=drawdown=0.
    for r in sorted(settled,key=lambda r:(r['closed_ms'],r['id'])):
        curve+=r['net_usd'];peak=max(peak,curve);drawdown=max(drawdown,peak-curve)
    return dict(attempts=len(rows),closed_with_fills=len(fills),unfilled_attempts=len(rows)-len(fills),
                full_pairs=sum(r['entry_complete'] is True for r in fills),
                partial_entries=sum(r['entry_complete'] is False for r in fills),
                unknown_entry_completion=sum(r['entry_complete'] is None for r in fills),
                settled_count=len(settled),pending_count=pending,wins=len(positives),losses=len(negatives),
                flats=sum(r['outcome']=='flat' for r in settled),
                total_profit_usd=profit,total_loss_usd=loss,known_net_usd=known,net_usd=known if not pending else None,
                gross_pnl_usd=sum(r['gross_usd'] or 0 for r in fills),fees_usd=sum(r['fees_usd'] or 0 for r in fills),
                funding_usd=sum(r['funding_usd'] or 0 for r in settled),
                win_rate_pct=len(positives)/len(settled)*100 if settled else None,
                mean_net_usd=known/len(settled) if settled else None,
                profit_factor=profit/loss if loss>0 else None,no_losses=bool(profit>0 and loss==0),
                target_closes=reasons['target'],stop_closes=reasons['stop'],
                target_wins=sum(r['category']=='target' and r['outcome']=='win' for r in settled),
                target_losses=sum(r['category']=='target' and r['outcome']=='loss' for r in settled),
                closed_drawdown_usd=drawdown if not pending else None,
                accounting_errors=sum(r['accounting_error'] for r in rows))


def report(trades,orders,period='30d',from_date=None,to_date=None,pair=None,version=None,offset=0,limit=50,now=None):
    now=now_ms() if now is None else now
    start,end=date_range(period,now,from_date,to_date)
    # Idempotent reporting: one pair group is one record, never two legs or duplicate journal rows.
    unique={t['id']:t for t in trades}
    all_rows=[normalize(t,orders) for t in unique.values()]
    rows=[r for r in all_rows if (start is None or r['closed_ms']>=start) and r['closed_ms']<end
          and (not pair or r['pair']==pair) and (not version or r['rule_version']==version)]
    rows.sort(key=lambda r:(r['closed_ms'],r['id']))
    stats=summarize(rows)
    by_pair=defaultdict(list);by_day=defaultdict(list);by_reason=defaultdict(list);by_version=defaultdict(list)
    curve=[];cumulative=0.
    for r in rows:
        by_pair[r['pair']].append(r);by_day[r['closed_at'][:10]].append(r);by_reason[r['category']].append(r)
        by_version[r['rule_version']].append(r)
        if r['had_fill'] and r['accounting_complete']:
            cumulative+=r['net_usd'];curve.append(dict(t=r['closed_ms'],net_usd=cumulative,trade_net_usd=r['net_usd']))
    return dict(mode='PAPER',generated_ms=now,timezone='Europe/Istanbul',period=period,start_ms=start,end_ms=end,
        stats=stats,equity_curve=curve,
        by_pair=[dict(pair=k,**summarize(v)) for k,v in sorted(by_pair.items())],
        by_day=[dict(day=k,**summarize(v)) for k,v in sorted(by_day.items())],
        by_reason=[dict(category=k,label=LABELS[k],**summarize(v)) for k,v in sorted(by_reason.items())],
        by_version=[dict(version=k,**summarize(v)) for k,v in sorted(by_version.items())],
        rows=list(reversed(rows))[offset:offset+limit],total_rows=len(rows),offset=offset,limit=limit,
        pair_options=sorted({r['pair'] for r in all_rows}),version_options=sorted({r['rule_version'] for r in all_rows}),
        mixed_versions=len(by_version)>1,duplicates_collapsed=len(trades)-len(unique),
        first_record_ms=min((r['opened_ms'] for r in all_rows),default=None),
        notes=['Hedefe ulaşma kâr garantisi değildir; hedef/stop sayısı ile kazanan/kaybeden sayısı ayrıdır.',
               'Dolumsuz giriş denemeleri kazanan/kaybeden işlem sayılmaz; kısmi bacak kapanışları maliyete dahildir.',
               'Funding veya muhasebe hesabı eksik işlemler net toplamı tamamlanmamış gösterir.',
               'Eğri ve düşüş yalnız kapanmış sonuçlardır; açık pozisyonun ve işlem içi riskin tam ölçüsü değildir.'])


def export_csv(trades,orders,**kwargs):
    kwargs.pop('offset',None);kwargs.pop('limit',None)
    data=report(trades,orders,offset=0,limit=max(1,len(trades)),**kwargs)
    output=io.StringIO(newline='')
    cols=['id','pair','opened_at','closed_at','holding_seconds','had_fill','entry_complete','entry_z','exit_z',
          'exit_reason','category','outcome','gross_usd','fees_usd','funding_usd','net_usd','accounting_complete','rule_version','beta','rules_json']
    writer=csv.DictWriter(output,fieldnames=cols,extrasaction='ignore')
    writer.writeheader()
    for row in reversed(data['rows']):
        safe={k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v) for k,v in row.items()}
        writer.writerow(safe)
    return output.getvalue().encode('utf-8-sig')


class DailyBackup:
    def __init__(self,journal,directory=None):
        self.journal=journal
        self.directory=Path(directory or WORK/'backups')
        self.directory.mkdir(parents=True,exist_ok=True)
        self.last_error=None

    def ensure(self):
        target=self.directory/('terminal-'+datetime.now(TZ).strftime('%Y-%m-%d')+'.sqlite')
        if target.exists():return
        temp=target.with_suffix('.sqlite.tmp')
        try:
            destination=sqlite3.connect(temp)
            try:
                self.journal.db.backup(destination)
                if destination.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                    raise RuntimeError('Yedek bütünlük kontrolü geçmedi.')
                destination.commit()
            finally:
                destination.close()
            temp.replace(target)
            self.last_error=None
        except Exception:
            self.last_error='Günlük veritabanı yedeği oluşturulamadı.'

    def status(self):
        files=sorted(self.directory.glob('terminal-*.sqlite'))
        return dict(last_backup_day=files[-1].stem.removeprefix('terminal-') if files else None,
                    backup_count=len(files),error=self.last_error)
