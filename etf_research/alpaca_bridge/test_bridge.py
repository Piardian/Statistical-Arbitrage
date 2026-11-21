from datetime import datetime, timedelta, timezone
import json

from fastapi.testclient import TestClient
import pytest
import requests

import bridge
from bridge import Recorder, create_app, quote_view

KEY="PK"+"X"*24
SECRET="Y"*40
TOKEN="test-local-token"
HEADERS={"Origin":"http://127.0.0.1:8767","X-Local-Token":TOKEN}


class Vault:
    def __init__(self,saved=True):
        self.value=dict(key=KEY,secret=SECRET) if saved else None
    def load(self):
        return self.value
    def save(self,key,secret):
        if not all(isinstance(v,str) and len(v)>=16 for v in (key,secret)):
            raise ValueError("bad input")
        self.value=dict(key=key,secret=secret)


class HTTP:
    def __init__(self,code=200,payload=None):
        self.calls=[]
        self.code=code
        self.payload=payload
    def get(self,url,**kwargs):
        self.calls.append((url,kwargs))
        parent=self
        class Response:
            status_code=parent.code
            def json(self):
                if parent.payload is not None:
                    return parent.payload
                q=dict(bp=100.,ap=100.01,bs=2,**{"as":3},bx="V",ax="V",t=bridge.now().isoformat(),c=[SECRET],account_private="must-not-be-saved")
                return dict(quotes={symbol:q for symbol in bridge.SYMBOLS},account_private="must-not-be-saved")
        return Response()


def client(tmp_path,saved=True,http=None):
    rec=Recorder(Vault(saved),http or HTTP(),tmp_path)
    app=create_app(rec,TOKEN)
    return TestClient(app,base_url="http://127.0.0.1:8767"),rec


def test_data_request_is_pinned_to_free_iex_and_never_follows_redirects(tmp_path):
    http=HTTP()
    c,rec=client(tmp_path,http=http)
    out=c.post("/api/sample",headers=HEADERS,json={}).json()
    assert out["ok"]
    assert len(http.calls)==1
    url,args=http.calls[0]
    assert url=="https://data.alpaca.markets/v2/stocks/quotes/latest"
    assert args["params"]=={"symbols":",".join(bridge.SYMBOLS),"feed":"iex"}
    assert args["allow_redirects"] is False
    assert args["headers"]["APCA-API-SECRET-KEY"]==SECRET
    # These keys are necessary only in the outgoing authorized request.
    archive="".join(p.read_text(encoding="utf-8") for p in (tmp_path/"records").iterdir())
    assert KEY not in archive and SECRET not in archive
    assert "must-not-be-saved" not in archive
    status=c.get("/api/status").text
    assert KEY not in status and SECRET not in status
    assert c.post("/api/orders",headers=HEADERS,json={}).status_code==404


def test_missing_credentials_do_not_send_network_request(tmp_path):
    http=HTTP()
    c,rec=client(tmp_path,saved=False,http=http)
    assert c.post("/api/sample",headers=HEADERS,json={}).json()["error"]=="NEEDS_KEYS"
    assert http.calls==[]
    assert c.post("/api/start",headers=HEADERS,json={}).json()["error"]=="NEEDS_KEYS"


@pytest.mark.parametrize("code,label",[(401,"AUTH_FAILED"),(403,"IEX_ACCESS_DENIED"),(429,"RATE_LIMIT_STOPPED"),(302,"DATA_HTTP_ERROR")])
def test_access_failure_stops_without_retry_or_secret_echo(tmp_path,code,label):
    http=HTTP(code=code)
    c,rec=client(tmp_path,http=http)
    response=c.post("/api/sample",headers=HEADERS,json={})
    assert response.json()["error"]==label
    assert len(http.calls)==1 and rec.stop_event.is_set()
    assert SECRET not in response.text and KEY not in response.text


