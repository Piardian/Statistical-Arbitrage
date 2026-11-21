"""Freeze all hypotheses before inspecting subsequent forward returns."""
import argparse
from datetime import datetime, timezone
import platform
import sys
import shutil
from importlib.metadata import version
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller, coint
from common import ROOT, config, symbols, get, digest, write_json


def holm(pvalues, alpha):
    ordered = sorted(pvalues, key=pvalues.get)
    passed = {k: False for k in ordered}
    for i, k in enumerate(ordered):
        if pvalues[k] > alpha / (len(ordered) - i):
            break
        passed[k] = True
    return passed


def fit(y, x, c):
    ly, lx = np.log(y), np.log(x)
    beta, intercept = np.polyfit(lx, ly, 1)
    residual = ly - intercept - beta * lx
    phi = float(np.polyfit(residual[:-1], residual[1:], 1)[0])
    half = float(-np.log(2) / np.log(phi)) if 0 < phi < 1 else None
    # Fixed lag count, no lag search or parameter optimization.
    p = float(coint(ly, lx, trend="c", maxlag=10, autolag=None)[1])
    levels = [float(adfuller(v, maxlag=10, autolag=None)[1]) for v in (ly, lx)]
    diffs = [float(adfuller(np.diff(v), maxlag=10, autolag=None)[1]) for v in (ly, lx)]
    sd = float(np.std(residual, ddof=1))
    return dict(beta=float(beta), intercept=float(intercept), mean=float(residual.mean()), sd=sd,
                pvalue=p, level_adf_p=levels, difference_adf_p=diffs, phi=phi, half_life_minutes=half,
                basic_gate=bool(.1 <= beta <= 5 and sd > 1e-8 and half is not None
                                and c["half_life_min_minutes"] <= half <= c["half_life_max_minutes"]
                                and min(levels) > .05 and max(diffs) < .05))


def prepare():
    c = config()
    # Exchange clock, last fully closed minute. All symbols must match this exact grid.
    cutoff = int(get("time")["serverTime"]) // 60000 * 60000
    start = cutoff - c["formation_minutes"] * 60000
    directory = ROOT / "runs" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_formation")
    directory.mkdir(parents=True, exist_ok=False)
    source=directory/"source"
    source.mkdir()
    for p in [*ROOT.glob("*.py"),ROOT/"config.json",ROOT/"requirements.txt"]:
        shutil.copy2(p,source/p.name)
    write_json(directory / "protocol.json", {"config": c, "created_utc": datetime.now(timezone.utc).isoformat(),
               "classification": "FORMATION_ONLY_NO_PNL", "data_cutoff_ms": cutoff,
               "code_sha256": {p.name: digest(p) for p in sorted(ROOT.glob("*.py"))},
               "config_sha256": digest(ROOT / "config.json"), "python": sys.version, "platform": platform.platform(),
               "dependencies": {n:version(n) for n in ("numpy","pandas","scipy","statsmodels","requests","websockets")}})
    info = get("exchangeInfo")
    write_json(directory / "exchange_info.json", info)
    eligible = {s["symbol"] for s in info["symbols"] if s["status"] == "TRADING" and s["contractType"] == "PERPETUAL" and s["quoteAsset"] == "USDT"}
    if not set(symbols(c)) <= eligible:
        raise RuntimeError("Frozen universe has an unavailable perpetual; no silent substitution")
    frames, manifest = {}, {}
    for s in symbols(c):
        rows, cursor = [], start
        while cursor < cutoff:
            page = get("klines", symbol=s, interval="1m", startTime=cursor, endTime=cutoff-1, limit=1000)
            if not page:
                raise RuntimeError(f"Missing historical page {s} at {cursor}")
            rows.extend(page)
            cursor = int(page[-1][0]) + 60000
        raw = directory / f"{s}_1m.json"
        write_json(raw, rows)
        index = np.array([int(r[0]) for r in rows])
        expected = np.arange(start, cutoff, 60000)
        if not np.array_equal(index, expected):
            raise RuntimeError(f"Missing, duplicate or out-of-order minute in {s}; no forward fill")
        prices = np.array([float(r[4]) for r in rows])
        if not np.isfinite(prices).all() or (prices <= 0).any():
            raise RuntimeError(f"Invalid prices: {s}")
        frames[s] = prices
        manifest[s] = dict(rows=len(rows), first_ms=int(index[0]), last_ms=int(index[-1]), sha256=digest(raw))
        print(s, len(rows), "complete closed minutes", flush=True)
    models = {}
    for y, x in c["pairs"]:
        name = f"{y}-{x}"
        models[name] = dict(y=y, x=x, **fit(frames[y], frames[x], c))
    accept = holm({n: m["pvalue"] for n,m in models.items()}, c["family_alpha"])
    for n,m in models.items():
        m["holm_pass"] = accept[n]
        m["enabled"] = bool(m["basic_gate"] and accept[n])
        m["status"] = "FORWARD_CANDIDATE_NOT_EDGE" if m["enabled"] else "FORMATION_REJECTED"
    write_json(directory / "manifest.json", manifest)
    write_json(directory / "models.json", dict(cutoff_ms=cutoff,
               expires_ms=cutoff+c["model_valid_hours"]*3600000, models=models,
               protocol_sha256=digest(directory / "protocol.json")))
    write_json(directory / "integrity.json", {f:digest(directory/f) for f in ("protocol.json","manifest.json","models.json")})
    write_json(ROOT / "latest_formation.json", {"path": str(directory)})
    print(json_dump(models), flush=True)
    return directory


def json_dump(value):
    import json
    return json.dumps(value, indent=2)


if __name__ == "__main__":
    prepare()
