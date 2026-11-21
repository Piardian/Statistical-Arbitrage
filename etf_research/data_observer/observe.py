"""Bounded public data observation. No credentials, account calls, orders or PnL."""
import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
import math
from pathlib import Path
import shutil
import time
from urllib.parse import urlparse

import requests

ROOT=Path(__file__).resolve().parent


def utcnow():
    return datetime.now(timezone.utc)


def write_json(path,value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")


def stamp(value):
    if value is None:
        return None
    return datetime.fromtimestamp(float(value),timezone.utc).isoformat()


def parse_time(value):
    if not isinstance(value,str):
        raise ValueError("Explicit timestamp string required")
    t=datetime.fromisoformat(value.replace("Z","+00:00"))
    if t.tzinfo is None:
        raise ValueError("Timezone required")
    return t.astimezone(timezone.utc)


def qualify(records,policy,now):
    """A typed future feed must pass identity, timing, price and coverage checks."""
    reasons=[]
    quote_times=[]
    value_times=[]
    for symbol in policy["symbols"]:
        for kind in ("quote","iiv"):
            candidates=[r for r in records if r.get("symbol")==symbol and r.get("kind")==kind]
            if len(candidates)!=1:
                reasons.append(f"{symbol}:{kind}:MISSING_OR_AMBIGUOUS_RECORD")
                continue
            r=candidates[0]
            for flag in ("identity_verified","time_semantics_verified","real_time_verified"):
                if r.get(flag) is not True:
                    reasons.append(f"{symbol}:{kind}:{flag.upper()}_REQUIRED")
            try:
                event=parse_time(r["event_time_utc"])
                received=parse_time(r["received_at_utc"])
                max_age=policy["quote_max_age_seconds"] if kind=="quote" else policy["iiv_max_age_seconds"]
                if (now-event).total_seconds()>max_age or (received-event).total_seconds()>max_age:
                    reasons.append(f"{symbol}:{kind}:STALE")
                if (event-now).total_seconds()>policy["max_future_clock_seconds"] or (event-received).total_seconds()>policy["max_future_clock_seconds"] or (received-now).total_seconds()>policy["max_future_clock_seconds"]:
                    reasons.append(f"{symbol}:{kind}:FUTURE_CLOCK")
                (quote_times if kind=="quote" else value_times).append(event)
            except (KeyError,TypeError,ValueError):
                reasons.append(f"{symbol}:{kind}:EVENT_TIME_UNVERIFIED")
            if kind=="quote":
                try:
                    bid,ask,bs,asz=map(float,(r["bid"],r["ask"],r["bid_size"],r["ask_size"]))
                    if not all(math.isfinite(v) for v in (bid,ask,bs,asz)) or not (0<bid<=ask and bs>0 and asz>0):
                        raise ValueError("bad quote")
                except (KeyError,TypeError,ValueError):
                    reasons.append(f"{symbol}:quote:INVALID_BID_ASK_OR_SIZE")
                if r.get("size_units_verified") is not True:
                    reasons.append(f"{symbol}:quote:SIZE_UNITS_UNVERIFIED")
                if r.get("coverage")!="NBBO" and not (r.get("coverage")=="venue" and r.get("routing_to_that_venue_verified") is True):
                    reasons.append(f"{symbol}:quote:COVERAGE_OR_ROUTING_UNVERIFIED")
            else:
                try:
                    if not 0<float(r["value"])<float("inf"):
                        raise ValueError("bad value")
                except (KeyError,TypeError,ValueError):
                    reasons.append(f"{symbol}:iiv:INVALID_VALUE")
                if r.get("value_basis")!="intraday_indicative_value":
                    reasons.append(f"{symbol}:iiv:WRONG_VALUE_BASIS")
    if len(quote_times)==len(policy["symbols"]) and (max(quote_times)-min(quote_times)).total_seconds()>policy["quote_pair_max_skew_seconds"]:
        reasons.append("PAIR:QUOTE_TIME_SKEW")
    if len(value_times)==len(policy["symbols"]) and (max(value_times)-min(value_times)).total_seconds()>policy["iiv_pair_max_skew_seconds"]:
        reasons.append("PAIR:IIV_TIME_SKEW")
    return dict(data_gate_pass=not reasons,blocking_reasons=sorted(set(reasons)),actionable=False,executed=False,realized_pnl=None,orders_enabled=False)


def normalize(payload,source,received):
    """Never turn a chart last trade into an executable quote or an identified IIV."""
    if source["kind"] not in ("chart","iiv_candidate"):
        return []
    try:
        r=payload["chart"]["result"][0]
        m=r["meta"]
    except (KeyError,TypeError,IndexError):
        return []
    is_chart=source["kind"]=="chart"
    record=dict(source_id=source["id"],symbol=source["symbol"],provider_symbol=m.get("symbol"),provider_name=m.get("longName") or m.get("shortName"),instrument_type=m.get("instrumentType"),received_at_utc=received,kind="last_trade" if is_chart else "iiv",identity_verified=False,time_semantics_verified=False,real_time_verified=False,event_time_utc=None,reported_market_time_utc=stamp(m.get("regularMarketTime")),reported_market_value=m.get("regularMarketPrice"),raw_bid=m.get("bid"),raw_ask=m.get("ask"))
    if is_chart:
        record["identity_verified"]=m.get("symbol")==source["symbol"] and m.get("instrumentType")=="ETF"
        record["exclusion_reason"]="LAST_TRADE_IS_NOT_TIMESTAMPED_BID_ASK"
    else:
        # Matching a ticker string or approximate price alone is insufficient identity proof.
        record["value"]=m.get("regularMarketPrice")
        record["value_basis"]="unverified_iiv_candidate"
        record["exclusion_reason"]="PROVIDER_TO_ISSUER_IIV_MAPPING_UNVERIFIED"
        if source["symbol"]=="SPY" and "NORTHERN TRUST" in str(record["provider_name"]).upper():
            record["identity_issue"]="PROVIDER_NAME_REFERS_TO_ANOTHER_FUND"
    return [record]


def collect(run_dir,policy):
    records=[]
    observations=[]
    for source in policy["sources"]:
        url=source["url"]
        if urlparse(url).scheme!="https" or urlparse(url).hostname!="query1.finance.yahoo.com":
            raise ValueError("Only predefined public data host is supported")
        started=utcnow()
        observation=dict(source_id=source["id"],url=url,request_started_utc=started.isoformat())
        try:
            response=requests.get(url,headers={"User-Agent":"Mozilla/5.0"},timeout=15)
            received=utcnow().isoformat()
            path=run_dir/"raw"/(source["id"]+".json")
            path.write_bytes(response.content)
            observation.update(received_at_utc=received,http_status=response.status_code,raw_file=str(path.relative_to(run_dir)),sha256=hashlib.sha256(response.content).hexdigest(),provider_http_date=response.headers.get("Date"),provider_cache_age=response.headers.get("Age"))
            if response.status_code==200:
                records.extend(normalize(response.json(),source,received))
            else:
                observation["status"]="ACCESS_DENIED_NO_RETRY" if response.status_code in (401,403) else "HTTP_ERROR_NO_RETRY"
        except (requests.RequestException,ValueError) as exc:
            observation.update(status="FETCH_OR_PARSE_ERROR",error_type=type(exc).__name__)
        observations.append(observation)
        write_json(run_dir/"observations.json",observations)
    return records,observations


def observe():
    policy=json.loads((ROOT/"policy.json").read_text(encoding="utf-8"))
    if policy["orders_enabled"] is not False or policy["profit_calculation_enabled"] is not False:
        raise ValueError("Observation-only guard")
    run_dir=ROOT/"runs"/utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    (run_dir/"raw").mkdir(parents=True)
    for name in ("policy.json","observe.py"):
        shutil.copyfile(ROOT/name,run_dir/name)
    write_json(run_dir/"frozen_hashes.json",{n:hashlib.sha256((run_dir/n).read_bytes()).hexdigest() for n in ("policy.json","observe.py")})
    records,observations=collect(run_dir,policy)
    now=utcnow()
    result=qualify(records,policy,now)
    result.update(status="DATA_QUALIFIED_FOR_READONLY_ANALYSIS" if result["data_gate_pass"] else "DATA_NOT_QUALIFIED_NO_SIGNALS",observed_at_utc=now.isoformat(),records=len(records),http_responses=len([o for o in observations if "http_status" in o]),calendar_status="WEEKEND" if now.weekday()>=5 else "EXCHANGE_SESSION_NOT_VERIFIED",observation_mode="one_shot_not_background_service",free_account_option=dict(provider="Alpaca Basic",scope="IEX only, not full US NBBO",configured=False,requirements="User-owned API data credentials and separately validated IIV source; no account created by this module"))
    write_json(run_dir/"normalized.json",records)
    write_json(run_dir/"summary.json",result)
    render(run_dir,result,records,observations)
    write_json(ROOT/"latest.json",dict(run=str(run_dir),status=result["status"]))
    with (ROOT/"observation_log.jsonl").open("a",encoding="utf-8") as f:
        f.write(json.dumps(dict(run=str(run_dir),**result),ensure_ascii=False,allow_nan=False)+"\n")
    print(json.dumps(dict(run=str(run_dir),**result),ensure_ascii=False,indent=2))


def render(run_dir,result,records,observations):
    rows="".join(f'<tr><td>{html.escape(o["source_id"])}</td><td>{o.get("http_status","bağlantı hatası")}</td><td>{html.escape(o.get("status","Yanıt alındı; veri uygunluğu ayrıca kontrol edildi"))}</td></tr>' for o in observations)
    reasons="".join(f'<li>{html.escape(r)}</li>' for r in result["blocking_reasons"])
    body=f'''<!doctype html><html lang="tr"><meta charset="utf-8"><title>Ücretsiz veri gözlemi</title><style>body{{font:17px system-ui;background:#101a28;color:#e9f0f8;max-width:1050px;margin:35px auto;padding:20px;line-height:1.6}}h1,a{{color:#74dcc3}}table{{border-collapse:collapse;width:100%}}td,th{{padding:12px;text-align:left;border-bottom:1px solid #405169}}code{{font-size:13px}}.note{{background:#27394e;padding:18px;border-radius:10px}}</style><h1>Ücretsiz ETF verisi: erişim ve saat kontrolü</h1><p class="note">Durum: {html.escape(result["status"])}. İşlem veya kâr hesabı yok. Bu tek seferlik gözlemdir; arka planda sürekli çalışan servis değildir.</p><p>UTC kayıt zamanı: {html.escape(result["observed_at_utc"])}. Takvim durumu: {result["calendar_status"]}. Hafta sonundaki eski piyasa zamanı tek başına hafta içi akışın başarısızlığını kanıtlamaz; kimlik ve kotasyon alanı eksikleri ayrıca geçerlidir.</p><table><tr><th>Kaynak</th><th>HTTP</th><th>Erişim</th></tr>{rows}</table><h2>Verinin kabul edilmesini engelleyenler</h2><ul>{reasons}</ul><p>Grafikteki son işlem fiyatı alınabilir/satılabilir kotasyon değildir. Kayıt zamanı, kaynağın fiyat zamanı veya NAV'nin yayın zamanı değildir. Bir gösterge sembolünün doğru ürüne ait olduğu yalnız fiyat benzerliğinden kabul edilmez.</p><p><a href="summary.json">Sonuç</a> · <a href="normalized.json">Normalize gözlemler</a> · <a href="observations.json">Kaynak zamanları ve hash</a> · <a href="policy.json">Kabul şartları</a></p></html>'''
    (run_dir/"RAPOR.html").write_text(body,encoding="utf-8")
    base=html.escape(run_dir.relative_to(ROOT).as_posix()+"/",quote=True)
    (ROOT/"RAPOR.html").write_text(body.replace('<meta charset="utf-8">',f'<meta charset="utf-8"><base href="{base}">'),encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count",type=int,default=1,help="Bounded number of observations, 1..20")
    parser.add_argument("--interval-seconds",type=int,default=60,help="Minimum 30 seconds; no scheduler installed")
    args=parser.parse_args()
    if not 1<=args.count<=20 or args.interval_seconds<30:
        parser.error("count must be 1..20; interval at least 30 seconds")
    for index in range(args.count):
        observe()
        if index<args.count-1:
            time.sleep(args.interval_seconds)