def test_network_error_does_not_return_credentials(tmp_path):
    class Broken:
        def get(self,*args,**kwargs):
            raise requests.ConnectionError(SECRET)
    c,rec=client(tmp_path,http=Broken())
    response=c.post("/api/sample",headers=HEADERS,json={})
    assert response.json()["error"]=="NETWORK_ERROR"
    assert SECRET not in response.text


def test_configuration_has_origin_token_and_no_secret_response(tmp_path):
    c,rec=client(tmp_path,saved=False)
    payload=dict(key=KEY,secret=SECRET)
    assert c.post("/api/configure",json=payload).status_code==403
    wrong=dict(HEADERS,Origin="https://other.example")
    assert c.post("/api/configure",headers=wrong,json=payload).status_code==403
    response=c.post("/api/configure",headers=HEADERS,json=payload)
    assert response.json()["ok"]
    assert SECRET not in response.text and KEY not in response.text
    assert SECRET not in c.get("/").text
    invalid=c.post("/api/configure",headers=HEADERS,json=dict(key=SECRET,secret=None))
    assert invalid.status_code==400 and SECRET not in invalid.text
    assert c.get("/api/status").json()["credentials_saved"]


def test_quote_age_is_recomputed_when_no_new_sample_arrives(tmp_path,monkeypatch):
    t=datetime(2026,11,9,15,0,tzinfo=timezone.utc)
    monkeypatch.setattr(bridge,"now",lambda:t)
    c,rec=client(tmp_path)
    assert c.post("/api/sample",headers=HEADERS,json={}).json()["ok"]
    assert c.get("/api/status").json()["quote_pair_synchronized"]
    monkeypatch.setattr(bridge,"now",lambda:t+timedelta(seconds=10))
    s=c.get("/api/status").json()
    assert not s["quote_pair_synchronized"]
    assert all(not q["fresh"] and q["age_seconds"]==10 for q in s["quotes"])
    assert s["iiv_verified"] is False and s["orders_enabled"] is False
    assert s["realized_pnl"] is None


@pytest.mark.parametrize("change",[{"ap":float("inf")},{"t":"2026-11-09T15:00:00"},{"bs":0},{"bp":101,"ap":100}])
def test_invalid_quote_is_not_promoted(change):
    t=datetime(2026,11,9,15,0,tzinfo=timezone.utc)
    q=dict(bp=100,ap=100.01,bs=2,**{"as":1},t=t.isoformat())
    q.update(change)
    assert not quote_view("SPY",q,t)["valid_quote"]


def test_bounded_recorder_stops_on_auth_failure(tmp_path):
    rec=Recorder(Vault(),HTTP(code=401),tmp_path)
    assert rec.start()["ok"]
    rec.thread.join(timeout=2)
    assert not rec.thread.is_alive()
    assert not rec.status()["recording"]


def test_modern_size_is_shares_and_never_multiplied_by_100():
    t=datetime(2026,11,9,15,0,tzinfo=timezone.utc)
    raw=dict(bp=100,ap=100.01,bs=40,**{"as":80},t=t.isoformat())
    q=quote_view('SPY',raw,t)
    assert q['size_units']=='shares' and q['size_units_verified']
    assert q['bid_size_shares']==40 and q['ask_size_shares']==80
    assert q['routing_verified'] is False and q['actionable'] is False


def test_legacy_size_cannot_be_guessed_as_shares():
    t=datetime(2025,10,31,15,0,tzinfo=timezone.utc)
    raw=dict(bp=100,ap=100.01,bs=2,**{"as":3},t=t.isoformat())
    q=quote_view('SPY',raw,t)
    assert q['size_units']=='legacy_round_lots_not_converted'
    assert q['bid_size_shares'] is None and not q['size_units_verified']


def test_fractional_quote_size_is_rejected():
    t=datetime(2026,11,9,15,0,tzinfo=timezone.utc)
    raw=dict(bp=100,ap=100.01,bs=1.5,**{"as":3},t=t.isoformat())
    assert not quote_view('SPY',raw,t)['valid_quote']
