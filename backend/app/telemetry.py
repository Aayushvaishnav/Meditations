"""Aggregates SQLite telemetry into DailyMetrics for a given day or date range.

Deterministic semantics:
- tasks_completed:  tasks whose completed_at falls within the day.
- tasks_planned:    tasks created before the day's end that were on the plate:
                    due before end-of-day (incl. overdue, still open) OR undated
                    and completed that day; canceled tasks never count.
- deep_work_hours:  sum of focus session minutes logged that day.
- habits_scheduled: 'daily' habits that existed by end of that day.
- habits_completed: of those, with a completed log entry that day.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import and_, func, or_
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import FocusSession, Habit, HabitLog, Task
from app.scoring import DailyMetrics
from app.util import day_bounds


async def collect_daily_metrics(
    session: AsyncSession, day: date, *, tz_name: str = "UTC"
) -> DailyMetrics:
    start, end = day_bounds(day, tz_name)

    tasks_completed = (
        await session.exec(
            select(func.count(Task.id)).where(
                Task.status == "completed",
                Task.completed_at >= start,
                Task.completed_at < end,
            )
        )
    ).one()

    tasks_planned = (
        await session.exec(
            select(func.count(Task.id)).where(
                Task.status != "canceled",
                Task.created_at < end,
                or_(
                    and_(
                        or_(Task.due_date < end, Task.deadline_date <= day),
                        or_(Task.completed_at.is_(None), Task.completed_at >= start),
                    ),
                    and_(
                        Task.due_date.is_(None),
                        Task.deadline_date.is_(None),
                        Task.completed_at >= start,
                        Task.completed_at < end,
                    ),
                ),
            )
        )
    ).one()

    focus_minutes = (
        await session.exec(
            select(func.coalesce(func.sum(FocusSession.duration_minutes), 0)).where(
                FocusSession.created_at >= start,
                FocusSession.created_at < end,
            )
        )
    ).one()

    scheduled_habits = (
        await session.exec(
            select(Habit).where(Habit.target_frequency == "daily", Habit.created_at < end)
        )
    ).all()

    habits_completed = 0
    if scheduled_habits:
        habits_completed = (
            await session.exec(
                select(func.count(HabitLog.id)).where(
                    HabitLog.date == day,
                    HabitLog.completed.is_(True),
                    HabitLog.habit_id.in_([h.id for h in scheduled_habits]),
                )
            )
        ).one()

    return DailyMetrics(
        tasks_completed=tasks_completed,
        tasks_planned=tasks_planned,
        deep_work_hours=round(focus_minutes / 60.0, 4),
        habits_completed=habits_completed,
        habits_scheduled=len(scheduled_habits),
    )


async def collect_daily_metrics_range(
    session: AsyncSession,
    start_day: date,
    end_day: date,
    *,
    tz_name: str = "UTC",
) -> dict[date, DailyMetrics]:
    """Compute DailyMetrics for every day in [start_day, end_day] in 4 SQL queries."""
    if end_day < start_day:
        return {}

    days: list[date] = []
    bounds: list[tuple[date, object, object]] = []
    cursor = start_day
    while cursor <= end_day:
        s, e = day_bounds(cursor, tz_name)
        days.append(cursor)
        bounds.append((cursor, s, e))
        cursor += timedelta(days=1)

    range_start = bounds[0][1]
    range_end = bounds[-1][2]

    task_rows = (
        await session.exec(
            select(
                Task.status,
                Task.created_at,
                Task.due_date,
                Task.deadline_date,
                Task.completed_at,
            ).where(
                Task.status != "canceled",
                Task.created_at < range_end,
                or_(Task.completed_at.is_(None), Task.completed_at >= range_start),
            )
        )
    ).all()

    focus_rows = (
        await session.exec(
            select(FocusSession.created_at, FocusSession.duration_minutes).where(
                FocusSession.created_at >= range_start,
                FocusSession.created_at < range_end,
            )
        )
    ).all()

    habit_rows = (
        await session.exec(
            select(Habit.id, Habit.created_at).where(
                Habit.target_frequency == "daily",
                Habit.created_at < range_end,
            )
        )
    ).all()

    habit_log_rows = (
        await session.exec(
            select(HabitLog.date, HabitLog.habit_id).where(
                HabitLog.date >= start_day,
                HabitLog.date <= end_day,
                HabitLog.completed.is_(True),
            )
        )
    ).all()

    logs_by_day: dict[date, set[str]] = {}
    for log_date, habit_id in habit_log_rows:
        logs_by_day.setdefault(log_date, set()).add(habit_id)

    focus_by_day: dict[date, int] = {d: 0 for d in days}
    for created_at, minutes in focus_rows:
        for day, s, e in bounds:
            if s <= created_at < e:
                focus_by_day[day] += minutes
                break

    result: dict[date, DailyMetrics] = {}
    for day, s, e in bounds:
        completed = 0
        planned = 0
        for status, created_at, due_date, deadline_date, completed_at in task_rows:
            if status == "completed" and completed_at is not None and s <= completed_at < e:
                completed += 1
            if created_at < e:
                has_due_by_day = (due_date is not None and due_date < e) or (
                    deadline_date is not None and deadline_date <= day
                )
                if has_due_by_day and (completed_at is None or completed_at >= s):
                    planned += 1
                elif (
                    due_date is None
                    and deadline_date is None
                    and completed_at is not None
                    and s <= completed_at < e
                ):
                    planned += 1

        scheduled_ids = {hid for hid, h_created in habit_rows if h_created < e}
        done_ids = logs_by_day.get(day, set())
        habits_done = len(scheduled_ids & done_ids) if scheduled_ids else 0

        result[day] = DailyMetrics(
            tasks_completed=completed,
            tasks_planned=planned,
            deep_work_hours=round(focus_by_day[day] / 60.0, 4),
            habits_completed=habits_done,
            habits_scheduled=len(scheduled_ids),
        )
    return result
