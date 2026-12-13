"""Aggregated metrics for the insights dashboard.

Everything shown derives from plan.md's metric set (§3.4/§3.3/§1):
daily score series (deterministic + persisted nudges), task completion,
deep-work hours vs target, habit consistency + streaks, journaling streaks,
and the weekly/monthly rollup trends.
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Query
from sqlalchemy import func, or_
from sqlmodel import SQLModel, select

from app.models import DailyScore, Habit, HabitLog, JournalEntry, MonthlySummary, WeeklySummary
from app.routers.deps import SessionDep
from app.routers.preferences import get_effective_target_hours
from app.score_service import get_effective_timezone
from app.scoring import compute_daily_score
from app.telemetry import collect_daily_metrics_range
from app.util import local_today, utc_now

router = APIRouter(prefix="/api/insights", tags=["insights"])


class InsightDay(SQLModel):
    date: dt.date
    score: float
    tasks_completed: int
    tasks_planned: int
    deep_work_hours: float
    habits_completed: int
    habits_scheduled: int
    mood: int | None
    energy: int | None


class HabitInsight(SQLModel):
    id: str
    name: str
    current_streak: int
    rate_30: float


class WeeklyTrend(SQLModel):
    week_start: dt.date
    avg_score: float
    trend: str


class MonthlyTrend(SQLModel):
    month: str
    avg_score: float
    trend: str


class InsightsResponse(SQLModel):
    days: int
    series: list[InsightDay]
    journaling_streak: int
    journaling_best: int
    habits: list[HabitInsight]
    weekly: list[WeeklyTrend]
    monthly: list[MonthlyTrend]
    totals: dict[str, float | int | None]


def _streaks(completed_days: set[dt.date], today: dt.date) -> tuple[int, int]:
    """Current and best consecutive-day streaks through today."""
    best = run = 0
    prev: dt.date | None = None
    for day in sorted(completed_days):
        run = run + 1 if (prev is not None and (day - prev).days == 1) else 1
        best = max(best, run)
        prev = day
    current = run if prev in (today, today - dt.timedelta(days=1)) else 0
    return current, best


_WHITESPACE_CHARS = " \t\n\r\u00a0"


async def _journal_streaks(session: SessionDep, today: dt.date) -> tuple[int, int]:
    rows = (
        await session.exec(
            select(JournalEntry.date).where(
                JournalEntry.date <= today,
                or_(
                    func.trim(JournalEntry.raw_markdown, _WHITESPACE_CHARS) != "",
                    JournalEntry.mood.is_not(None),
                    JournalEntry.energy.is_not(None),
                ),
            )
        )
    ).all()
    return _streaks(set(rows), today)


async def _habit_insights(session: SessionDep, today: dt.date) -> list[HabitInsight]:
    habits = (await session.exec(select(Habit).where(Habit.target_frequency == "daily"))).all()
    if not habits:
        return []
    habit_ids = [h.id for h in habits]
    log_rows = (
        await session.exec(
            select(HabitLog.habit_id, HabitLog.date).where(
                HabitLog.habit_id.in_(habit_ids),
                HabitLog.completed.is_(True),
                HabitLog.date <= today,
            )
        )
    ).all()
    done_by_habit: dict[str, set[dt.date]] = {}
    for hid, log_date in log_rows:
        done_by_habit.setdefault(hid, set()).add(log_date)

    out: list[HabitInsight] = []
    month_ago = today - dt.timedelta(days=29)
    for habit in habits:
        done = done_by_habit.get(habit.id, set())
        streak, _ = _streaks(done, today)
        completed_30 = sum(day >= month_ago for day in done)
        out.append(
            HabitInsight(
                id=habit.id,
                name=habit.name,
                current_streak=streak,
                rate_30=round(completed_30 / 30, 3),
            )
        )
    return out


@router.get("", response_model=InsightsResponse)
async def insights(session: SessionDep, days: int = Query(default=30, ge=14, le=90)):
    tz_name = await get_effective_timezone(session)
    today = local_today(tz_name, now=utc_now())
    start = today - dt.timedelta(days=days - 1)
    target_hours = await get_effective_target_hours(session)

    entry_rows = (
        await session.exec(
            select(JournalEntry.date, JournalEntry.mood, JournalEntry.energy).where(
                JournalEntry.date >= start,
                JournalEntry.date <= today,
            )
        )
    ).all()
    entries_by_date = {d: (mood, energy) for d, mood, energy in entry_rows}
    scores_by_date = {
        s.date: s
        for s in (await session.exec(select(DailyScore).where(DailyScore.date >= start))).all()
    }
    metrics_by_date = await collect_daily_metrics_range(session, start, today, tz_name=tz_name)

    series: list[InsightDay] = []
    for offset in range(days):
        day = start + dt.timedelta(days=offset)
        mood, energy = entries_by_date.get(day, (None, None))
        metrics = metrics_by_date[day]
        stored = scores_by_date.get(day)
        score = stored.final_score if stored else compute_daily_score(metrics, target_hours=target_hours).weighted_score
        series.append(
            InsightDay(
                date=day,
                score=round(score, 2),
                tasks_completed=metrics.tasks_completed,
                tasks_planned=metrics.tasks_planned,
                deep_work_hours=metrics.deep_work_hours,
                habits_completed=metrics.habits_completed,
                habits_scheduled=metrics.habits_scheduled,
                mood=mood,
                energy=energy,
            )
        )

    streak_current, streak_best = await _journal_streaks(session, today)

    weekly = [
        WeeklyTrend(week_start=w.week_start, avg_score=w.avg_score, trend=w.trend)
        for w in (
            await session.exec(select(WeeklySummary).order_by(WeeklySummary.week_start.desc()).limit(8))
        ).all()
    ][::-1]
    monthly = [
        MonthlyTrend(month=m.month, avg_score=m.avg_score, trend=m.trend)
        for m in (
            await session.exec(select(MonthlySummary).order_by(MonthlySummary.month.desc()).limit(6))
        ).all()
    ][::-1]

    last7 = [s.score for s in series[-7:]]
    prev7 = [s.score for s in series[-14:-7]]
    totals = {
        "avg_score_7": round(sum(last7) / len(last7), 2),
        "avg_score_prev_7": round(sum(prev7) / len(prev7), 2) if prev7 else None,
        "total_focus_hours": round(sum(s.deep_work_hours for s in series), 2),
        "tasks_done": sum(s.tasks_completed for s in series),
        "completion_rate": round(
            sum(s.tasks_completed for s in series) / max(sum(s.tasks_planned for s in series), 1), 3
        ),
        "target_deep_work_hours": target_hours,
    }

    return InsightsResponse(
        days=days,
        series=series,
        journaling_streak=streak_current,
        journaling_best=streak_best,
        habits=await _habit_insights(session, today),
        weekly=weekly,
        monthly=monthly,
        totals=totals,
    )
