"""Free issuer-NAV feasibility study. No historical PnL and no order interface."""
import argparse
from datetime import datetime, timezone
import hashlib
import html
import io
import json
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent
SOURCES = {
    "ivv_fund.xls": "https://www.blackrock.com/varnish-api/blk-one01-product-data/product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&appSubType=ISHARES&targetSite=us-ishares&locale=en_US&portfolioId=239726&component=fundDownload&userType=individual",
    "spy_nav.xlsx": "https://www.ssga.com/library-content/products/fund-data/etfs/us/navhist-us-en-spy.xlsx",
    "spy_pd.xlsx": "https://www.ssga.com/library-content/products/fund-data/etfs/us/pdhist-us-en-spy.xlsx",
}


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def xlsx_rows(blob):
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            strings = ["".join(e.itertext()) for e in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("s:si", ns)]
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        if len(wb.findall("s:sheets/s:sheet", ns)) != 1:
            raise ValueError("Expected one issuer worksheet; review changed schema")
        out = []
        for row in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).findall("s:sheetData/s:row", ns):
            values = {}
            for cell in row.findall("s:c", ns):
                col = re.match(r"[A-Z]+", cell.attrib["r"]).group()
                value = cell.findtext("s:v", default="", namespaces=ns)
                if cell.get("t") == "s" and value:
                    value = strings[int(value)]
                elif cell.get("t") == "inlineStr":
                    value = "".join(cell.find("s:is", ns).itertext())
                values[col] = value
            out.append(values)
    return out


def parse_spy(blob, column_name):
    rows = xlsx_rows(blob)
    if not any(r.get("A") == "Ticker Symbol:" and r.get("B") == "SPY" for r in rows):
        raise ValueError("SPY workbook identity not verified")
    if not any(r.get("A") == "Date" and r.get("B") == column_name for r in rows):
        raise ValueError("SPY workbook header changed")
    records = []
    for row in rows:
        if re.fullmatch(r"\d{2}-[A-Za-z]{3}-\d{4}", row.get("A", "")):
            records.append((pd.to_datetime(row["A"], format="%d-%b-%Y"), float(row["B"])))
    frame = pd.DataFrame(records, columns=["date", "value"]).set_index("date").sort_index()
    if frame.empty or frame.index.has_duplicates or not np.isfinite(frame.value).all():
        raise ValueError("Invalid/duplicate SPY observations")
    if column_name == "NAV" and (frame.value <= 0).any():
        raise ValueError("Nonpositive NAV")
    return frame.value


def parse_ivv(blob):
    ns = {"s": "urn:schemas-microsoft-com:office:spreadsheet"}
    text, repairs = re.subn(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9A-Fa-f]+;)", "&amp;", blob.decode("utf-8-sig"))
    workbook = ET.fromstring(text)
    sheets = {}
    for sheet in workbook.findall("s:Worksheet", ns):
        rows = []
        for row in sheet.findall("s:Table/s:Row", ns):
            values = []
            for cell in row.findall("s:Cell", ns):
                index = int(cell.get(f'{{{ns["s"]}}}Index', len(values)+1))
                while len(values) < index-1:
                    values.append("")
                values.append(cell.findtext("s:Data", default="", namespaces=ns))
            rows.append(values)
        sheets[sheet.get(f'{{{ns["s"]}}}Name')] = rows
    if not any("iShares Core S&P 500 ETF" in row for row in sheets.get("Holdings", [])):
        raise ValueError("IVV workbook identity not verified")
    history = sheets["Historical"]
    if history[0][:2] != ["As Of", "NAV per Share"]:
        raise ValueError("IVV NAV schema changed")
    nav = pd.Series({pd.to_datetime(r[0], format="%b %d, %Y"): float(r[1].replace(",", "")) for r in history[1:] if r and r[0]}, name="nav").sort_index()
    if len(nav) != len(history)-1 or not np.isfinite(nav).all() or (nav <= 0).any():
        raise ValueError("IVV invalid/duplicate NAV history")
    rows = sheets["Distributions"]
    if rows[0][:4] != ["Record Date", "Ex-Date", "Payable Date", "Total Distribution"]:
        raise ValueError("IVV distribution schema changed")
    distributions = []
    for row in rows[1:]:
        if not row or not row[1]:
            continue
        distributions.append(dict(date=pd.to_datetime(row[1], format="%b %d, %Y"), amount=float(row[3].replace(",", ""))))
    d = pd.DataFrame(distributions).groupby("date").amount.sum().sort_index()
    return nav, d, repairs


