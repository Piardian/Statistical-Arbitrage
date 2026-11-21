"""Start one authorized 30-minute data capture at the planned Istanbul time."""
import argparse
from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
import re
import subprocess
from zoneinfo import ZoneInfo

import requests

ROOT=Path(__file__).resolve().parent
WORK=ROOT.parents[2]/"work"/"etf_alpaca_bridge"
BASE="http://127.0.0.1:8767"
TZ=ZoneInfo("Europe/Istanbul")


def time_allowed(current,day):
    if current.tzinfo is None:
        return False
    scheduled=datetime.combine(day,time(17,30),tzinfo=TZ)
    return day.weekday()<5 and timedelta(0)<=(current.astimezone(TZ)-scheduled)<=timedelta(minutes=5)


def health():
    response=requests.get(BASE+"/health",timeout=3)
    response.raise_for_status()
    if response.json().get("app")!="alpaca-paper-data-bridge":
        raise RuntimeError("UNEXPECTED_LOCAL_APP")


def execute(day,dry_run=False):
    current=datetime.now(TZ)
    plan=dict(scheduled_local=datetime.combine(day,time(17,30),tzinfo=TZ).isoformat(),timezone="Europe/Istanbul",duration_minutes=30,orders_enabled=False)
    if not dry_run and not time_allowed(current,day):
        return dict(ok=False,status="OUTSIDE_SCHEDULE_WINDOW_NO_START",**plan)
    if dry_run:
        try:
            health()
            state=requests.get(BASE+"/api/status",timeout=3).json()
            ready=bool(state.get("credentials_saved")) and state.get("orders_enabled") is False
            return dict(ok=ready,status="DRY_RUN_NO_START",local_server_ready=True,credentials_saved=bool(state.get("credentials_saved")),recording=bool(state.get("recording")),**plan)
        except Exception:
            return dict(ok=False,status="DRY_RUN_NO_START",local_server_ready=False,**plan)

    WORK.mkdir(parents=True,exist_ok=True)
    receipt=WORK/f"scheduled_capture_{day.isoformat()}.json"
    if receipt.exists():
        previous=json.loads(receipt.read_text(encoding="utf-8"))
        if previous.get("ok"):
            return dict(ok=True,status="ALREADY_STARTED_NO_DUPLICATE",**plan)
    lock=WORK/f"scheduled_capture_{day.isoformat()}.lock"
    try:
        fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError:
        return dict(ok=False,status="ANOTHER_START_IN_PROGRESS",**plan)
    os.close(fd)
    try:
        try:
            health()
        except requests.RequestException:
            subprocess.run(["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",str(ROOT/"start.ps1")],capture_output=True,text=True,timeout=45,check=True)
            health()
        state=requests.get(BASE+"/api/status",timeout=3).json()
        if state.get("orders_enabled") is not False or not state.get("credentials_saved"):
            raise RuntimeError("LOCAL_DATA_BRIDGE_NOT_READY")
        if state.get("recording"):
            result=dict(ok=True,status="ALREADY_RECORDING",**plan)
        else:
            # Check again after possible server startup; never start a delayed session.
            if not time_allowed(datetime.now(TZ),day):
                raise RuntimeError("START_WINDOW_EXPIRED")
            page=requests.get(BASE+"/",timeout=3)
            page.raise_for_status()
            match=re.search(r"const token='([^']+)'",page.text)
            if not match:
                raise RuntimeError("LOCAL_TOKEN_NOT_FOUND")
            response=requests.post(BASE+"/api/start",json={},headers={"Origin":BASE,"X-Local-Token":match.group(1)},timeout=5)
            response.raise_for_status()
            answer=response.json()
            if not answer.get("ok") and answer.get("error")!="ALREADY_RECORDING":
                raise RuntimeError("RECORDING_START_REJECTED")
            result=dict(ok=True,status="STARTED_DATA_CAPTURE",started_at_local=datetime.now(TZ).isoformat(),**plan)
        receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        return result
    except Exception as exc:
        # Never echo request headers, credentials or local token in failures.
        result=dict(ok=False,status="START_FAILED",error_type=type(exc).__name__,**plan)
        receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        return result
    finally:
        lock.unlink(missing_ok=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date",type=date.fromisoformat,required=True)
    parser.add_argument("--dry-run",action="store_true")
    args=parser.parse_args()
    result=execute(args.date,args.dry_run)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result["ok"] else 1)
