from datetime import datetime, time
from zoneinfo import ZoneInfo


MEXICO_CITY = ZoneInfo("America/Mexico_City")


def now_mexico_city() -> datetime:
    return datetime.now(MEXICO_CITY)


def as_mexico_city(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=MEXICO_CITY)
    return value.astimezone(MEXICO_CITY)


def is_within_business_hours(
    start: time,
    end: time,
    at: datetime | None = None,
) -> bool:
    current = as_mexico_city(at or now_mexico_city())
    current_time = current.time().replace(tzinfo=None)
    if start < end:
        return start <= current_time < end
    if start > end:
        return current_time >= start or current_time < end
    return False
