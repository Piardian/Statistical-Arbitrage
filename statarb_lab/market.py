"""Deterministic order-book and tape primitives shared by live and tests."""
from collections import deque
import math


class GapError(ValueError):
    pass


class Book:
    def __init__(self):
        self.bids, self.asks = {}, {}
        self.last = None
        self.bridged = False
        self.valid = False

    def snapshot(self, data):
        self.bids = {float(p): float(q) for p,q in data["bids"] if float(q)>0}
        self.asks = {float(p): float(q) for p,q in data["asks"] if float(q)>0}
        self.last = int(data["lastUpdateId"])
        self.bridged = self.valid = False

    def update(self, d):
        if self.last is None:
            return False
        if int(d["u"]) < self.last or (self.bridged and int(d["u"]) <= self.last):
            return False
        if not self.bridged:
            if not int(d["U"]) <= self.last <= int(d["u"]):
                self.valid = False
                raise GapError("First event does not bridge REST snapshot")
        elif int(d["pu"]) != self.last:
            self.valid = False
            raise GapError("Depth pu/u chain broken")
        for side, key in ((self.bids,"b"),(self.asks,"a")):
            for p,q in d[key]:
                p,q = float(p),float(q)
                if q:
                    side[p] = q
                else:
                    side.pop(p,None)
        self.last = int(d["u"])
        self.bridged = True
        self.valid = bool(self.bids and self.asks and max(self.bids)<min(self.asks))
        if not self.valid:
            raise GapError("Crossed or empty reconstructed book")
        return True

    def imbalance(self, levels=5):
        bid = sum(self.bids[p]*p for p in sorted(self.bids,reverse=True)[:levels])
        ask = sum(self.asks[p]*p for p in sorted(self.asks)[:levels])
        return (bid-ask)/(bid+ask) if bid+ask else 0.


class Tape:
    def __init__(self):
        self.trades = deque()
        self.last_id = None
        self.valid_since = None
        self.last_recv_ms = None

    def add(self, d, recv_ms, warmup_ms=10000):
        ident = int(d["a"])
        if self.last_id is not None and ident <= self.last_id:
            return "duplicate"
        gap = self.last_id is not None and ident != self.last_id+1
        idle = self.last_recv_ms is not None and recv_ms-self.last_recv_ms >= warmup_ms
        if gap or idle:
            self.trades.clear()
            self.valid_since = recv_ms
        if self.valid_since is None:
            self.valid_since = recv_ms
        self.last_id = ident
        self.last_recv_ms = recv_ms
        notional = float(d["p"])*float(d.get("nq",d["q"]))
        self.trades.append((recv_ms, -notional if d["m"] else notional))
        while self.trades and self.trades[0][0]<recv_ms-120000:
            self.trades.popleft()
        return "gap" if gap else ("idle_reset" if idle else "ok")

    def score(self, now_ms, seconds):
        window_ms = seconds*1000
        if (self.valid_since is None or self.last_recv_ms is None
                or now_ms-self.valid_since < window_ms
                or now_ms-self.last_recv_ms > window_ms):
            return None
        values = [v for t,v in self.trades if now_ms-window_ms<=t<=now_ms]
        total = sum(abs(v) for v in values)
        return sum(values)/total if total>0 else None


def signal(model, ymid, xmid):
    return (math.log(ymid)-model["intercept"]-model["beta"]*math.log(xmid)-model["mean"])/model["sd"]


class PassiveOrder:
    """Conservative MBP queue: no credit for cancellations; only eligible trades drain queue."""
    def __init__(self, side, price, quantity, ahead):
        self.side, self.price = side, price
        self.remaining, self.ahead = quantity, ahead

    def trade(self, d):
        p = float(d["p"])
        if bool(d["m"]) != (self.side>0) or p != self.price:
            return 0.
        qty = float(d.get("nq",d["q"]))
        used = min(self.ahead,qty)
        self.ahead -= used
        fill = min(self.remaining,qty-used)
        self.remaining -= fill
        return fill
