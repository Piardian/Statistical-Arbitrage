"""Bounded, read-only USD-M forward recorder. Ctrl+C closes files cleanly."""
import argparse
import asyncio
from collections import Counter, deque
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import time
import shutil
import websockets
from common import ROOT, config, symbols, get, digest, write_json
from market import Book, Tape, GapError, signal


class Recorder:
    def __init__(self, directory):
        self.directory = directory
        self.file = gzip.open(directory / "events.jsonl.gz", "xt", encoding="utf-8")
        self.seq = 0
        self.counts = Counter()
        self.last_flush = time.monotonic()

    def log(self, kind, data, symbol=None):
        self.seq += 1
        row = dict(seq=self.seq, recv_ns=time.time_ns(), mono_ns=time.monotonic_ns(),
                   kind=kind, symbol=symbol, data=data)
        self.file.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
        self.counts[kind] += 1
        if time.monotonic()-self.last_flush>5:
            self.file.flush()
            self.last_flush=time.monotonic()
        return row

    def close(self):
        self.file.close()


class Collector:
    def __init__(self, formation, directory):
        self.formation = Path(formation)
        integrity=json.loads((self.formation/"integrity.json").read_text())
        for filename,sha in integrity.items():
            if digest(self.formation/filename)!=sha:
                raise ValueError(f"Formation integrity failed: {filename}")
        protocol = json.loads((self.formation / "protocol.json").read_text())
        self.c = protocol["config"]
        if digest(ROOT / "config.json") != protocol["config_sha256"]:
            raise ValueError("Config changed after freeze; prepare a new formation")
        for filename, sha in protocol["code_sha256"].items():
            if digest(ROOT/filename)!=sha:
                raise ValueError(f"Code changed after freeze: {filename}")
        self.models = json.loads((self.formation / "models.json").read_text())
        if self.models["protocol_sha256"] != digest(self.formation/"protocol.json"):
            raise ValueError("Formation protocol integrity mismatch")
        self.r = Recorder(directory)
        self.books = {s:Book() for s in symbols(self.c)}
        self.tapes = {s:Tape() for s in symbols(self.c)}
        self.buffers = {s:deque(maxlen=20000) for s in self.books}
        self.tasks = {}
        self.quotes = {}
        self.depth_ms = {}
        self.last_signal = {}
        self.last_alarm = {}
        self.start_ms = time.time_ns()//1000000
        self.stop = asyncio.Event()
        self.offset_ms = 0.
        self.directory = directory
        self.r.log("session_start", dict(formation=str(formation), config=self.c,
                   models=self.models, protocol_sha256=digest(self.formation/"protocol.json")))

    def invalidate(self, symbol, reason):
        self.books[symbol] = Book()
        self.buffers[symbol].clear()
        self.depth_ms.pop(symbol,None)
        self.r.log("gap", {"reason":reason},symbol)

    async def snapshot(self, s):
        try:
            data = await asyncio.to_thread(get,"depth",symbol=s,limit=1000)
            self.r.log("snapshot",data,s)
            self.books[s].snapshot(data)
            buffer = list(self.buffers[s])
            self.buffers[s].clear()
            for d in buffer:
                self.apply_depth(s,d)
        except Exception as exc:
            self.invalidate(s,"snapshot_or_bridge: "+str(exc))

    def apply_depth(self,s,d):
        if self.books[s].update(d):
            self.depth_ms[s]=time.time_ns()//1000000
            self.r.log("depth_applied",d,s)

    async def stream(self, route, names):
        url=f"wss://fstream.binance.com/{route}/stream?streams="+"/".join(names)
        while not self.stop.is_set():
            try:
                async with websockets.connect(url,ping_interval=20,ping_timeout=20,max_queue=8192) as ws:
                    self.r.log("connected",{"route":route,"url":url})
                    while not self.stop.is_set():
                        raw=await asyncio.wait_for(ws.recv(),timeout=30)
                        payload=json.loads(raw)
                        d=payload.get("data",payload)
                        s=d.get("s")
                        if s not in self.books:
                            self.r.log("unexpected",payload)
                            continue
                        received=time.time_ns()//1000000
                        self.r.log("raw_"+route,payload,s)
                        kind=d.get("e")
                        if kind=="depthUpdate":
                            if self.books[s].last is None:
                                if len(self.buffers[s])==self.buffers[s].maxlen:
                                    self.invalidate(s,"bootstrap_buffer_overflow")
                                self.buffers[s].append(d)
                                if s not in self.tasks or self.tasks[s].done():
                                    self.tasks[s]=asyncio.create_task(self.snapshot(s))
                            else:
                                try:
                                    self.apply_depth(s,d)
                                except GapError as exc:
                                    self.invalidate(s,str(exc))
                        elif kind=="bookTicker":
                            q={k:float(d[k]) for k in ("b","a","B","A")}
                            if not 0<q["b"]<q["a"] or min(q["B"],q["A"])<=0:
                                self.quotes.pop(s,None)
                                self.r.log("gap",{"reason":"invalid_BBO"},s)
                                continue
                            age=received+self.offset_ms-int(d["E"])
                            q.update(t=received,exchange_ms=int(d["E"]),exchange_age_ms=age)
                            self.quotes[s]=q
                            self.r.log("quote",q,s)
                        elif kind=="aggTrade":
                            if abs(received+self.offset_ms-int(d["E"]))>self.c["max_quote_age_ms"]:
                                self.tapes[s]=Tape()
                                self.r.log("gap",{"reason":"stale_exchange_trade"},s)
                                continue
                            result=self.tapes[s].add(d,received,self.c["flow_window_seconds"]*1000)
                            if result=="gap":
                                self.r.log("gap",{"reason":"aggregate_trade_id_gap"},s)
                            if result!="duplicate":
                                self.r.log("trade",d,s)
                        elif kind=="markPriceUpdate":
                            self.r.log("mark",d,s)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.r.log("disconnect",{"route":route,"error":repr(exc)})
                for s in self.books:
                    if route=="public":
                        if s in self.tasks and not self.tasks[s].done():
                            self.tasks[s].cancel()
                        self.invalidate(s,"public_disconnect")
                        self.quotes.pop(s,None)
                    else:
                        self.tapes[s]=Tape()
                        self.r.log("gap",{"reason":"market_disconnect"},s)
                await asyncio.sleep(2)

    async def sample(self):
        while not self.stop.is_set():
            now=time.time_ns()//1000000
            compressed_bytes=self.r.file.buffer.fileobj.tell()
            if compressed_bytes>=self.c["max_capture_bytes"] or shutil.disk_usage(self.directory).free<2*1024**3:
                self.r.log("capture_limit",{"reason":"disk_budget"})
                self.stop.set()
                return
            if (self.directory/"STOP").exists():
                self.r.log("capture_limit",{"reason":"user_stop_file"})
                self.stop.set()
                return
            for name,m in self.models["models"].items():
                y,x=m["y"],m["x"]
                reasons=[]
                if not m["enabled"]:
                    reasons.append("formation_rejected")
                if now+self.offset_ms>=self.models["expires_ms"]:
                    reasons.append("model_expired")
                for s in (y,x):
                    q=self.quotes.get(s)
                    if not q or now-q["t"]>self.c["max_quote_age_ms"]:
                        reasons.append(s+":stale_quote")
                    elif abs(q["exchange_age_ms"])>self.c["max_quote_age_ms"]:
                        reasons.append(s+":exchange_clock_or_lag")
                    if not self.books[s].valid or now-self.depth_ms.get(s,0)>self.c["max_quote_age_ms"]:
                        reasons.append(s+":invalid_or_stale_depth")
                z=None
                if y in self.quotes and x in self.quotes:
                    qy,qx=self.quotes[y],self.quotes[x]
                    z=signal(m,(qy["a"]+qy["b"])/2,(qx["a"]+qx["b"])/2)
                ty=self.tapes[y].score(now,self.c["flow_window_seconds"])
                tx=self.tapes[x].score(now,self.c["flow_window_seconds"])
                side=-1 if z is not None and z>0 else 1
                flow=None if ty is None or tx is None else side*(ty-m["beta"]*tx)/(1+m["beta"])
                row=dict(pair=name,y=y,x=x,z=z,beta=m["beta"],enabled=not reasons,
                         blocked=reasons,flow_score=flow,flow_pass=flow is not None and flow>=self.c["flow_threshold"],
                         y_book_imbalance=self.books[y].imbalance() if self.books[y].valid else None,
                         x_book_imbalance=self.books[x].imbalance() if self.books[x].valid else None)
                self.r.log("signal",row)
                self.last_signal[name]=row
                if row["enabled"] and abs(z)>=self.c["entry_z"] and now-self.last_alarm.get(name,0)>60000:
                    self.last_alarm[name]=now
                    print(f"MODEL SAPMASI {name}: z={z:.2f}; akis={flow}; emir YOK",flush=True)
            write_json(self.directory/"status.json",dict(state="RECORDING_READ_ONLY",updated_utc=datetime.now(timezone.utc).isoformat(),
                       events=self.r.seq,compressed_bytes=compressed_bytes,counts=dict(self.r.counts),valid_books={s:b.valid for s,b in self.books.items()},
                       latest=self.last_signal,live_orders=False))
            await asyncio.sleep(1)

    async def run(self,seconds):
        t0=time.time_ns()/1e6
        server=await asyncio.to_thread(get,"time")
        self.offset_ms=server["serverTime"]-(t0+time.time_ns()/1e6)/2
        self.r.log("clock",{"offset_ms":self.offset_ms,"rtt_ms":time.time_ns()/1e6-t0})
        names=symbols(self.c)
        tasks=[asyncio.create_task(self.stream("public",[f"{s.lower()}@{kind}" for s in names for kind in ("bookTicker","depth@100ms")])),
               asyncio.create_task(self.stream("market",[f"{s.lower()}@{kind}" for s in names for kind in ("aggTrade","markPrice@1s")])),
               asyncio.create_task(self.sample())]
        try:
            try:
                await asyncio.wait_for(self.stop.wait(),timeout=seconds)
            except asyncio.TimeoutError:
                pass
        finally:
            self.stop.set()
            for task in tasks+list(self.tasks.values()):
                task.cancel()
            await asyncio.gather(*tasks,*self.tasks.values(),return_exceptions=True)
            capture_end_ms=time.time_ns()//1000000
            # Settled funding only, never predict cash flows from indicative mark stream r.
            funding_ok=True
            for s in names:
                try:
                    cursor=int(self.start_ms+self.offset_ms)-1000
                    while cursor<=time.time_ns()//1000000:
                        rows=await asyncio.to_thread(get,"fundingRate",symbol=s,startTime=cursor,
                                                     endTime=int(capture_end_ms+self.offset_ms),limit=1000)
                        for row in rows:
                            self.r.log("funding_settled",row,s)
                        if len(rows)<1000:
                            break
                        cursor=int(rows[-1]["fundingTime"])+1
                except Exception as exc:
                    funding_ok=False
                    self.r.log("funding_error",{"error":repr(exc)},s)
            self.r.log("session_end",{"funding_fetch_complete":funding_ok,"capture_end_ms":capture_end_ms})
            self.r.close()
            write_json(self.directory/"final_status.json",dict(state="COMPLETED_READ_ONLY",events=self.r.seq,
                       counts=dict(self.r.counts),funding_fetch_complete=funding_ok,live_orders=False))


async def main(args):
    formation=Path(args.formation) if args.formation else Path(json.loads((ROOT/"latest_formation.json").read_text())["path"])
    directory=ROOT/"runs"/(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_forward")
    directory.mkdir(parents=True,exist_ok=False)
    collector=Collector(formation,directory)
    write_json(ROOT/"latest_forward.json",{"path":str(directory)})
    print("READ_ONLY_RECORDING",directory,flush=True)
    await collector.run(args.seconds)
    print("RECORDING_COMPLETE",directory,flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--seconds",type=int,default=600)
    p.add_argument("--formation")
    a=p.parse_args()
    if not 10<=a.seconds<=86400:
        p.error("Use a bounded recording between 10 and 86400 seconds")
    asyncio.run(main(a))
