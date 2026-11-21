"""Local IEX data setup and bounded recording; no broker/account/order endpoints."""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import secrets
import threading
import time

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.concurrency import run_in_threadpool
import keyring
import requests
from shadow import Shadow,session

ROOT=Path(__file__).resolve().parent
PORT=8767
SERVICE="Codex.StatArb.AlpacaPaperData"
USERNAME="paper_market_data"
DATA_URL="https://data.alpaca.markets/v2/stocks/quotes/latest"
PAIR_UNIVERSE=(("SPY","IVV"),("SPY","VOO"),("IVV","VOO"),("QQQ","QQQM"))
SYMBOLS=tuple(dict.fromkeys(symbol for pair in PAIR_UNIVERSE for symbol in pair))
SIZE_CHANGE=datetime(2025,11,3,tzinfo=timezone.utc)
SIZE_DOCUMENTATION="https://docs.alpaca.markets/us/v1.1/changelog/marketdata-bid-and-ask-size-display-change"


def size_fields(event,bs,asz):
    shares=event.astimezone(timezone.utc)>=SIZE_CHANGE
    return dict(bid_size_raw=bs,ask_size_raw=asz,
                size_units="shares" if shares else "legacy_round_lots_not_converted",
                bid_size_shares=bs if shares else None,ask_size_shares=asz if shares else None,
                size_units_verified=shares,size_documentation=SIZE_DOCUMENTATION)


def now():
    return datetime.now(timezone.utc)


class WindowsVault:
    def backend(self):
        backend=keyring.get_keyring()
        if type(backend).__module__!="keyring.backends.Windows" or type(backend).__name__!="WinVaultKeyring":
            raise RuntimeError("WINDOWS_CREDENTIAL_MANAGER_REQUIRED")
        return backend

    def save(self,key,secret):
        if not all(isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_-]{16,256}",v) for v in (key,secret)):
            raise ValueError("INVALID_CREDENTIAL_FORMAT")
        self.backend().set_password(SERVICE,USERNAME,json.dumps(dict(key=key,secret=secret)))

    def load(self):
        value=self.backend().get_password(SERVICE,USERNAME)
        if not value:
            return None
        parsed=json.loads(value)
        if not all(isinstance(parsed.get(k),str) and parsed[k] for k in ("key","secret")):
            raise ValueError("INVALID_SAVED_CREDENTIALS")
        return parsed


def quote_view(symbol,quote,received):
    if not isinstance(quote,dict):
        return dict(symbol=symbol,valid_quote=False,reasons=["MISSING_QUOTE"])
    try:
        bid,ask,bs,asz=map(float,(quote["bp"],quote["ap"],quote["bs"],quote["as"]))
        if not all(math.isfinite(v) for v in (bid,ask,bs,asz)) or not (0<bid<=ask and bs>0 and asz>0 and bs.is_integer() and asz.is_integer()):
            raise ValueError("invalid price/size")
        ts=quote["t"]
        if not isinstance(ts,str):
            raise ValueError("invalid timestamp")
        event=datetime.fromisoformat(ts.replace("Z","+00:00"))
        if event.tzinfo is None:
            raise ValueError("timezone missing")
        age=(received-event).total_seconds()
        reasons=[]
        if age>2:
            reasons.append("QUOTE_OLDER_THAN_2_SECONDS")
        if age<-.5:
            reasons.append("FUTURE_CLOCK")
        return dict(symbol=symbol,valid_quote=True,bid=bid,ask=ask,**size_fields(event,bs,asz),provider_time_utc=ts,received_at_utc=received.isoformat(),age_seconds=age,bid_exchange=quote.get("bx"),ask_exchange=quote.get("ax"),fresh=not reasons,reasons=reasons,coverage="IEX_only_not_NBBO",routing_verified=False,actionable=False)
    except (KeyError,TypeError,ValueError,OverflowError):
        return dict(symbol=symbol,valid_quote=False,reasons=["MALFORMED_QUOTE"])


