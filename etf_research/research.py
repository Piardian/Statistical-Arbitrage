"""Daily ETF research. Public GET data only; no orders, accounts, or credentials."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import shutil

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_chart(payload, symbol, cfg):
    chart = payload["chart"]
    if chart.get("error") or len(chart.get("result") or []) != 1:
        raise ValueError(f"{symbol}: provider error")
    r = chart["result"][0]
    m = r["meta"]
    if m["symbol"] != symbol or m["currency"] != "USD" or m["instrumentType"] != "ETF":
        raise ValueError(f"{symbol}: instrument identity mismatch")
    if m["exchangeTimezoneName"] != "America/New_York":
        raise ValueError(f"{symbol}: exchange timezone not verified")
    if r.get("events", {}).get("splits"):
        raise ValueError(f"{symbol}: split handling requires separate validation")
    dates = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert("America/New_York").tz_localize(None).normalize()
    q = r["indicators"]["quote"][0]
    df = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close", "volume")}, index=dates)
    df.index.name = "date"
    if df.index.has_duplicates or not df.index.is_monotonic_increasing:
        raise ValueError(f"{symbol}: duplicate or unordered dates")
    if ((df.index < pd.Timestamp(cfg["start"])) | (df.index >= pd.Timestamp(cfg["end_exclusive"]))).any():
        raise ValueError(f"{symbol}: dates outside frozen request range")
    if (df.index >= pd.Timestamp(datetime.now(timezone.utc).date())).any():
        raise ValueError(f"{symbol}: incomplete or future daily bar")
    if df.isna().any().any() or not np.isfinite(df.to_numpy(dtype=float)).all():
        raise ValueError(f"{symbol}: missing/nonfinite OHLCV")
    if (df <= 0).any().any():
        raise ValueError(f"{symbol}: nonpositive OHLCV")
    if ((df.high < df[["open", "close", "low"]].max(axis=1)) | (df.low > df[["open", "close", "high"]].min(axis=1))).any():
        raise ValueError(f"{symbol}: inconsistent OHLC")
    if len(df) < 2000 or df.index.min() > pd.Timestamp("2018-01-08") or df.index.max() < pd.Timestamp("2026-11-04"):
        raise ValueError(f"{symbol}: insufficient requested coverage")
    df["dividend"] = 0.0
    for event in r.get("events", {}).get("dividends", {}).values():
        date = pd.Timestamp(event["date"], unit="s", tz="UTC").tz_convert("America/New_York").tz_localize(None).normalize()
        if date not in df.index:
            raise ValueError(f"{symbol}: distribution lacks corresponding session: {date}")
        amount = float(event["amount"])
        if not np.isfinite(amount) or amount <= 0:
            raise ValueError(f"{symbol}: invalid distribution")
        df.loc[date, "dividend"] += amount
    if (df.dividend > 0).sum() < 25:
        raise ValueError(f"{symbol}: distribution history unexpectedly sparse")
    df["total_return_index"] = ((df.close + df.dividend) / df.close.shift(1)).fillna(1).cumprod()
    return df


def features(y, x, lookback):
    # Historical normalization is causal; today's distribution enters only today's close signal.
    ratio = np.log(y.total_return_index / x.total_return_index)
    mean = ratio.shift(1).rolling(lookback).mean()
    std = ratio.shift(1).rolling(lookback).std(ddof=1)
    z = (ratio - mean) / std.where(std > 1e-12)
    return pd.DataFrame(dict(ratio=ratio, mean=mean, std=std, z=z))


def simulate(y, x, cfg, start, end, multiplier=1):
    f = features(y, x, cfg["lookback_sessions"])
    subset = y.index[(y.index >= start) & (y.index <= end)]
    position, pending = None, None
    trades, equity = [], []
    realized = 0.0
    gross = cfg["gross_usd_per_pair"]
    slip = cfg["slippage_bps_per_leg_execution"] / 10000 * multiplier
    commission = cfg["commission_bps_per_leg_execution"] / 10000 * multiplier

    def mark(pos, py, px):
        return pos["qy"] * (py - pos["entry_py"]) + pos["qx"] * (px - pos["entry_px"]) + pos["dividends"] - pos["borrow"] - pos["fees"]

    for seq, date in enumerate(subset):
        a, b, signal = y.loc[date], x.loc[date], f.loc[date]
        # Old position carries prior close -> today's open, including ex-date entitlement.
        if position:
            days = (date - position["last_date"]).days
            short_notional = abs(position["qx"] * position["last_px"]) if position["qx"] < 0 else abs(position["qy"] * position["last_py"])
            position["borrow"] += short_notional * cfg["short_borrow_annual"] * multiplier * days / 365
            position["dividends"] += position["qy"] * a.dividend + position["qx"] * b.dividend

        if pending and pending["kind"] == "exit":
            p = position
            ey = a.open * (1 - np.sign(p["qy"]) * slip)
            ex = b.open * (1 - np.sign(p["qx"]) * slip)
            p["fees"] += (abs(p["qy"] * ey) + abs(p["qx"] * ex)) * commission
            net = mark(p, ey, ex)
            price_pnl = p["qy"] * (a.open - p["raw_entry_y"]) + p["qx"] * (b.open - p["raw_entry_x"])
            cost_slip = abs(p["qy"] * (p["entry_py"] - p["raw_entry_y"])) + abs(p["qx"] * (p["entry_px"] - p["raw_entry_x"])) + abs(p["qy"] * (ey - a.open)) + abs(p["qx"] * (ex - b.open))
            trades.append(dict(signal_date=p["signal_date"], entry_date=p["entry_date"], exit_signal_date=pending["signal_date"], exit_date=str(date.date()), side_y=p["side"], qy=p["qy"], qx=p["qx"], entry_y=p["entry_py"], entry_x=p["entry_px"], exit_y=ey, exit_x=ex, entry_z=p["entry_z"], holding_sessions=seq-p["entry_seq"], reason=pending["reason"], raw_price_pnl=float(price_pnl), dividend_pnl=float(p["dividends"]), commission=float(p["fees"]), slippage=float(cost_slip), borrow=float(p["borrow"]), net_pnl=float(net)))
            realized += net
            position, pending = None, None
        elif pending and pending["kind"] == "entry":
            side = pending["side"]
            qy = side * gross / 2 / a.open
            qx = -side * gross / 2 / b.open
            py, px = a.open * (1 + side * slip), b.open * (1 - side * slip)
            position = dict(qy=qy, qx=qx, side=side, entry_py=py, entry_px=px, raw_entry_y=a.open, raw_entry_x=b.open, entry_seq=seq, entry_date=str(date.date()), signal_date=pending["signal_date"], entry_z=pending["entry_z"], mean=pending["mean"], std=pending["std"], fees=(abs(qy*py)+abs(qx*px))*commission, dividends=0.0, borrow=0.0)
            pending = None

        if position:
            z = (signal.ratio - position["mean"]) / position["std"]
            reason = None
            if abs(z) >= cfg["stop_z"]:
                reason = "spread_stop"
            elif abs(z) <= cfg["exit_z"] or position["side"] * z >= 0:
                reason = "spread_target"
            elif seq - position["entry_seq"] + 1 >= cfg["max_holding_sessions"]:
                reason = "time_exit"
            if reason:
                pending = dict(kind="exit", reason=reason, signal_date=str(date.date()))
            position.update(last_date=date, last_py=a.close, last_px=b.close)
        elif pd.notna(signal.z) and cfg["entry_z"] <= abs(signal.z) < cfg["stop_z"]:
            pending = dict(kind="entry", side=-1 if signal.z > 0 else 1, mean=float(signal["mean"]), std=float(signal["std"]), entry_z=float(signal.z), signal_date=str(date.date()))

        unrealized = mark(position, a.close, b.close) if position else 0.0
        equity.append(dict(date=str(date.date()), realized=realized, unrealized=unrealized, net_equity=realized+unrealized))

    pnl = [t["net_pnl"] for t in trades]
    curve = np.array([0.0] + [e["net_equity"] for e in equity])
    summary = dict(closed_trades=len(trades), wins=sum(v>1e-8 for v in pnl), losses=sum(v < -1e-8 for v in pnl), flat=sum(abs(v)<=1e-8 for v in pnl), realized_net_usd=float(sum(pnl)), unrealized_net_usd=float(equity[-1]["unrealized"] if equity else 0), max_drawdown_usd=float(np.max(np.maximum.accumulate(curve)-curve)), commission_usd=float(sum(t["commission"] for t in trades)), slippage_usd=float(sum(t["slippage"] for t in trades)), borrow_usd=float(sum(t["borrow"] for t in trades)), dividend_pnl_usd=float(sum(t["dividend_pnl"] for t in trades)), raw_price_pnl_usd=float(sum(t["raw_price_pnl"] for t in trades)), reasons=dict(Counter(t["reason"] for t in trades)), open_positions=int(position is not None), pending_signal=pending["kind"] if pending else None, gross_reference_usd=gross, capital_return_not_claimed=True)
    return summary, trades, equity


def fetch(cfg, run, source=None):
    frames, manifest = {}, []
    raw = run / "raw"
    raw.mkdir()
    params = dict(period1=int(pd.Timestamp(cfg["start"], tz="UTC").timestamp()), period2=int(pd.Timestamp(cfg["end_exclusive"], tz="UTC").timestamp()), interval="1d", events="div,splits")
    for symbol in cfg["symbols"]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        path = raw / f"{symbol}.json"
        if source:
            original = source / "raw" / f"{symbol}.json"
            record = next(m for m in json.loads((source / "manifest.json").read_text(encoding="utf-8")) if m["symbol"] == symbol)
            if sha(original) != record["sha256"] or record["status"] != 200:
                raise ValueError(f"{symbol}: cached raw data hash/status mismatch")
            shutil.copyfile(original, path)
            manifest.append(record)
            payload = json.loads(path.read_text(encoding="utf-8"))
        else:
            r = requests.get(url, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
            path.write_bytes(r.content)
            manifest.append(dict(symbol=symbol, url=r.url, retrieved_utc=datetime.now(timezone.utc).isoformat(), status=r.status_code, sha256=sha(path)))
            write_json(run / "manifest.json", manifest)
            r.raise_for_status()
            payload = r.json()
        write_json(run / "manifest.json", manifest)
        frame = parse_chart(payload, symbol, cfg)
        frame.to_csv(run / f"{symbol}_daily.csv")
        frames[symbol] = frame
    indexes = [df.index for df in frames.values()]
    if any(not indexes[0].equals(idx) for idx in indexes[1:]):
        raise ValueError("ETF session dates differ; do not silently intersect missing days")
    return frames


def report(run, cfg, result):
    rows = []
    for r in result["experiments"]:
        rows.append(f'<tr><td>{html.escape(r["pair"])}</td><td>{html.escape(r["period"])}</td><td>{r["cost_multiplier"]}×</td><td>{r["closed_trades"]}</td><td>{r["wins"]}/{r["losses"]}</td><td>{r["realized_net_usd"]:.2f}</td><td>{r["max_drawdown_usd"]:.2f}</td><td>{r["open_positions"]}</td></tr>')
    body = """<!doctype html><html lang="tr"><meta charset="utf-8"><title>Ücretsiz ETF araştırması</title><style>body{font:16px system-ui;background:#101a28;color:#e5edf7;max-width:1180px;margin:40px auto;padding:20px}h1{color:#71d5c1}table{border-collapse:collapse;width:100%;font-size:14px}td,th{padding:10px;border-bottom:1px solid #334155;text-align:right}td:first-child,th:first-child{text-align:left}a{color:#71d5c1}.note{padding:18px;background:#213249;border-radius:8px;line-height:1.6}</style><h1>Ücretsiz ETF araştırması — v1</h1><p>SPY · IVV · VOO | Günlük veri | Emir bağlantısı yok</p><p class="note">Varsayımsal sonuçlar; gerçek işlem veya kanıtlanmış edge değildir. Her satır ayrı 10.000 USD brüt pozisyon modelidir. Üç çift aynı ürünleri paylaştığı için satırlar bir portföy olarak toplanmaz. Maliyetler varsayımdır; bid/ask, gerçek dolum, ödünç erişimi, vergi ve faiz doğrulanmamıştır. Açık pozisyonlar gerçekleşmiş kazanca eklenmez.</p><table><thead><tr><th>Çift</th><th>Dönem</th><th>Maliyet</th><th>Kapanış</th><th>Kazanç/Zarar adet</th><th>Net USD</th><th>Maks. düşüş USD*</th><th>Açık</th></tr></thead><tbody>""" + "".join(rows) + "</tbody></table><p>* Günlük kapanış değerlemeleriyle; gün içi risk ve gelecekteki çıkış giderleri dahil değildir.</p><p><a href='summary.json'>Tam sonuç</a> · <a href='experiments.csv'>Özet CSV</a> · <a href='trades.csv'>İşlem günlüğü</a> · <a href='monthly.csv'>Aylık kapanış sayacı</a> · <a href='data_quality.json'>Veri kontrolleri</a> · <a href='manifest.json'>Kaynak ve hash</a> · <a href='protocol.json'>Sabit kurallar</a></p></html>"
    (run / "RAPOR.html").write_text(body, encoding="utf-8")
    # Stable entry point; relative data links resolve to this immutable run.
    base = html.escape(run.relative_to(ROOT).as_posix() + "/", quote=True)
    (ROOT / "RAPOR.html").write_text(body.replace('<meta charset="utf-8">', f'<meta charset="utf-8"><base href="{base}">'), encoding="utf-8")


def run_research(source=None):
    cfg_path = source / "protocol.json" if source else ROOT / "protocol.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    if cfg["research_only"] is not True or cfg["promotion_to_live"] is not False:
        raise ValueError("Research-only guard")
    run = ROOT / "runs" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run.mkdir(parents=True)
    for name in ("protocol.json", "research.py", "KURALLAR.md"):
        shutil.copyfile(cfg_path if name == "protocol.json" else ROOT / name, run / name)
    lock = {name: sha(run / name) for name in ("protocol.json", "research.py", "KURALLAR.md")}
    write_json(run / "frozen_hashes.json", lock)
    if source:
        write_json(run / "replay_origin.json", dict(source_run=str(source), source_frozen_hashes=json.loads((source / "frozen_hashes.json").read_text(encoding="utf-8"))))
    try:
        frames = fetch(cfg, run, source)
        quality = dict(status="DAILY_RESEARCH_ONLY", full_calendar_verified=False, issuer_distributions_reconciled=False, independent_prices_verified=False, bid_ask_verified=False, source_is_point_in_time_archive=False, symbols={s:dict(rows=len(d), first=str(d.index.min().date()), last=str(d.index.max().date()), distribution_events=int((d.dividend>0).sum()), missing_values=int(d.isna().sum().sum())) for s,d in frames.items()})
        write_json(run / "data_quality.json", quality)
        experiments, all_trades, all_equity = [], [], []
        for y, x in cfg["pairs"]:
            for period, (start, end) in cfg["periods"].items():
                for multiplier in cfg["cost_multipliers"]:
                    metadata = dict(pair=f"{y}-{x}", period=period, cost_multiplier=multiplier)
                    summary, trades, equity = simulate(frames[y], frames[x], cfg, start, end, multiplier)
                    experiments.append(dict(**metadata, **summary))
                    all_trades.extend(dict(**metadata, **t) for t in trades)
                    all_equity.extend(dict(**metadata, **e) for e in equity)
        result = dict(status="COMPLETED_EXPLORATORY_NOT_EDGE_PROOF", generated_utc=datetime.now(timezone.utc).isoformat(), frozen_hashes=lock, experiments=experiments)
        write_json(run / "summary.json", result)
        pd.DataFrame(experiments).to_csv(run / "experiments.csv", index=False)
        td = pd.DataFrame(all_trades)
        td.to_csv(run / "trades.csv", index=False)
        pd.DataFrame(all_equity).to_csv(run / "equity.csv", index=False)
        if not td.empty:
            td["exit_month"] = td.exit_date.str[:7]
            td["wins"] = (td.net_pnl > 1e-8).astype(int)
            td["losses"] = (td.net_pnl < -1e-8).astype(int)
            for reason in ("spread_target", "spread_stop", "time_exit"):
                td[reason] = (td.reason == reason).astype(int)
            monthly = td.groupby(["pair", "period", "cost_multiplier", "exit_month"]).agg(closed_trades=("net_pnl", "size"), net_pnl=("net_pnl", "sum"), wins=("wins", "sum"), losses=("losses", "sum"), target=("spread_target", "sum"), stop=("spread_stop", "sum"), time_exit=("time_exit", "sum"))
            monthly.to_csv(run / "monthly.csv")
        else:
            pd.DataFrame(columns=["pair", "period", "cost_multiplier", "exit_month", "closed_trades", "net_pnl", "wins", "losses", "target", "stop", "time_exit"]).to_csv(run / "monthly.csv", index=False)
        report(run, cfg, result)
        write_json(ROOT / "latest.json", dict(run=str(run), status=result["status"]))
        print(json.dumps(dict(run=str(run), status=result["status"], experiments=len(experiments)), ensure_ascii=False))
    except Exception as exc:
        write_json(run / "BLOCKED.json", dict(status="DATA_OR_EXECUTION_BLOCKED_NO_PNL", error=str(exc), kind=type(exc).__name__))
        print(json.dumps(dict(run=str(run), status="DATA_OR_EXECUTION_BLOCKED_NO_PNL", error=str(exc)), ensure_ascii=False))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run", type=Path, help="Replay saved raw data offline after SHA-256 verification")
    args = parser.parse_args()
    run_research(args.from_run)
