"""Arrival-ordered two-leg research replay; MBP queue is a model, not broker fills."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import math
from common import ROOT, digest, write_json
from market import PassiveOrder


class PairRun:
    def __init__(self,name,model,flow,maker,c):
        self.name,self.m,self.flow,self.maker,self.c=name,model,flow,maker,c
        self.q={model["y"]:0.,model["x"]:0.}
        self.actions=[]
        self.order=None
        self.state="flat"
        self.fills=[]
        self.closed=[]
        self.attempts=0
        self.missed=0
        self.start=0
        self.first_fill=None
        self.group_start=0
        self.signal_side=0
        self.deadline=0
        self.last_signal=None
        self.reason=""
        self.queue=None
        self.queue_active_ms=None
        self.offset_ms=0.
        self.entry_completed=False
        self.entry_filled_symbols=set()
        self.exit_filled_symbols=set()

    def exit(self,now,reason,immediate=False):
        if self.state in ("flat","exiting"):
            return
        self.reason=reason
        self.order=None
        self.queue=None
        self.actions=[]
        self.state="exiting"
        due=now if immediate else now+self.c["latency_ms"]
        self.actions=[dict(s=s,q=-q,due=due,reason="exit:"+reason)
                      for s,q in self.q.items() if abs(q)>1e-12]

    def fill(self,s,q,price,maker,now,role="entry"):
        if not abs(q)>1e-12:
            return
        if self.first_fill is None:
            self.first_fill=now
        self.q[s]+=q
        if abs(self.q[s])<1e-10:
            self.q[s]=0.
        if role=="entry":
            self.entry_filled_symbols.add(s)
        elif role=="exit":
            self.exit_filled_symbols.add(s)
        fee=abs(q*price)*(self.c["maker_fee_bps"] if maker else self.c["taker_fee_bps"])/10000
        self.fills.append(dict(t=now,s=s,q=q,p=price,fee=fee,maker=maker,role=role))

    def on_signal(self,d,now,quotes):
        self.last_signal=d
        if self.state!="flat":
            if not d["enabled"]:
                self.exit(now,"data_or_model_gate")
            elif abs(d["z"])>=self.c["stop_z"]:
                self.exit(now,"spread_stop")
            elif abs(d["z"])<=self.c["exit_z"] or self.signal_side*d["z"]>=0:
                self.exit(now,"spread_exit")
            return
        z=d["z"]
        if not self.m["enabled"] or not d["enabled"] or z is None or not self.c["entry_z"]<=abs(z)<self.c["stop_z"]:
            return
        if self.flow and not d["flow_pass"]:
            return
        y,x=self.m["y"],self.m["x"]
        if y not in quotes or x not in quotes:
            return
        self.attempts+=1
        self.start=now
        self.first_fill=None
        self.entry_completed=False
        self.entry_filled_symbols=set()
        self.exit_filled_symbols=set()
        self.group_start=len(self.fills)
        self.signal_side=-1 if z>0 else 1
        py=(quotes[y]["a"]+quotes[y]["b"])/2
        px=(quotes[x]["a"]+quotes[x]["b"])/2
        b=self.m["beta"]
        self.ratio=b*py/px
        qty=self.c["pair_gross_usd"]/(1+b)/py
        due=now+self.c["latency_ms"]
        self.deadline=due+self.c["maker_timeout_ms"]+self.c["latency_ms"]
        self.state="entering"
        if self.maker:
            # Price is chosen at decision time, never improved retrospectively at activation.
            price=quotes[y]["b"] if self.signal_side>0 else quotes[y]["a"]
            self.order=dict(s=y,side=self.signal_side,price=price,qty=qty,due=due)
        else:
            self.actions=[dict(s=y,q=self.signal_side*qty,due=due,reason="entry"),
                          dict(s=x,q=-self.signal_side*qty*self.ratio,due=due,reason="entry")]

    def advance(self,now,quotes,books):
        if self.state=="flat":
            return
        if self.first_fill is not None and now-self.first_fill>=self.c["max_holding_seconds"]*1000:
            self.exit(now,"time_stop")
        if self.state in ("entering","hedging") and now>=self.deadline:
            # Cancel every outstanding entry/hedge action at the deadline. Any filled
            # exposure is immediately unwound; it is never promoted to a paired trade.
            self.order=None
            self.queue=None
            self.actions=[]
            if not any(abs(q)>1e-12 for q in self.q.values()):
                self.state="flat"
                self.missed+=1
                return
            self.exit(now,"hedge_timeout" if self.state=="hedging" else "entry_timeout_partial",
                      immediate=self.state=="hedging")
        if self.order and now>=self.order["due"]:
            o=self.order
            q=quotes.get(o["s"])
            if fresh(q,now,self.c) and q["t"]>=o["due"] and books.get(o["s"],False):
                # Post-only cancellation if the frozen price would cross the opposing quote.
                if (o["side"]>0 and o["price"]>=q["a"]) or (o["side"]<0 and o["price"]<=q["b"]):
                    self.order=None
                    self.state="flat"
                    self.missed+=1
                    return
                # Only model a limit still at the best quote. No invented deeper-queue sizes.
                best=q["b"] if o["side"]>0 else q["a"]
                if o["price"]!=best:
                    self.order=None
                    self.state="flat"
                    self.missed+=1
                    return
                ahead=q["B"] if o["side"]>0 else q["A"]
                self.queue=PassiveOrder(o["side"],o["price"],o["qty"],ahead)
                self.queue_active_ms=now
                self.order=None
        remaining=[]
        for a in self.actions:
            q=quotes.get(a["s"])
            if now<a["due"] or not fresh(q,now,self.c) or q["t"]<a["due"] or not books.get(a["s"],False):
                remaining.append(a)
                continue
            buy=a["q"]>0
            sizekey="left_ask" if buy else "left_bid"
            capacity=q.get(sizekey,q["A"] if buy else q["B"])
            amount=min(abs(a["q"]),capacity)
            q[sizekey]=max(0.,capacity-amount)
            signed=amount if buy else -amount
            raw=q["a"] if buy else q["b"]
            price=raw*(1+(1 if buy else -1)*self.c["extra_taker_slippage_bps"]/10000)
            role="exit" if a["reason"].startswith("exit:") else "entry"
            self.fill(a["s"],signed,price,False,now,role=role)
            a["q"]-=signed
            if abs(a["q"])>1e-10:
                remaining.append(a)
        self.actions=remaining
        if (self.state in ("entering","hedging") and not self.actions
                and (not self.maker or self.queue is None)):
            self.state="open"
            self.entry_completed=True
        if self.state=="exiting" and not self.actions and not any(abs(q)>1e-10 for q in self.q.values()):
            if self.first_fill is not None:
                fs=self.fills[self.group_start:]
                full_pair=(self.entry_completed
                           and self.entry_filled_symbols=={self.m["y"],self.m["x"]}
                           and self.exit_filled_symbols=={self.m["y"],self.m["x"]})
                gross=-sum(f["q"]*f["p"] for f in fs)
                self.closed.append(dict(start=self.first_fill,end=now,gross=gross,
                                        fees=sum(f["fee"] for f in fs),reason=self.reason,
                                        fill_count=len(fs),is_full_pair=full_pair))
            self.state="flat"
            self.first_fill=None
            self.entry_completed=False
            self.entry_filled_symbols=set()
            self.exit_filled_symbols=set()

    def on_trade(self,d,s,now):
        if self.queue is None or s!=self.m["y"] or self.state not in ("entering","hedging"):
            return
        # aggTrade can aggregate up to 100ms and arrive late on a different socket.
        # Exclude the entire ambiguous interval around order activation.
        if int(d["T"])-100<=self.queue_active_ms+self.offset_ms:
            return
        # Trade was received after activation. RPI-excluded volume is used when available.
        fill=self.queue.trade(d)
        if fill:
            signed=self.queue.side*fill
            self.fill(s,signed,self.queue.price,True,now,role="entry")
            self.actions.append(dict(s=self.m["x"],q=-signed*self.ratio,
                                     due=now+self.c["latency_ms"],reason="hedge"))
        if self.queue.remaining<=1e-12:
            self.queue=None
            self.state="hedging" if self.actions else "open"
            if self.state=="open":
                self.entry_completed=True


def fresh(q,now,c):
    return q is not None and 0<=now-q["t"]<=c["max_quote_age_ms"] and abs(q["exchange_age_ms"])<=c["max_quote_age_ms"]


def replay(path):
    path=Path(path)
    event_file=path/"events.jsonl.gz"
    quotes,books={},{}
    variants={}
    arm_quotes={}
    counts=Counter()
    funding=[]
    models={}
    previous_ns=0
    previous_recv=0
    previous_seq=0
    started=ended=None
    funding_complete=False
    offset=0.
    last_mark={}
    for line in gzip.open(event_file,"rt",encoding="utf-8"):
        row=json.loads(line)
        if row["seq"]!=previous_seq+1 or row["mono_ns"]<previous_ns or row["recv_ns"]<previous_recv:
            raise ValueError("Recorder event ordering/integrity failure")
        previous_seq,previous_ns=row["seq"],row["mono_ns"]
        previous_recv=row["recv_ns"]
        now=row["recv_ns"]//1000000
        kind,d,s=row["kind"],row["data"],row["symbol"]
        counts[kind]+=1
        if kind=="session_start":
            c=d["config"]
            models=d["models"]["models"]
            started=now
            for flow in (False,True):
                for maker in (False,True):
                    key=("flow" if flow else "spread")+"_"+("maker" if maker else "taker")
                    variants[key]={n:PairRun(n,m,flow,maker,c) for n,m in models.items()}
                    arm_quotes[key]={}
        elif kind=="clock":
            offset=d["offset_ms"]
            for runs in variants.values():
                for sim in runs.values():
                    sim.offset_ms=offset
        elif kind=="session_end":
            ended=d.get("capture_end_ms",now)
            funding_complete=d["funding_fetch_complete"]
        elif kind=="quote":
            # Each simulation variant has its own liquidity budget for counterfactual comparison.
            quotes[s]={**d,"t":now}
            for aq in arm_quotes.values():
                aq[s]={**d,"t":now}
        elif kind=="mark":
            last_mark[s]=dict(p=float(d["p"]),t=now)
        elif kind=="depth_applied":
            books[s]=True
        elif kind=="snapshot":
            books[s]=False
        elif kind=="gap":
            books[s]=False
            quotes.pop(s,None)
            for aq in arm_quotes.values():
                aq.pop(s,None)
            for runs in variants.values():
                for sim in runs.values():
                    if s in sim.q:
                        sim.exit(now,"data_gap")
        elif kind=="funding_settled":
            funding.append((s,d))
        # Funding metadata is fetched after capture; do not advance simulated execution on it.
        if kind not in ("session_end","funding_settled","funding_error"):
            for key,runs in variants.items():
                # Independent arms, shared depth capacity inside each arm.
                local=arm_quotes[key]
                for sim in runs.values():
                    sim.advance(now,local,books)
                    if kind=="trade":
                        sim.on_trade(d,s,now)
                    elif kind=="signal" and sim.name==d["pair"]:
                        sim.on_signal(d,now,local)
    if started is None or ended is None:
        raise ValueError("Incomplete capture: no clean session end; no PnL report")
    results={}
    for key,runs in variants.items():
        pair_results={}
        for n,sim in runs.items():
            funding_cash=0.
            funding_errors=[]
            funding_rows=[]
            for s,d in funding:
                if s not in sim.q:
                    continue
                ft=int(d["fundingTime"])
                # Exchange-time tie handled conservatively: a fill exactly at settlement earns nothing.
                q=sum(f["q"] for f in sim.fills if f["s"]==s and f["t"]+offset<ft)
                mark=d.get("markPrice")
                if abs(q)>1e-10 and (mark in (None,"",0,"0")):
                    funding_errors.append(f"Missing settlement mark {s}@{ft}")
                    continue
                cash=-q*float(mark or 0)*float(d["fundingRate"])
                funding_cash+=cash
                funding_rows.append(dict(s=s,t=ft,q=q,cash=cash))
            # Virtual self-financing linear-contract ledger, normalized against explicit arm capital.
            # Does not model exchange margin/liquidation, minimum lots, or historical fee tiers.
            traded=-sum(f["q"]*f["p"] for f in sim.fills)
            fees=sum(f["fee"] for f in sim.fills)
            open_value=0.
            stale_open=False
            for s,q in sim.q.items():
                if abs(q)<=1e-10:
                    continue
                quote=quotes.get(s)
                quote_fresh=fresh(quote,ended,c)
                mark_row=last_mark.get(s)
                mark_fresh=(mark_row is not None
                            and 0<=ended-mark_row["t"]<=c["max_quote_age_ms"])
                if not mark_fresh and not quote_fresh:
                    stale_open=True
                    continue
                mark=(mark_row["p"] if mark_fresh else (quote["a"]+quote["b"])/2)
                open_value+=q*mark
            gross=traded+open_value
            # Stress fixed fills: observed bid/ask is already in prices. Scale fees + explicit extra slippage.
            slip=sum(abs(f["q"]*f["p"]/(1+(1 if f["q"]>0 else -1)*c["extra_taker_slippage_bps"]/10000))
                     *c["extra_taker_slippage_bps"]/10000 for f in sim.fills if not f["maker"])
            valid=funding_complete and not funding_errors and not stale_open
            net={str(m):gross+funding_cash-m*fees-(m-1)*slip if valid else None for m in c["cost_stress"]}
            pair_results[n]=dict(enabled_at_formation=models[n]["enabled"],attempts=sim.attempts,
                 missed_or_postonly_rejected=sim.missed,closed_pair_trades=sum(1 for trade in sim.closed if trade.get("is_full_pair",False)),
                 completed_round_trips=len(sim.closed),
                 unpaired_unwinds=sum(1 for trade in sim.closed if not trade.get("is_full_pair",False)),
                 state=sim.state,
                 open_quantities=sim.q,fill_count=len(sim.fills),gross_mtm_usd=gross,fees_usd=fees,
                 funding_cash_usd=funding_cash,net_mtm_usd=net,pnl_valid=valid,
                 funding_errors=funding_errors,stale_open_valuation=stale_open,closed=sim.closed,
                 fills=sim.fills,funding_ledger=funding_rows)
        results[key]=pair_results
    report=dict(status="INSUFFICIENT_FORWARD_DATA_NO_EDGE_CLAIM",live_orders=False,
         capture_seconds=(ended-started)/1000,event_counts=dict(counts),data_sha256=digest(event_file),
         replay_code_sha256=digest(Path(__file__)),
         funding_fetch_complete=funding_complete,variants=results,
         limitations=["MBP inferred conservative queue; no cancellation credit, hidden queue and RPI uncertainty",
                      "No market impact, liquidation or exchange margin simulator; small fixed notional only",
                      "Fees/slippage are assumptions, not verified account fees; no actual broker fills",
                      "Short capture, correlated overlapping pairs, no confidence or profitability conclusion",
                      "Open positions remain open at capture end; MTM is not a realized trade",
                      "Historical formation uses last-trade minute closes; forward z uses midquotes",
                      "Rejected formations never generate trading attempts"],
         created_utc=datetime.now(timezone.utc).isoformat())
    write_json(path/"replay_report.json",report)
    print(json.dumps({k:{n:{a:r[a] for a in ("closed_pair_trades","attempts","net_mtm_usd","state")} for n,r in v.items()}
                      for k,v in results.items()},indent=2))
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("path",nargs="?")
    args=p.parse_args()
    directory=args.path or json.loads((ROOT/"latest_forward.json").read_text())["path"]
    replay(directory)