class Recorder:
    def __init__(self,vault=None,http=None,root=None):
        self.vault=vault or WindowsVault()
        self.http=http or requests
        self.root=root or ROOT
        self.lock=threading.Lock()
        self.sample_lock=threading.Lock()
        self.stop_event=threading.Event()
        self.thread=None
        base_rules=json.loads((ROOT/"shadow_rules.json").read_text(encoding="utf-8"))
        self.shadows={}
        for y,x in PAIR_UNIVERSE:
            rules=dict(base_rules,symbols=[y,x],pair=f"{y}-{x}")
            db_name="shadow.sqlite" if (y,x)==("SPY","IVV") else f"shadow_{y}_{x}.sqlite"
            self.shadows[f"{y}-{x}"]=Shadow(self.root/db_name,rules=rules)
        self.shadow=self.shadows["SPY-IVV"]
        self.shadow_thread=None
        self.shadow_stop_event=threading.Event()
        self.shadow_error=None
        self.state=dict(connection="NEEDS_KEYS",last_sample_utc=None,quotes=[],recorded_samples=0,recording=False,orders_enabled=False,executed=False,realized_pnl=None,iiv_verified=False,coverage="IEX_only",strategy_status="BLOCKED_IIV_AND_EXECUTION_UNVERIFIED")

    def status(self):
        with self.lock:
            out=json.loads(json.dumps(self.state,allow_nan=False))
        current=now()
        times=[]
        for quote in out["quotes"]:
            if quote.get("valid_quote"):
                event=datetime.fromisoformat(quote["provider_time_utc"].replace("Z","+00:00"))
                quote.update(size_fields(event,quote['bid_size_raw'],quote['ask_size_raw']))
                age=(current-event).total_seconds()
                quote["age_seconds"]=age
                quote["fresh"]=-.5<=age<=2
                quote["reasons"]=[] if quote["fresh"] else ["QUOTE_OLDER_THAN_2_SECONDS" if age>2 else "FUTURE_CLOCK"]
                times.append(event)
        out["quote_pair_skew_seconds"]=(max(times)-min(times)).total_seconds() if len(times)==len(SYMBOLS) else None
        out["quote_pair_synchronized"]=bool(len(times)==len(SYMBOLS) and out["quote_pair_skew_seconds"]<=1 and all(q.get("fresh") for q in out["quotes"]))
        try:
            out["credentials_saved"]=self.vault.load() is not None
            out["credential_backend"]="Windows Credential Manager"
        except Exception:
            out["credentials_saved"]=False
            out["credential_backend"]="UNAVAILABLE"
        out["recording"]=bool(self.thread and self.thread.is_alive() and not self.stop_event.is_set())
        out["shadow"]=self.shadow_snapshot()
        out["shadow_worker_running"]=bool(self.shadow_thread and self.shadow_thread.is_alive())
        out["shadow_error"]=self.shadow_error
        return out

    def set_connection(self,value):
        with self.lock:
            self.state["connection"]=value

    def sample(self):
        if not self.sample_lock.acquire(blocking=False):
            return dict(ok=False,error="SAMPLE_ALREADY_RUNNING")
        try:
            try:
                credentials=self.vault.load()
            except Exception:
                self.set_connection("CREDENTIAL_STORE_UNAVAILABLE")
                return dict(ok=False,error="CREDENTIAL_STORE_UNAVAILABLE")
            if not credentials:
                self.set_connection("NEEDS_KEYS")
                return dict(ok=False,error="NEEDS_KEYS")
            began=now()
            try:
                response=self.http.get(DATA_URL,params={"symbols":",".join(SYMBOLS),"feed":"iex"},headers={"APCA-API-KEY-ID":credentials["key"],"APCA-API-SECRET-KEY":credentials["secret"]},timeout=15,allow_redirects=False)
            except requests.RequestException:
                self.set_connection("NETWORK_ERROR")
                return dict(ok=False,error="NETWORK_ERROR")
            received=now()
            code=response.status_code
            if code!=200:
                label={401:"AUTH_FAILED",403:"IEX_ACCESS_DENIED",429:"RATE_LIMIT_STOPPED"}.get(code,"DATA_HTTP_ERROR")
                self.set_connection(label)
                self.stop_event.set()
                self.save_public_record(dict(request_started_utc=began.isoformat(),received_at_utc=received.isoformat(),endpoint=DATA_URL,feed="iex",http_status=code,error=label))
                return dict(ok=False,error=label,http_status=code)
            try:
                payload=response.json()
                raw_quotes=payload["quotes"]
                if not isinstance(raw_quotes,dict):
                    raise ValueError("bad schema")
                # Whitelist public quote fields. Never write request headers or credential objects.
                allowed={"bp","ap","bs","as","bx","ax","t","c","z"}
                public={symbol:{k:v for k,v in raw_quotes[symbol].items() if k in allowed} for symbol in SYMBOLS if isinstance(raw_quotes.get(symbol),dict)}
                def redact(value):
                    if isinstance(value,str):
                        return value.replace(credentials["key"],"[REDACTED]").replace(credentials["secret"],"[REDACTED]")
                    if isinstance(value,list):
                        return [redact(v) for v in value]
                    if isinstance(value,dict):
                        return {k:redact(v) for k,v in value.items()}
                    return value
                public=redact(public)
                # Validate public payload serialization before recording it.
                json.dumps(public,allow_nan=False)
                quotes=[quote_view(symbol,public.get(symbol),received) for symbol in SYMBOLS]
            except (KeyError,ValueError,TypeError):
                self.set_connection("UNEXPECTED_DATA_SCHEMA")
                return dict(ok=False,error="UNEXPECTED_DATA_SCHEMA")
            valid=all(q["valid_quote"] for q in quotes)
            connection="CONNECTED_IEX" if valid else "CONNECTED_QUOTE_DATA_INCOMPLETE"
            self.save_public_record(dict(request_started_utc=began.isoformat(),received_at_utc=received.isoformat(),endpoint=DATA_URL,feed="iex",http_status=200,public_quotes=public))
            with self.lock:
                self.state.update(connection=connection,last_sample_utc=received.isoformat(),quotes=quotes,recorded_samples=self.state["recorded_samples"]+1)
            for shadow in self.shadows.values():
                try:
                    pair_quotes=[q for q in quotes if q.get("symbol") in shadow.rules["symbols"]]
                    shadow.on_quotes(pair_quotes,received.timestamp())
                except Exception as exc:
                    self.shadow_error="SHADOW_ENGINE_ERROR:"+type(exc).__name__
                    self.shadow_stop_event.set()
            return dict(ok=True,connection=connection,quotes=quotes,actionable=False)
        finally:
            self.sample_lock.release()

    def save_public_record(self,record):
        directory=self.root/"records"
        directory.mkdir(parents=True,exist_ok=True)
        with (directory/(now().strftime("%Y-%m-%d")+".jsonl")).open("a",encoding="utf-8") as f:
            f.write(json.dumps(record,ensure_ascii=False,allow_nan=False)+"\n")

    def start(self):
        if self.thread and self.thread.is_alive():
            return dict(ok=False,error="ALREADY_RECORDING")
        try:
            if not self.vault.load():
                return dict(ok=False,error="NEEDS_KEYS")
        except Exception:
            return dict(ok=False,error="CREDENTIAL_STORE_UNAVAILABLE")
        self.stop_event.clear()
        def worker():
            try:
                # Wall-clock deadline as well as count limit. Leave one request timeout
                # before the deadline instead of adding network time to 30 minutes.
                deadline=time.monotonic()+30*60
                for _ in range(360):
                    if self.stop_event.is_set() or time.monotonic()+15>deadline:
                        break
                    result=self.sample()
                    if not result.get("ok") and result.get("error")!="SAMPLE_ALREADY_RUNNING":
                        break
                    if self.stop_event.wait(min(5,max(0,deadline-time.monotonic()))):
                        break
            finally:
                self.stop_event.set()
        self.thread=threading.Thread(target=worker,name="IEX-readonly-data",daemon=True)
        self.thread.start()
        return dict(ok=True,max_minutes=30,interval_seconds=5)

    def stop(self):
        self.stop_event.set()
        return dict(ok=True)

    def ensure_shadow_worker(self):
        if self.shadow_thread and self.shadow_thread.is_alive():
            return
        self.shadow_stop_event.clear()
        self.shadow_error=None
        def worker():
            while not self.shadow_stop_event.is_set():
                states=[shadow.snapshot() for shadow in self.shadows.values()]
                if not any(state["enabled"] or state["active"] for state in states):
                    break
                in_session,_,_=session(now().timestamp())
                if not in_session and not any(state["active"] for state in states):
                    self.shadow_stop_event.wait(30)
                    continue
                # Reuse the existing data recorder if it is already polling.
                if not (self.thread and self.thread.is_alive() and not self.stop_event.is_set()):
                    result=self.sample()
                    error=result.get("error")
                    if error in ("AUTH_FAILED","IEX_ACCESS_DENIED","RATE_LIMIT_STOPPED","NEEDS_KEYS","CREDENTIAL_STORE_UNAVAILABLE"):
                        self.shadow_error=error
                        break
                    if error=="NETWORK_ERROR":
                        self.shadow_stop_event.wait(30)
                        continue
                self.shadow_stop_event.wait(5)
        self.shadow_thread=threading.Thread(target=worker,name="ETF-local-shadow",daemon=True)
        self.shadow_thread.start()

    def start_shadow(self):
        try:
            if not self.vault.load():
                return dict(ok=False,error="NEEDS_KEYS")
        except Exception:
            return dict(ok=False,error="CREDENTIAL_STORE_UNAVAILABLE")
        for shadow in self.shadows.values():
            shadow.start(now().timestamp())
        self.ensure_shadow_worker()
        return dict(ok=True,mode="EXPERIMENTAL_LOCAL_SHADOW_NOT_NAV",real_orders=False)

    def stop_shadow(self):
        for shadow in self.shadows.values():
            shadow.stop(now().timestamp())
        if any(shadow.state["active"] for shadow in self.shadows.values()):
            self.ensure_shadow_worker()
        return dict(ok=True,exit_may_wait_for_fresh_quotes=True)

    def shadow_snapshot(self):
        snapshots={name:shadow.snapshot() for name,shadow in self.shadows.items()}
        primary=dict(snapshots["SPY-IVV"])
        numeric=("signals","no_fill_attempts","closed","full_pairs","pending_accounting","wins","losses","net_usd")
        for key in numeric:
            primary[key]=sum(float(s.get(key,0) or 0) for s in snapshots.values())
            if key not in ("net_usd",):
                primary[key]=int(primary[key])
        primary["pairs"]=snapshots
        primary["pair_universe"]=[list(pair) for pair in PAIR_UNIVERSE]
        primary["reason"]="OUTSIDE_ENTRY_SESSION" if all(s.get("reason")=="OUTSIDE_ENTRY_SESSION" for s in snapshots.values()) else primary.get("reason")
        primary["active"]=next((s["active"] for s in snapshots.values() if s.get("active")),None)
        primary["real_broker_orders_enabled"]=False
        primary["edge_proven"]=False
        return primary


