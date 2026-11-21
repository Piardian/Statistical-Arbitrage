from datetime import date,datetime,timezone
from zoneinfo import ZoneInfo

import scheduled_capture as capture


def test_istanbul_open_time_and_no_early_or_late_start():
    day=date(2026,11,9)
    tz=ZoneInfo("Europe/Istanbul")
    assert capture.time_allowed(datetime(2026,11,9,17,30,tzinfo=tz),day)
    assert capture.time_allowed(datetime(2026,11,9,14,30,tzinfo=timezone.utc),day)
    assert not capture.time_allowed(datetime(2026,11,9,17,29,59,tzinfo=tz),day)
    assert not capture.time_allowed(datetime(2026,11,9,17,35,1,tzinfo=tz),day)
    assert not capture.time_allowed(datetime(2026,11,10,17,30,tzinfo=tz),day)
    assert not capture.time_allowed(datetime(2026,11,9,17,30),day)


def test_weekend_is_rejected():
    day=date(2026,11,8)
    assert not capture.time_allowed(datetime(2026,11,8,17,30,tzinfo=capture.TZ),day)


def test_no_network_or_recording_outside_schedule(monkeypatch):
    class Sunday(datetime):
        @classmethod
        def now(cls,tz=None):
            return datetime(2026,11,8,11,0,tzinfo=capture.TZ)
    monkeypatch.setattr(capture,"datetime",Sunday)
    def blocked(*args,**kwargs):
        raise AssertionError("Must not make a network request")
    monkeypatch.setattr(capture.requests,"get",blocked)
    monkeypatch.setattr(capture.requests,"post",blocked)
    result=capture.execute(date(2026,11,9))
    assert result["status"]=="OUTSIDE_SCHEDULE_WINDOW_NO_START"
    assert not result["ok"]