def archived_prices(source, symbol):
    record = next(r for r in json.loads((source/"manifest.json").read_text(encoding="utf-8")) if r["symbol"] == symbol)
    path = source/"raw"/f"{symbol}.json"
    if sha(path) != record["sha256"]:
        raise ValueError("Archived Yahoo raw hash mismatch")
    r = json.loads(path.read_text(encoding="utf-8"))["chart"]["result"][0]
    if r["meta"]["symbol"] != symbol or r["meta"]["currency"] != "USD":
        raise ValueError("Archived price identity mismatch")
    if r.get("events", {}).get("splits"):
        raise ValueError("Split-adjusted price/NAV units need separate verification")
    dates = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert("America/New_York").tz_localize(None).normalize()
    close = pd.Series(r["indicators"]["quote"][0]["close"], index=dates, name="close")
    if close.index.has_duplicates or close.isna().any() or (close <= 0).any():
        raise ValueError("Invalid archived prices")
    dividends = pd.Series(0.0, index=dates)
    for d in r.get("events", {}).get("dividends", {}).values():
        date = pd.Timestamp(d["date"], unit="s", tz="UTC").tz_convert("America/New_York").tz_localize(None).normalize()
        dividends.loc[date] += d["amount"]
    return close, dividends, record


def estimate_cost(cfg, multiplier):
    gross = cfg["gross_reference_usd"]
    execution = gross * 2 * (cfg["commission_bps_each_execution"] + cfg["adverse_execution_bps_each_execution"]) / 10000 * multiplier
    borrow = gross/2 * cfg["short_borrow_annual"] * cfg["illustrative_holding_calendar_days"] / 365 * multiplier
    return execution + borrow


def evaluate_frame(data, cfg, multiplier):
    if data.index.has_duplicates or data.isna().any().any() or not np.isfinite(data.to_numpy()).all() or (data <= 0).any().any():
        raise ValueError("Invalid NAV/price observations")
    out = data.copy()
    out["spy_premium_bps"] = (out.spy_close/out.spy_nav-1)*10000
    out["ivv_premium_bps"] = (out.ivv_close/out.ivv_nav-1)*10000
    fair_spy = out.spy_nav/out.spy_close
    fair_ivv = out.ivv_nav/out.ivv_close
    out["illustrative_long"] = np.where(fair_spy > fair_ivv, "SPY", "IVV")
    out["illustrative_short"] = np.where(fair_spy > fair_ivv, "IVV", "SPY")
    out["conditional_gross_convergence_usd"] = cfg["gross_reference_usd"]/2 * abs(fair_spy-fair_ivv)
    out["assumed_cost_usd"] = estimate_cost(cfg, multiplier)
    out["conditional_net_convergence_usd"] = out.conditional_gross_convergence_usd-out.assumed_cost_usd
    out["valuation_candidate_only"] = out.conditional_net_convergence_usd >= cfg["minimum_illustrative_net_usd"]
    out["actionable"] = False
    out["executed"] = False
    out["blocking_reasons"] = "NAV_PUBLICATION_TIME_UNKNOWN;NO_SYNCHRONIZED_EXECUTABLE_QUOTES;BORROW_UNVERIFIED;NO_FIXED_CONVERGENCE_DATE"
    return out


