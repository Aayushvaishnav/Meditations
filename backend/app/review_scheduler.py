"""Database-local review catch-up; no HTTP or desktop port discovery."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta
from typing import Literal

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.config import get_app_settings
from app.models import (
    AppSetting,
    DailyScore,
    JournalEntry,
    MonthlySummary,
    ReviewJob,
    WeeklySummary,
)
from app.score_service import get_effective_timezone
from app.util import local_today, monday_of, utc_now

logger = logging.getLogger(__name__)
ReviewKind = Literal["daily", "weekly", "monthly"]

SCHEDULED_REVIEWS_ENABLED_KEY = "scheduled_reviews_enabled"
REVIEW_LOOKBACK_DAYS_KEY = "review_max_lookback_days"
DEFAULT_MAX_LOOKBACK_DAYS = 7
DEFAULT_MAX_JOBS_PER_PASS = 3
FAILURE_BACKOFF_SECONDS = (60, 120, 300, 900)
_KIND_ORDER = {"daily": 0, "weekly": 1, "monthly": 2}


def month_closes(month: str) -> date:
    first = date.fromisoformat(f"{month}-01")
    next_month = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return monday_of(next_month - timedelta(days=1)) + timedelta(days=7)


def period_closes(kind: ReviewKind, period: str) -> date:
    if kind == "monthly":
        return month_closes(period)
    start = date.fromisoformat(period)
    return start + timedelta(days=1 if kind == "daily" else 7)


async def get_scheduled_reviews_enabled(session: AsyncSession) -> bool:
    row = await session.get(AppSetting, SCHEDULED_REVIEWS_ENABLED_KEY)
    if row is not None:
        return row.value.strip().lower() in ("1", "true", "yes", "on")
    return get_app_settings().journal_scheduled_reviews


async def get_review_max_lookback_days(session: AsyncSession) -> int:
    row = await session.get(AppSetting, REVIEW_LOOKBACK_DAYS_KEY)
    if row is not None:
        try:
            value = int(row.value)
            if 1 <= value <= 365:
                return value
        except ValueError:
            pass
    return DEFAULT_MAX_LOOKBACK_DAYS


async def count_pending_review_jobs(session: AsyncSession) -> int:
    rows = (await session.exec(select(ReviewJob.period).where(ReviewJob.state == "pending"))).all()
    return len(rows)


def _within_lookback(kind: ReviewKind, period: str, today: date, max_lookback_days: int | None) -> bool:
    if max_lookback_days is None:
        return True
    closes = period_closes(kind, period)
    if kind == "daily":
        return (today - date.fromisoformat(period)).days <= max_lookback_days
    if kind == "weekly":
        # Default 7-day lookback covers ~2 closed weeks (14 days)
        return (today - closes).days <= max(max_lookback_days * 2, 14)
    # Default 7-day lookback covers the most recently closed month (~35 days)
    return (today - closes).days <= max(max_lookback_days * 5, 35)


async def _collect_candidates(
    session: AsyncSession,
    today: date,
    *,
    max_lookback_days: int | None,
) -> list[tuple[ReviewKind, str]]:
    days = (await session.exec(select(JournalEntry.date))).all()
    weeks = {monday_of(day) for day in days}
    weeks.update((await session.exec(select(WeeklySummary.week_start))).all())
    candidates: list[tuple[ReviewKind, str]] = [
        ("daily", day.isoformat())
        for day in sorted(days)
        if day < today and _within_lookback("daily", day.isoformat(), today, max_lookback_days)
    ]
    candidates.extend(
        ("weekly", week.isoformat())
        for week in sorted(weeks)
        if week + timedelta(days=7) <= today
        and _within_lookback("weekly", week.isoformat(), today, max_lookback_days)
    )
    candidates.extend(
        ("monthly", month)
        for month in sorted({week.strftime("%Y-%m") for week in weeks})
        if month_closes(month) <= today
        and _within_lookback("monthly", month, today, max_lookback_days)
    )
    return candidates


async def run_review(session: AsyncSession, kind: ReviewKind, period: str) -> None:
    from app.ai_orchestration import rollup_daily, rollup_monthly, rollup_weekly

    if kind == "daily":
        await rollup_daily(session, day=date.fromisoformat(period))
    elif kind == "weekly":
        await rollup_weekly(session, week_start=date.fromisoformat(period))
    else:
        await rollup_monthly(session, month=period)


async def preview_catchup(session: AsyncSession, today: date) -> list[tuple[ReviewKind, str]]:
    """Return all unreviewed closed historical periods without modifying ReviewJob rows."""
    candidates = await _collect_candidates(session, today, max_lookback_days=None)
    daily_done = set((await session.exec(select(DailyScore.date))).all())
    weekly_done = set((await session.exec(select(WeeklySummary.week_start))).all())
    monthly_done = set((await session.exec(select(MonthlySummary.month))).all())
    skipped = {
        (job.kind, job.period)
        for job in (await session.exec(select(ReviewJob).where(ReviewJob.state == "skipped"))).all()
    }
    pending: list[tuple[ReviewKind, str]] = []
    for kind, period in candidates:
        if (kind, period) in skipped:
            continue
        if kind == "daily" and date.fromisoformat(period) in daily_done:
            continue
        if kind == "weekly" and date.fromisoformat(period) in weekly_done:
            continue
        if kind == "monthly" and period in monthly_done:
            continue
        pending.append((kind, period))
    pending.sort(key=lambda key: (period_closes(*key), _KIND_ORDER[key[0]], key[1]))
    return pending


async def run_due(
    sessions: async_sessionmaker[AsyncSession],
    today: date,
    *,
    max_lookback_days: int | None = DEFAULT_MAX_LOOKBACK_DAYS,
    max_jobs_per_pass: int | None = DEFAULT_MAX_JOBS_PER_PASS,
) -> int:
    """Process closed UTC periods; persisted summaries recover interrupted commits.

    Returns the number of jobs processed in this pass.
    """
    async with sessions() as session:
        candidates = await _collect_candidates(session, today, max_lookback_days=max_lookback_days)
        jobs = list((await session.exec(select(ReviewJob))).all())
        known = {(job.kind, job.period) for job in jobs}
        for kind, period in candidates:
            if (kind, period) not in known:
                job = ReviewJob(kind=kind, period=period, state="pending")
                session.add(job)
                jobs.append(job)
        await session.commit()
        keys = sorted(
            (
                (job.kind, job.period)
                for job in jobs
                if job.state == "pending" and period_closes(job.kind, job.period) <= today
            ),
            key=lambda key: (period_closes(*key), _KIND_ORDER[key[0]], key[1]),
        )

    if max_jobs_per_pass is not None:
        keys = keys[:max_jobs_per_pass]

    executed = 0
    for kind, period in keys:
        async with sessions() as session:
            job = await session.get(ReviewJob, (kind, period))
            model = {"daily": DailyScore, "weekly": WeeklySummary, "monthly": MonthlySummary}[kind]
            key = period if kind == "monthly" else date.fromisoformat(period)
            if await session.get(model, key) is None:
                try:
                    await run_review(session, kind, period)
                except HTTPException as exc:
                    if exc.status_code != 404:
                        raise
                    await session.rollback()
                    job = await session.get(ReviewJob, (kind, period))
                    job.state = "skipped"
                else:
                    job.state = "completed"
            else:
                job.state = "completed"
            session.add(job)
            await session.commit()
            executed += 1
    return executed


async def serve(sessions: async_sessionmaker[AsyncSession]) -> None:
    consecutive_failures = 0
    while True:
        sleep_seconds = FAILURE_BACKOFF_SECONDS[0]
        try:
            async with sessions() as session:
                enabled = await get_scheduled_reviews_enabled(session)
                lookback_days = await get_review_max_lookback_days(session)
                tz_name = await get_effective_timezone(session)
            if enabled:
                await run_due(
                    sessions,
                    local_today(tz_name, now=utc_now()),
                    max_lookback_days=lookback_days,
                    max_jobs_per_pass=DEFAULT_MAX_JOBS_PER_PASS,
                )
            consecutive_failures = 0
        except Exception:
            consecutive_failures += 1
            idx = min(consecutive_failures - 1, len(FAILURE_BACKOFF_SECONDS) - 1)
            sleep_seconds = FAILURE_BACKOFF_SECONDS[idx]
            logger.exception(
                "Scheduled review failed (attempt %d); backing off %ds",
                consecutive_failures,
                sleep_seconds,
            )
        await asyncio.sleep(sleep_seconds)
