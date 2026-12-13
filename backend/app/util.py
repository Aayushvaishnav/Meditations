from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable
from datetime import date, datetime, time, timedelta, timezone
from typing import TypeVar
from zoneinfo import ZoneInfo

T = TypeVar("T")


def utc_now() -> datetime:
    """Naive UTC (the DB/API convention: all datetimes are UTC, no tzinfo)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id() -> str:
    return uuid.uuid4().hex


def normalize_dt(value: datetime | None) -> datetime | None:
    """Normalize to naive UTC; naive input is assumed to already be UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def day_bounds(day: date, tz_name: str = "UTC") -> tuple[datetime, datetime]:
    """[start, end) interval covering ``day`` in ``tz_name``, returned as naive UTC."""
    if tz_name == "UTC":
        start = datetime.combine(day, time.min)
        return start, start + timedelta(days=1)
    tz = ZoneInfo(tz_name)
    local_start = datetime.combine(day, time.min, tzinfo=tz)
    local_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
    return (
        local_start.astimezone(timezone.utc).replace(tzinfo=None),
        local_end.astimezone(timezone.utc).replace(tzinfo=None),
    )


def local_today(tz_name: str = "UTC", *, now: datetime | None = None) -> date:
    """Calendar date of ``now`` (naive UTC, defaulting to ``utc_now()``) in ``tz_name``."""
    base = now if now is not None else utc_now()
    if tz_name == "UTC":
        return base.date()
    aware = base.replace(tzinfo=timezone.utc) if base.tzinfo is None else base.astimezone(timezone.utc)
    return aware.astimezone(ZoneInfo(tz_name)).date()


def monday_of(day: date) -> date:
    """Monday of the ISO week containing the given day."""
    return day - timedelta(days=day.weekday())


async def await_uninterruptible(awaitable: Awaitable[T]) -> T:
    """Drain an operation even if CancelledError arrives, then re-raise cancellation."""
    worker = asyncio.ensure_future(awaitable)
    cancelled = False
    while not worker.done():
        try:
            await asyncio.shield(worker)
        except asyncio.CancelledError:
            cancelled = True
        except BaseException:
            break
    if cancelled:
        if not worker.cancelled():
            worker.exception()
        raise asyncio.CancelledError
    return worker.result()
