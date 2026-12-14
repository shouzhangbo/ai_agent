from datetime import datetime

from app.services.assistant_policy import in_quiet_hours, within_daily_cap


def test_inside_quiet_hours():
    # 12:00 UTC -> 20:00 Asia/Shanghai
    now = datetime(2026, 12, 14, 12, 0, 0)
    assert in_quiet_hours(
        {"start": "19:00", "end": "22:00", "timezone": "Asia/Shanghai"}, now
    )


def test_outside_quiet_hours():
    # 02:00 UTC -> 10:00 Asia/Shanghai
    now = datetime(2026, 12, 14, 2, 0, 0)
    assert not in_quiet_hours(
        {"start": "19:00", "end": "22:00", "timezone": "Asia/Shanghai"}, now
    )


def test_wrap_around_quiet_hours():
    # 23:00 UTC -> 07:00 Asia/Shanghai (next day)
    now = datetime(2026, 12, 14, 23, 0, 0)
    assert in_quiet_hours(
        {"start": "22:00", "end": "08:00", "timezone": "Asia/Shanghai"}, now
    )


def test_no_quiet_hours():
    assert not in_quiet_hours(None, datetime(2026, 12, 14, 12, 0, 0))


def test_daily_cap():
    assert within_daily_cap(0, 5) is True
    assert within_daily_cap(4, 5) is True
    assert within_daily_cap(5, 5) is False
    assert within_daily_cap(0, 0) is False
