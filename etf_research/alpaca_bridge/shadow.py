"""Local forward-only simulated fills. Never calls an exchange or broker API."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import statistics
import threading
import uuid
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parent
NY=ZoneInfo("America/New_York")
IST=ZoneInfo("Europe/Istanbul")


def timestamp(value):
    d=datetime.fromisoformat(value.replace("Z","+00:00"))
    if d.tzinfo is None:
        raise ValueError("timezone required")
    return d.timestamp()


def session(t):
    d=datetime.fromtimestamp(t,NY)
    clock=d.strftime("%H:%M")
    return d.weekday()<5 and "09:30"<=clock<"16:00",clock,d.date().isoformat()


class Shadow:
    def __init__(self,path,rules=None):
        self.rules=rules or json.loads((ROOT/"shadow_rules.json").read_text(encoding="utf-8"))
        if not self.rules["research_only"] or self.rules["remote_orders_enabled"]:
            raise ValueError("Only local research is permitted")
        self.rule_hash=hashlib.sha256(json.dumps(self.rules,sort_keys=True).encode()).hexdigest()[:12]
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(path,check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS trades (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, t REAL, kind TEXT, payload TEXT)")
        self.lock=threading.RLock()
        row=self.db.execute("SELECT payload FROM state WHERE id=1").fetchone()
        self.state=json.loads(row[0]) if row else dict(enabled=False,history=[],active=None,last_valid=None,last_key=None,last_day=None,cooldown_until=0,reason="NOT_STARTED",signals=0,no_fill_attempts=0,blocked={},last_signal=None)
        self.quotes={}
        self.recovery=bool(self.state["active"])
        if self.recovery:
            self.state["active"]["exit_reason"]="restart_recovery"
            self.state["active"]["exit_due"]=0
        # A stale calibration must not be carried through a process restart.
        self.state["history"]=[]
        self.state["last_key"]=None
        self.save()

    def save(self):
        self.db.execute("INSERT OR REPLACE INTO state VALUES(1,?)",(json.dumps(self.state,ensure_ascii=False,allow_nan=False),))
        self.db.commit()

    def event(self,t,kind,payload):
        self.db.execute("INSERT INTO events(t,kind,payload) VALUES(?,?,?)",(t,kind,json.dumps(payload,ensure_ascii=False,allow_nan=False)))

    def start(self,t):
        with self.lock:
            self.state["enabled"]=True
            self.state["reason"]="WARMING_UP"
            self.event(t,"start",dict(version=self.rule_hash))
            self.save()

    def stop(self,t):
        with self.lock:
            self.state["enabled"]=False
            if self.state["active"]:
                self.request_exit(t,"user_stop")
                self.state["reason"]="STOPPED_EXIT_PENDING_FRESH_QUOTES"
            else:
                self.state["reason"]="STOPPED"
            self.event(t,"stop",{})
            self.save()

    def validate(self,quotes,t):
        out={q.get("symbol"):q for q in quotes}
        symbols=tuple(self.rules["symbols"])
        if set(out)!=set(symbols) or len(quotes)!=len(symbols):
            return None,"MISSING_PAIR"
        times=[]
        for s in self.rules["symbols"]:
            q=out[s]
            try:
                qt=timestamp(q["provider_time_utc"])
                bid,ask,bs,asz=map(float,(q["bid"],q["ask"],q["bid_size_shares"],q["ask_size_shares"]))
                if not q.get("valid_quote") or not q.get("size_units_verified") or not all(math.isfinite(v) for v in (bid,ask,bs,asz)) or not 0<bid<=ask or min(bs,asz)<=0:
                    raise ValueError("invalid quotes")
                if not -.5<=t-qt<=self.rules["quote_max_age_seconds"]:
                    return None,"STALE_OR_FUTURE_QUOTE"
                times.append(qt)
            except (KeyError,ValueError,TypeError):
                return None,"INVALID_QUOTE_OR_SIZE_UNITS"
        if max(times)-min(times)>self.rules["quote_pair_max_skew_seconds"]:
            return None,"PAIR_TIME_SKEW"
        return out,None

    def request_exit(self,t,reason):
        a=self.state["active"]
        if a and not a.get("exit_reason"):
            a["exit_reason"]=reason
            a["exit_due"]=t+self.rules["latency_seconds"]

    def fill(self,a,s,quantity,quote,t,phase):
        if not quantity:
            return True
        required=a["entry_due"] if phase=="entry" else a["exit_due"]
        if timestamp(quote["provider_time_utc"])<required:
            return False
        available=quote["ask_size_shares"] if quantity>0 else quote["bid_size_shares"]
        if available<abs(quantity):
            return False
        raw=quote["ask"] if quantity>0 else quote["bid"]
        rules=a["rules_at_entry"]
        price=raw*(1+math.copysign(rules["adverse_slippage_bps"]/10000,quantity))
        fee=abs(quantity*price)*rules["commission_bps"]/10000
        a["cash"]-=quantity*price
        a["fees"]+=fee
        a["positions"][s]+=quantity
        a["fills"].append(dict(symbol=s,qty=quantity,price=price,quote_price=raw,fee=fee,t=t,provider_time_utc=quote["provider_time_utc"],phase=phase,assumption="conditional_top_of_book_no_real_venue_fill"))
        if phase=="entry":
            a["entry_filled"][s]=True
            if a["first_fill"] is None:
                a["first_fill"]=t
                a["opened_date_ny"]=session(t)[2]
        self.event(t,"simulated_fill",dict(id=a["id"],**a["fills"][-1]))
        return True

    def pnl(self,a):
        if not self.quotes:
            return None
        value=a["cash"]-a["fees"]-a["borrow"]
        for s,qty in a["positions"].items():
            if qty:
                value+=qty*(self.quotes[s]["bid"] if qty>0 else self.quotes[s]["ask"])
        return value

    def closed(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT payload FROM trades ORDER BY rowid")]

    def finish(self,t):
        a=self.state["active"]
        if a["fills"]:
            a.update(closed_at=t,net_usd=a["cash"]-a["fees"]-a["borrow"],accounting_complete=not a["overnight_unreconciled"],entry_complete=all(a["entry_filled"].values()))
            self.db.execute("INSERT INTO trades VALUES(?,?)",(a["id"],json.dumps(a,ensure_ascii=False,allow_nan=False)))
            self.event(t,"closed",dict(id=a["id"],reason=a["exit_reason"],net_usd=a["net_usd"]))
        else:
            self.state["no_fill_attempts"]+=1
            self.event(t,"unfilled_attempt",dict(id=a["id"],reason=a["exit_reason"]))
        self.state["active"]=None
        self.state["cooldown_until"]=t+self.rules["cooldown_seconds"]
        self.recovery=False

    def on_quotes(self,quotes,t):
        with self.lock:
            if not self.state["enabled"] and not self.state["active"]:
                return
            q,error=self.validate(quotes,t)
            if error:
                self.state["reason"]=error
                self.state["blocked"][error]=self.state["blocked"].get(error,0)+1
                if self.state["active"] and self.state["last_valid"] is not None and t-self.state["last_valid"]>self.rules["reset_history_after_gap_seconds"]:
                    self.request_exit(t,"data_gap")
                self.save()
                return
            self.quotes=q
            opened,clock,day=session(t)
            gap=self.state["last_valid"] is not None and t-self.state["last_valid"]>self.rules["reset_history_after_gap_seconds"]
            if gap or self.state["last_day"]!=day:
                self.state["history"]=[]
                if self.state["active"]:
                    self.request_exit(t,"data_gap" if gap else "session_change")
            self.state.update(last_valid=t,last_day=day)
            a=self.state["active"]
            y,x=self.rules["symbols"]
            mids={s:(q[s]["bid"]+q[s]["ask"])/2 for s in self.rules["symbols"]}
            ratio=math.log(mids[y]/mids[x])
            key="|".join(q[s]["provider_time_utc"] for s in self.rules["symbols"])
            new=key!=self.state["last_key"]
            self.state["last_key"]=key
            if a:
                elapsed=max(0,t-a["last_accrual"])
                a["borrow"]+=sum(abs(qty)*mids[s] for s,qty in a["positions"].items() if qty<0)*a["rules_at_entry"]["short_borrow_annual"]*elapsed/(365*86400)
                a["last_accrual"]=t
                if a["first_fill"] and a.get("opened_date_ny")!=day:
                    a["overnight_unreconciled"]=True
                if not opened or clock>=self.rules["flatten_new_york"]:
                    self.request_exit(t,"session_end")
                if a.get("exit_reason"):
                    if t>=a["exit_due"]:
                        for s,qty in list(a["positions"].items()):
                            self.fill(a,s,-qty,q[s],t,"exit")
                        if not any(a["positions"].values()):
                            self.finish(t)
                elif not all(a["entry_filled"].values()):
                    if a["first_fill"] and t-a["first_fill"]>=self.rules["unhedged_timeout_seconds"]:
                        self.request_exit(t,"hedge_timeout")
                    elif t>a["entry_deadline"]:
                        self.request_exit(t,"entry_timeout")
                    elif t>=a["entry_due"]:
                        for s in self.rules["symbols"]:
                            if not a["entry_filled"][s]:
                                self.fill(a,s,a["quantities"][s],q[s],t,"entry")
                else:
                    z=(ratio-a["mean"])/a["std"]
                    net=self.pnl(a)
                    reason="spread_stop" if abs(z)>=self.rules["stop_z"] else "spread_target" if abs(z)<=self.rules["exit_z"] or a["side"]*z>=0 else "loss_trigger" if net<=-self.rules["trade_loss_trigger_usd"] else "time_exit" if t-a["first_fill"]>=self.rules["max_holding_seconds"] else None
                    if reason:
                        self.request_exit(t,reason)
                self.state["reason"]="EXIT_PENDING" if self.state["active"] and self.state["active"].get("exit_reason") else "PAIR_OPEN_OR_ENTERING" if self.state["active"] else "COOLDOWN"
            elif self.state["enabled"]:
                self.entry_check(t,ratio,mids,q,opened,clock)
            if new and opened:
                self.state["history"].append(ratio)
                self.state["history"]=self.state["history"][-self.rules["lookback_observations"]:]
            self.save()

    def entry_check(self,t,ratio,mids,q,opened,clock):
        r=self.rules
        y,x=r["symbols"]
        reason=None
        history=self.state["history"]
        today=datetime.fromtimestamp(t,IST).date()
        daily=sum(a["net_usd"] for a in self.closed() if a["accounting_complete"] and datetime.fromtimestamp(a["closed_at"],IST).date()==today)
        if not opened or clock>=r["last_entry_new_york"]:
            reason="OUTSIDE_ENTRY_SESSION"
        elif t<self.state["cooldown_until"]:
            reason="COOLDOWN"
        elif daily<=-r["daily_loss_trigger_usd"]:
            reason="DAILY_LOSS_TRIGGER"
        elif any(not a["accounting_complete"] for a in self.closed()):
            reason="ACCOUNTING_RECONCILIATION_REQUIRED"
        elif len(history)<r["lookback_observations"]:
            reason="WARMING_UP"
        else:
            mean,std=statistics.mean(history),statistics.stdev(history)
            if std<1e-9:
                reason="NO_FINITE_DISPERSION"
            else:
                z=(ratio-mean)/std
                self.state["last_signal"]=dict(t=t,z=z,mean=mean,std=std)
                if not r["entry_z"]<=abs(z)<r["stop_z"]:
                    reason="WAITING_FOR_SIGNAL"
                else:
                    side=-1 if z>0 else 1
                    ny=math.floor(r["max_gross_usd"]/2/mids[y])
                    nx=round(ny*mids[y]/mids[x])
                    gross=ny*mids[y]+nx*mids[x]
                    mismatch=abs(ny*mids[y]-nx*mids[x])/(gross/2) if gross else math.inf
                    spread=ny*(q[y]["ask"]-q[y]["bid"])+nx*(q[x]["ask"]-q[x]["bid"])
                    projected=side*ny*(mids[x]*math.exp(mean)-mids[y])-spread-2*gross*(r["commission_bps"]+r["adverse_slippage_bps"])/10000-gross/2*r["short_borrow_annual"]*r["max_holding_seconds"]/(365*86400)
                    self.state["last_signal"].update(projected_net_usd=projected,projected_is_not_fair_value=True)
                    if min(ny,nx)<1 or gross>r["max_gross_usd"] or mismatch>r["max_hedge_notional_mismatch"]:
                        reason="INTEGER_HEDGE_OR_SIZE_GATE"
                    elif projected<r["minimum_projected_net_usd"]:
                        reason="PROJECTED_MOVE_DOES_NOT_COVER_COSTS"
                    else:
                        self.state["signals"]+=1
                        self.state["active"]=dict(id=uuid.uuid4().hex,signal_at=t,entry_due=t+r["latency_seconds"],entry_deadline=t+r["entry_timeout_seconds"],mean=mean,std=std,entry_z=z,side=side,quantities={y:side*ny,x:-side*nx},positions={y:0,x:0},entry_filled={y:False,x:False},cash=0.,fees=0.,borrow=0.,last_accrual=t,first_fill=None,fills=[],exit_reason=None,exit_due=None,overnight_unreconciled=False,rules_at_entry=r.copy(),rule_version=self.rule_hash,source="IEX_ONLY_CONDITIONAL_FILLS",real_broker_execution=False)
                        self.event(t,"signal",dict(id=self.state["active"]["id"],z=z,projected_net_usd=projected))
                        reason="ENTRY_PENDING_NEXT_QUOTE"
        self.state["reason"]=reason
        if reason:
            self.state["blocked"][reason]=self.state["blocked"].get(reason,0)+1

    def snapshot(self):
        with self.lock:
            trades=self.closed()
            settled=[a for a in trades if a["accounting_complete"]]
            monthly={}
            for a in settled:
                month=datetime.fromtimestamp(a["closed_at"],IST).strftime("%Y-%m")
                m=monthly.setdefault(month,dict(closed=0,wins=0,losses=0,net_usd=0.,target=0,stop=0,time=0))
                m["closed"]+=1;m["wins"]+=a["net_usd"]>1e-9;m["losses"]+=a["net_usd"]< -1e-9;m["net_usd"]+=a["net_usd"]
                m["target"]+=a["exit_reason"]=="spread_target";m["stop"]+=a["exit_reason"] in ("spread_stop","loss_trigger");m["time"]+=a["exit_reason"]=="time_exit"
            return dict(mode="EXPERIMENTAL_LOCAL_SHADOW_NOT_NAV",enabled=self.state["enabled"],reason=self.state["reason"],rule_version=self.rule_hash,warmup=len(self.state["history"]),warmup_required=self.rules["lookback_observations"],signals=self.state["signals"],no_fill_attempts=self.state["no_fill_attempts"],active=self.state["active"],open_estimated_liquidation_pnl=self.pnl(self.state["active"]) if self.state["active"] else None,valuation_asof=self.state["last_valid"],closed=len(trades),full_pairs=sum(a["entry_complete"] for a in trades),pending_accounting=len(trades)-len(settled),wins=sum(a["net_usd"]>1e-9 for a in settled),losses=sum(a["net_usd"]< -1e-9 for a in settled),net_usd=sum(a["net_usd"] for a in settled),reasons=dict(Counter(a["exit_reason"] for a in trades)),monthly=monthly,blocked=self.state["blocked"],last_signal=self.state["last_signal"],recent_trades=trades[-50:],real_broker_orders_enabled=False,edge_proven=False)