def run(source, cached=None):
    cfg = json.loads((ROOT/"protocol.json").read_text(encoding="utf-8"))
    if cfg["orders_enabled"] or not cfg["research_only"]:
        raise ValueError("Research-only guard")
    run_dir = ROOT/"runs"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    (run_dir/"raw").mkdir(parents=True)
    for name in ("protocol.json", "MODEL.md", "evaluate.py"):
        shutil.copyfile(ROOT/name, run_dir/name)
    write_json(run_dir/"frozen_hashes.json", {name:sha(run_dir/name) for name in ("protocol.json", "MODEL.md", "evaluate.py")})
    manifest = []
    try:
        for name, url in SOURCES.items():
            path = run_dir/"raw"/name
            if cached:
                record = next(m for m in json.loads((cached/"manifest.json").read_text(encoding="utf-8")) if m["file"] == name)
                if sha(cached/"raw"/name) != record["sha256"] or record["status"] != 200:
                    raise ValueError("Issuer cached hash/status mismatch")
                shutil.copyfile(cached/"raw"/name, path)
            else:
                r = requests.get(url, timeout=25)
                path.write_bytes(r.content)
                record = dict(file=name, url=r.url, status=r.status_code, retrieved_utc=datetime.now(timezone.utc).isoformat(), sha256=sha(path))
                manifest.append(record)
                write_json(run_dir/"manifest.json", manifest)
                r.raise_for_status()
            if not manifest or manifest[-1]["file"] != name:
                manifest.append(record)
            write_json(run_dir/"manifest.json", manifest)

        ivv_nav, official_div, repairs = parse_ivv((run_dir/"raw"/"ivv_fund.xls").read_bytes())
        spy_nav = parse_spy((run_dir/"raw"/"spy_nav.xlsx").read_bytes(), "NAV")
        spy_pd = parse_spy((run_dir/"raw"/"spy_pd.xlsx").read_bytes(), "Premium/Discount")
        spy_close, _, sr = archived_prices(source, "SPY")
        ivv_close, yahoo_div, ir = archived_prices(source, "IVV")
        write_json(run_dir/"price_origin.json", dict(source_run=str(source), records=[sr,ir]))
        start, end = pd.Timestamp(cfg["start"]), pd.Timestamp(cfg["end_exclusive"])
        data = pd.concat(dict(spy_close=spy_close, spy_nav=spy_nav, ivv_close=ivv_close, ivv_nav=ivv_nav), axis=1, sort=True)
        data = data.loc[(data.index>=start)&(data.index<end)]
        data.index.name = "date"
        missing = data[data.isna().any(axis=1)]
        missing.to_csv(run_dir/"unmatched_dates.csv")
        joined = data.dropna()
        if len(joined) < 1000 or not np.isfinite(joined.to_numpy()).all() or (joined <= 0).any().any():
            raise ValueError("Insufficient or invalid matched NAV/price history")
        if (joined.index >= pd.Timestamp(datetime.now(timezone.utc).date())).any():
            raise ValueError("Future/incomplete valuation date")
        joined.to_csv(run_dir/"matched_nav_prices.csv")
        div = pd.concat(dict(issuer=official_div, yahoo=yahoo_div[yahoo_div!=0]), axis=1).fillna(0)
        div = div.loc[(div.index>=start)&(div.index<end)]
        div["difference"] = div.issuer-div.yahoo
        div["matches_at_yahoo_3_decimal_precision"] = (div.issuer.round(3)-div.yahoo).abs()<1e-10
        div.index.name="date"
        div.to_csv(run_dir/"ivv_distribution_reconciliation.csv")
        pd_compare = pd.concat(dict(yahoo_close_implied_percent=(spy_close/spy_nav-1)*100, issuer_published_pd=spy_pd), axis=1).dropna()
        pd_compare = pd_compare.loc[(pd_compare.index>=start)&(pd_compare.index<end)]
        pd_compare["difference_bps_if_issuer_unit_percent"] = (pd_compare.yahoo_close_implied_percent-pd_compare.issuer_published_pd)*100
        pd_compare.to_csv(run_dir/"spy_price_definition_check.csv", index_label="date")
        quality = dict(ivv_xml_ampersand_repairs=repairs, matched_rows=len(joined), first_date=str(joined.index.min().date()), last_date=str(joined.index.max().date()), unmatched_dates=len(missing), nav_only_dates_without_market_price=int(missing[["spy_close","ivv_close"]].isna().all(axis=1).sum()), market_price_dates_missing_a_nav=int(missing[["spy_close","ivv_close"]].notna().any(axis=1).sum()), ivv_distribution_dates_checked=len(div), ivv_distribution_differences_above_0_00001_usd=int((div.difference.abs()>0.00001).sum()), ivv_distribution_mismatches_at_yahoo_precision=int((~div.matches_at_yahoo_3_decimal_precision).sum()), ivv_distribution_max_abs_difference_usd=float(div.difference.abs().max()), spy_official_pd_latest=str(spy_pd.index.max().date()), spy_nav_latest=str(spy_nav.index.max().date()), spy_pd_comparison_unit="percent_assumption_for_diagnostic_only_not_model_input", spy_pd_vs_yahoo_median_abs_difference_bps=float(pd_compare.difference_bps_if_issuer_unit_percent.abs().median()) if len(pd_compare) else None, synchronized_quotes_verified=False, publication_times_verified=False, point_in_time_archive_verified=False)
        write_json(run_dir/"data_quality.json", quality)
        summaries=[]
        for multiplier in cfg["cost_multipliers"]:
            out = evaluate_frame(joined, cfg, multiplier)
            out.to_csv(run_dir/f"valuation_cost_{multiplier}x.csv")
            counts = out.groupby(out.index.year).agg(valuation_days=("valuation_candidate_only","size"), candidate_days=("valuation_candidate_only","sum"))
            counts.to_csv(run_dir/f"annual_candidate_counts_{multiplier}x.csv", index_label="year")
            last = out.iloc[-1]
            summaries.append(dict(cost_multiplier=multiplier, assumed_round_trip_and_borrow_usd=estimate_cost(cfg,multiplier), required_gross_usd=estimate_cost(cfg,multiplier)+cfg["minimum_illustrative_net_usd"], valuation_days=len(out), candidate_days=int(out.valuation_candidate_only.sum()), executable_signals=0, executed_trades=0, realized_pnl=None, latest=dict(date=str(out.index[-1].date()), spy_premium_bps=float(last.spy_premium_bps), ivv_premium_bps=float(last.ivv_premium_bps), conditional_gross_usd=float(last.conditional_gross_convergence_usd), conditional_net_usd=float(last.conditional_net_convergence_usd), valuation_candidate_only=bool(last.valuation_candidate_only), actionable=False)))
        result=dict(status="VALUATION_DIAGNOSTIC_ONLY_EXECUTION_BLOCKED", source_price_run=str(source), quality=quality, scenarios=summaries, economic_anchor="issuer NAV", convergence_mechanism="ETF authorized participant creation/redemption; no guaranteed deadline and no verified direct access", old_strategy_modified=False, live_orders_enabled=False)
        write_json(run_dir/"summary.json", result)
        write_report(run_dir,result)
        write_json(ROOT/"latest.json",dict(run=str(run_dir),status=result["status"]))
        print(json.dumps(result,ensure_ascii=False,indent=2))
        print(str(run_dir))
    except Exception as exc:
        write_json(run_dir/"BLOCKED.json",dict(status="DATA_BLOCKED_NO_PNL",error=str(exc)))
        raise


