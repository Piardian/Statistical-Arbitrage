from copy import deepcopy
import csv
from datetime import datetime
import io
import json
import sqlite3
from zoneinfo import ZoneInfo
import pytest
from broker import Journal
from performance import report,export_csv,rule_id,DailyBackup

TZ=ZoneInfo('Europe/Istanbul')
NOW=int(datetime(2026,11,7,12,tzinfo=TZ).timestamp()*1000)


def trade(ident='one',gross=10.,fees=2.,funding=1.,reason='Fark kapandı',closed=NOW-1000,filled=True,version='v1'):
    return dict(id=ident,pair='ARBUSDT-OPUSDT',opened_ms=closed-60000,closed_ms=closed,
                had_fill=filled,entry_complete=True,entry_z=2.5,exit_z=.4,exit_reason=reason,
                gross_usd=gross,fees_usd=fees,funding_usd=funding,net_usd=gross-fees+funding,
                funding_pending=False,orders=[],rule_version=version)


def test_net_costs_are_not_deducted_twice():
    s=report([trade()],{},now=NOW)['stats']
    assert s['net_usd']==9 and s['fees_usd']==2 and s['funding_usd']==1
    assert s['wins']==1 and s['target_closes']==1 and s['closed_with_fills']==1


def test_target_exit_can_be_a_losing_trade():
    s=report([trade(gross=1,fees=2,funding=0)],{},now=NOW)['stats']
    assert s['target_closes']==1 and s['target_losses']==1
    assert s['losses']==1 and s['stop_closes']==0 and s['net_usd']==-1


def test_pnl_split_and_reason_counters_include_partial_costs():
    a=trade('a',gross=12,fees=2,funding=0)
    b=trade('b',gross=-3,fees=1,funding=0,reason='Z-score stop')
    c=trade('c',gross=-1,fees=1,funding=0,reason='Tek bacak/kısmi hedge zaman aşımı');c['entry_complete']=False
    s=report([a,b,c],{},now=NOW)['stats']
    assert s['total_profit_usd']==10 and s['total_loss_usd']==6 and s['net_usd']==4
    assert s['wins']==1 and s['losses']==2 and s['profit_factor']==pytest.approx(10/6)
    assert s['stop_closes']==1 and s['partial_entries']==1 and s['closed_with_fills']==3


def test_unfilled_attempts_never_count_as_wins_targets_or_stops():
    a=trade('a',gross=0,fees=0,funding=0,filled=False,reason='Z-score stop')
    s=report([a],{},now=NOW)['stats']
    assert s['attempts']==1 and s['unfilled_attempts']==1
    assert s['wins']==s['losses']==s['stop_closes']==s['target_closes']==0
    assert s['win_rate_pct'] is None


def test_unknown_funding_blocks_complete_total_and_win_rate_denominator():
    a=trade('a');b=trade('b');b.update(funding_pending=True,net_usd=None)
    d=report([a,b],{},now=NOW)
    assert d['stats']['net_usd'] is None and d['stats']['known_net_usd']==9
    assert d['stats']['settled_count']==1 and d['stats']['pending_count']==1
    assert len(d['equity_curve'])==1 and d['stats']['closed_drawdown_usd'] is None


def test_accounting_mismatch_is_not_counted_as_profit():
    a=trade();a['net_usd']=1000
    s=report([a],{},now=NOW)['stats']
    assert s['accounting_errors']==1 and s['net_usd'] is None and s['wins']==0


def test_monthly_history_is_not_limited_to_last_100_ui_rows():
    trades=[trade(str(i),closed=NOW-i*60000-1) for i in range(251)]
    d=report(trades,{},now=NOW,offset=200,limit=50)
    assert d['total_rows']==251 and d['stats']['closed_with_fills']==251 and len(d['rows'])==50
    rows=list(csv.DictReader(io.StringIO(export_csv(trades,{},now=NOW).decode('utf-8-sig'))))
    assert len(rows)==251


def test_custom_date_uses_turkey_midnight_and_inclusive_end_date():
    day_start=int(datetime(2026,11,6,tzinfo=TZ).timestamp()*1000)
    trades=[trade('before',closed=day_start-1),trade('start',closed=day_start),
            trade('last',closed=day_start+86400000-1),trade('next',closed=day_start+86400000)]
    d=report(trades,{},period='custom',from_date='2026-11-06',to_date='2026-11-06',now=NOW)
    assert {r['id'] for r in d['rows']}=={'start','last'}


def test_pair_version_filters_and_day_groups():
    a=trade('a');b=trade('b',version='v2');b['pair']='ETHUSDT-SOLUSDT'
    d=report([a,b],{},now=NOW)
    assert d['mixed_versions'] and len(d['by_pair'])==2 and len(d['by_version'])==2
    assert d['by_day'][0]['day']=='2026-11-07'
    one=report([a,b],{},pair=a['pair'],version='v1',now=NOW)
    assert one['total_rows']==1 and one['stats']['net_usd']==9


def test_duplicate_group_is_one_trade_and_latest_reconciliation_wins():
    old=trade();old.update(funding_pending=True,net_usd=None)
    new=trade()
    d=report([old,new],{},now=NOW)
    assert d['duplicates_collapsed']==1 and d['stats']['closed_with_fills']==1 and d['stats']['net_usd']==9


def test_closed_curve_drawdown_is_usd_and_starts_at_zero():
    a=trade('a',gross=-2,fees=0,funding=0,closed=NOW-3000)
    b=trade('b',gross=5,fees=0,funding=0,closed=NOW-2000)
    c=trade('c',gross=-4,fees=0,funding=0,closed=NOW-1000)
    d=report([a,b,c],{},now=NOW)
    assert [r['net_usd'] for r in d['equity_curve']]==[-2,3,-1]
    assert d['stats']['closed_drawdown_usd']==4


def test_legacy_entry_completion_comes_from_both_original_orders():
    a=trade();a.pop('entry_complete');a.pop('rule_version');a['orders']=['x','y']
    orders={'x':dict(qty=2,filled=2),'y':dict(qty=3,filled=2)}
    d=report([a],orders,now=NOW)
    assert d['rows'][0]['entry_complete'] is False and d['rows'][0]['rule_version']=='legacy'


def test_rule_version_is_stable_across_key_order():
    assert rule_id({'a':1,'b':2})==rule_id({'b':2,'a':1})
    assert rule_id({'a':1,'b':2})!=rule_id({'a':1,'b':3})


def test_daily_backup_is_readable_and_does_not_duplicate_same_day(tmp_path):
    j=Journal(tmp_path/'source.sqlite');j.event('example',{'value':1})
    backup=DailyBackup(j,tmp_path/'backups');backup.ensure();backup.ensure()
    files=list((tmp_path/'backups').glob('*.sqlite'))
    assert len(files)==1 and backup.status()['error'] is None
    with sqlite3.connect(files[0]) as c:
        assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert c.execute('SELECT COUNT(*) FROM events').fetchone()[0]==1


def test_report_api_and_csv_require_local_session():
    from fastapi.testclient import TestClient
    import app as module
    client=TestClient(module.app,base_url='http://127.0.0.1:8766')
    assert client.get('/api/performance').status_code==401
    assert client.get('/performance').status_code==200
    r=client.get('/api/performance?period=all')
    assert r.status_code==200 and r.json()['timezone']=='Europe/Istanbul'
    assert client.get('/api/performance/export.csv').status_code==200
    assert client.get('/api/performance?period=custom&from_date=invalid&to_date=invalid').status_code==400
