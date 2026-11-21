"""Public data only: no credentials, account endpoints, or order submission."""
from pathlib import Path
import hashlib
import json
import time
import requests

ROOT = Path(__file__).resolve().parent
REST = "https://fapi.binance.com"


def config():
    c = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    if c["live_orders"] is not False:
        raise ValueError("Research package cannot enable live orders")
    return c


def symbols(c):
    return sorted({s for pair in c["pairs"] for s in pair})


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def get(endpoint, **params):
    if endpoint not in {"time", "exchangeInfo", "depth", "klines", "fundingRate"}:
        raise ValueError("Only allowlisted public GET endpoints are permitted")
    for attempt in range(4):
        r = requests.get(f"{REST}/fapi/v1/{endpoint}", params=params, headers={"Cache-Control":"no-cache"}, timeout=20)
        if r.status_code in (418, 429):
            raise RuntimeError(f"Exchange rate limit {r.status_code}; stop instead of retry storm")
        if r.status_code >= 500 and attempt < 3:
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
        result = r.json()
        if isinstance(result, dict) and "code" in result and result["code"] < 0:
            raise RuntimeError(str(result))
        return result
    raise RuntimeError("Public REST exhausted retries")