def write_report(run_dir, result):
    q=result["quality"]
    rows="".join(f'<tr><td>{s["cost_multiplier"]}×</td><td>{s["required_gross_usd"]:.2f} USD</td><td>{s["candidate_days"]}</td><td>0</td><td>Hesaplanmadı</td></tr>' for s in result["scenarios"])
    latest=result["scenarios"][0]["latest"]
    body=f'''<!doctype html><html lang="tr"><meta charset="utf-8"><title>NAV ekonomik fizibilitesi</title><style>body{{font:17px system-ui;background:#101a28;color:#edf3fa;max-width:1050px;margin:35px auto;padding:20px;line-height:1.65}}h1,a{{color:#72dcc4}}table{{border-collapse:collapse;width:100%}}td,th{{padding:12px;border-bottom:1px solid #475569;text-align:left}}.note{{background:#23364c;padding:20px;border-radius:10px}}</style><h1>SPY–IVV: farkın ekonomik karşılığı</h1><p class="note">Durum: Değerleme araştırması tamamlandı, işlem uygulanabilirliği doğrulanmadı. NAV'nin yayın anı, aynı anda işlem yapılabilir kotasyonlar ve ödünç erişimi eksik. Hiçbir satır emir veya gerçekleşmiş kazanç değildir.</p><p>Ortak tarih aralığı: {q["first_date"]} – {q["last_date"]}; {q["matched_rows"]} gün. Eşleştirilmeyen tarih: {q["unmatched_dates"]} (yalnız NAV içeren {q["nav_only_dates_without_market_price"]}, fiyat olup NAV eksik {q["market_price_dates_missing_a_nav"]}). IVV dağıtım karşılaştırması: {q["ivv_distribution_dates_checked"]} tarih, Yahoo'nun üç ondalık hassasiyetinde {q["ivv_distribution_mismatches_at_yahoo_precision"]} uyuşmazlık. Daha yüksek hassasiyette yuvarlama farkları saklanmıştır.</p><p>Son ortak gün {latest["date"]}: SPY primi {latest["spy_premium_bps"]:.3f} bp, IVV primi {latest["ivv_premium_bps"]:.3f} bp. 10.000 USD brüt pozisyon için her iki fiyat kendi NAV'sine giderse şartlı brüt fark {latest["conditional_gross_usd"]:.2f} USD. Bu bir beklenen getiri veya gerçekleşmiş PnL değildir.</p><table><tr><th>Maliyet</th><th>Gerekli şartlı brüt fark*</th><th>Tarihsel inceleme günü**</th><th>İşlem yapılabilir sinyal</th><th>Net PnL</th></tr>{rows}</table><p>* Yaklaşık işlem/ödünç maliyeti + 2 USD tampon. ** Ardışık günler tek olay olabilir; işlem sayısı değildir. Sıralar aynı geçmişin farklı maliyet senaryolarıdır, toplanmaz.</p><p>ETF yaratma/geri verme mekanizması değer ilişkisini destekleyebilir; bizim NAV'den işlem hakkımız veya kesin yakınsama tarihi yok. Gün sonu NAV'si ile gün sonu fiyatı sonradan birleştirmek geçmişte aynı fiyattan işlem yapılabildiğini kanıtlamaz.</p><p><a href="summary.json">Tam sonuç</a> · <a href="data_quality.json">Veri kalitesi</a> · <a href="valuation_cost_1x.csv">Tüm günlük değerlemeler</a> · <a href="annual_candidate_counts_1x.csv">Yıllık inceleme sayacı</a> · <a href="ivv_distribution_reconciliation.csv">Dağıtım karşılaştırması</a> · <a href="spy_price_definition_check.csv">Fiyat tanımı kontrolü</a> · <a href="unmatched_dates.csv">Eksik eşleşmeler</a> · <a href="manifest.json">Kaynaklar ve hash</a> · <a href="MODEL.md">Ekonomik model</a></p></html>'''
    (run_dir/"RAPOR.html").write_text(body,encoding="utf-8")
    base=html.escape(run_dir.relative_to(ROOT).as_posix()+"/",quote=True)
    (ROOT/"RAPOR.html").write_text(body.replace('<meta charset="utf-8">',f'<meta charset="utf-8"><base href="{base}">'),encoding="utf-8")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--price-run",type=Path)
    p.add_argument("--issuer-cache",type=Path,help="Replay issuer files from saved run without network")
    a=p.parse_args()
    source=a.price_run or Path(json.loads((ROOT.parent/"latest.json").read_text(encoding="utf-8"))["run"])
    run(source,a.issuer_cache)
