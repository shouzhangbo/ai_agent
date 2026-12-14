from datetime import datetime, time
from zoneinfo import ZoneInfo

DEFAULT_TZ = "Asia/Shanghai"


def _parse_hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def in_quiet_hours(
    quiet_hours: dict | None, now: datetime, default_tz: str = DEFAULT_TZ
) -> bool:
    if not isinstance(quiet_hours, dict):
        return False
    start = quiet_hours.get("start")
    end = quiet_hours.get("end")
    if not start or not end:
        return False
    try:
        tz = ZoneInfo(quiet_hours.get("timezone") or default_tz)
        local = (
            now.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
            if now.tzinfo is None
            else now.astimezone(tz)
        )
        start_t, end_t = _parse_hhmm(start), _parse_hhmm(end)
    except Exception:  # noqa: BLE001
        return False

    current = local.time()
    if start_t <= end_t:
        return start_t <= current < end_t
    # Wrap-around window, e.g. 22:00 -> 08:00.
    return current >= start_t or current < end_t


def within_daily_cap(sent_today: int, daily_cap: int) -> bool:
    return sent_today < max(0, int(daily_cap))