def create_app(recorder=None,token=None):
    recorder=recorder or Recorder()
    token=token or secrets.token_urlsafe(32)
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost"])
    app.state.recorder=recorder
    app.state.token=token

    @app.on_event("startup")
    def resume_shadow():
        if any(shadow.state["enabled"] or shadow.state["active"] for shadow in recorder.shadows.values()):
            recorder.ensure_shadow_worker()

    @app.on_event("shutdown")
    def stop_workers():
        recorder.stop_event.set()
        recorder.shadow_stop_event.set()

    @app.middleware("http")
    async def local_controls(request,call_next):
        if request.method not in ("GET","HEAD"):
            origin=request.headers.get("origin")
            valid_origin=origin in (f"http://127.0.0.1:{PORT}",f"http://localhost:{PORT}")
            if not valid_origin or not secrets.compare_digest(request.headers.get("x-local-token",""),token):
                return JSONResponse(dict(ok=False,error="LOCAL_REQUEST_REQUIRED"),status_code=403)
            if request.headers.get("content-type","").split(";")[0]!="application/json":
                return JSONResponse(dict(ok=False,error="JSON_REQUIRED"),status_code=415)
        response=await call_next(request)
        response.headers["Cache-Control"]="no-store"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        return response

    @app.get("/health")
    def health():
        return dict(app="alpaca-paper-data-bridge",version=1,orders_enabled=False)

    @app.get("/api/status")
    def status():
        return recorder.status()

    @app.post("/api/configure")
    async def configure(request:Request):
        body=await request.body()
        if len(body)>2048:
            return JSONResponse(dict(ok=False,error="INVALID_INPUT"),status_code=400)
        try:
            value=json.loads(body)
            if not isinstance(value,dict):
                raise ValueError("bad input")
            recorder.vault.save(value.get("key"),value.get("secret"))
        except Exception:
            return JSONResponse(dict(ok=False,error="CREDENTIAL_SAVE_FAILED_CHECK_INPUT_AND_WINDOWS_VAULT"),status_code=400)
        recorder.set_connection("KEYS_SAVED_NOT_TESTED")
        return dict(ok=True,credentials_saved=True)

    @app.post("/api/sample")
    def sample():
        return recorder.sample()

    @app.post("/api/start")
    def start():
        return recorder.start()

    @app.post("/api/stop")
    def stop():
        return recorder.stop()

    @app.get("/api/shadow")
    def shadow_status():
        return dict(**recorder.shadow_snapshot(),worker_running=bool(recorder.shadow_thread and recorder.shadow_thread.is_alive()),worker_error=recorder.shadow_error)

    @app.post("/api/shadow/start")
    def shadow_start():
        return recorder.start_shadow()

    @app.post("/api/shadow/stop")
    def shadow_stop():
        return recorder.stop_shadow()

    @app.get("/api/shadow/export.csv")
    def shadow_export():
        import csv,io
        from fastapi.responses import Response
        out=io.StringIO()
        writer=csv.writer(out)
        writer.writerow(["pair","id","signal_at","first_fill","closed_at","entry_complete","exit_reason","net_usd","fees","borrow","accounting_complete","rule_version"])
        for pair,shadow in recorder.shadows.items():
            with shadow.lock:
                for trade in shadow.closed():
                    writer.writerow([pair]+[trade.get(k) for k in ("id","signal_at","first_fill","closed_at","entry_complete","exit_reason","net_usd","fees","borrow","accounting_complete","rule_version")])
        return Response(out.getvalue(),media_type="text/csv; charset=utf-8",headers={"Content-Disposition":"attachment; filename=etf-shadow-trades.csv"})

    @app.get("/",response_class=HTMLResponse)
    def page():
        return (ROOT/"page.html").read_text(encoding="utf-8").replace("__LOCAL_TOKEN__",token)

    return app


app=create_app()

if __name__=="__main__":
    import uvicorn
    uvicorn.run(app,host="127.0.0.1",port=PORT,access_log=False,log_level="warning")
