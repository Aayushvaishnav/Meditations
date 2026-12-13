from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
import threading

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from app import db, migrations, recurrence, search
from app.models import FocusSession, Habit, HabitLog, JournalEntry, Task
from app.telemetry import collect_daily_metrics, collect_daily_metrics_range
from app.util import day_bounds


@pytest.mark.anyio
async def test_reindex_does_not_hold_sqlite_write_lock_during_embedding(tmp_path, monkeypatch):
    db_file = tmp_path / "concurrent.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"timeout": 5.0},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _pragmas(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()
        db._load_vec_extension(dbapi_conn)

    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        await migrations.migrate(engine, checkpoint=False)
        async with engine.begin() as conn:
            await search.init_search(conn)
        if not search.vec_available():
            pytest.skip("sqlite-vec extension unavailable")

        async with sessions() as session:
            session.add(JournalEntry(date=dt.date(2026, 5, 1), raw_markdown="Original entry"))
            await session.commit()

        entered = threading.Event()
        release = threading.Event()

        def slow_embed(texts):
            entered.set()
            assert release.wait(5), "timed out waiting for concurrent write"
            return [[0.1] * search.EMBED_DIM for _ in texts]

        monkeypatch.setattr(search, "embed_texts", slow_embed)

        async def run_reindex():
            async with sessions() as s:
                return await search.reindex(s)

        reindex_task = asyncio.create_task(run_reindex())
        try:
            for _ in range(500):
                if entered.is_set():
                    break
                await asyncio.sleep(0.01)
            assert entered.is_set()

            # Concurrent write on a separate connection must succeed immediately (no database is locked)
            async with sessions() as writer:
                writer.add(Task(title="Written during reindex"))
                await writer.commit()
        finally:
            release.set()

        result = await reindex_task
        assert result["indexed"] == 1
        assert result["semantic"] is True
        await search.shutdown_embeddings()
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_migration_v17_to_v18_adds_performance_indexes(tmp_path):
    db_file = tmp_path / "v17.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    try:
        async with engine.begin() as conn:
            for mig in migrations.MIGRATIONS[:17]:
                await mig(conn)
            await conn.exec_driver_sql("PRAGMA user_version = 17")

        await migrations.migrate(engine, checkpoint=False)
    finally:
        await engine.dispose()

    conn = sqlite3.connect(db_file)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.LATEST_VERSION
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
        assert "ix_webhook_deliveries_due" in indexes
        assert "ix_tasks_created_at" in indexes
    finally:
        conn.close()


@pytest.mark.anyio
async def test_insights_90_days_bounded_sql_queries_and_exact_parity(client):
    today = dt.datetime.now(dt.timezone.utc).date()
    day1 = today - dt.timedelta(days=2)
    day2 = today - dt.timedelta(days=1)

    async with db.get_sessionmaker()() as session:
        t1 = Task(
            title="Done day1",
            status="completed",
            created_at=dt.datetime.combine(day1, dt.time(9, 0)),
            due_date=dt.datetime.combine(day1, dt.time(17, 0)),
            completed_at=dt.datetime.combine(day1, dt.time(15, 0)),
        )
        t2 = Task(
            title="Open planned",
            status="todo",
            created_at=dt.datetime.combine(day1, dt.time(8, 0)),
            deadline_date=day1,
        )
        h = Habit(
            name="Read",
            target_frequency="daily",
            created_at=dt.datetime.combine(day1, dt.time(0, 0)),
        )
        session.add_all([t1, t2, h])
        await session.flush()
        session.add(
            FocusSession(
                duration_minutes=90,
                created_at=dt.datetime.combine(day1, dt.time(10, 0)),
            )
        )
        session.add(HabitLog(habit_id=h.id, date=day1, completed=True))
        session.add(JournalEntry(date=day1, raw_markdown="Good day", mood=4, energy=5))
        session.add(JournalEntry(date=day2, raw_markdown="Another day", mood=3, energy=4))
        await session.commit()

        # Verify range metrics match single-day collect_daily_metrics exactly
        ranged = await collect_daily_metrics_range(session, day1, today)
        for d in (day1, day2, today):
            assert ranged[d] == await collect_daily_metrics(session, d)

    sql_count = 0

    def _count_sql(*_args):
        nonlocal sql_count
        sql_count += 1

    sync_engine = db.get_engine().sync_engine
    event.listen(sync_engine, "before_cursor_execute", _count_sql)
    try:
        res = client.get("/api/insights?days=90")
    finally:
        event.remove(sync_engine, "before_cursor_execute", _count_sql)

    assert res.status_code == 200
    assert len(res.json()["series"]) == 90
    # 90-day insights previously ran ~450 queries; batched implementation is O(1)
    assert sql_count <= 14, f"expected <= 14 SQL queries for 90-day insights, got {sql_count}"


def test_pagination_and_lean_snapshots(client):
    for i in range(5):
        client.post("/api/focus/sessions", json={"duration_minutes": 10 + i})

    page = client.get("/api/focus/sessions?limit=2&offset=1").json()
    assert len(page) == 2

    ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//EN\r\n"
        "BEGIN:VEVENT\r\nUID:e1\r\nDTSTART:20260501T100000Z\r\nDTEND:20260501T110000Z\r\n"
        "SUMMARY:Demo\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    imported = client.post(
        "/api/calendar/imports",
        json={"target": {"kind": "new", "name": "Demo"}, "content": ics},
    ).json()
    lean = client.get(
        f"/api/calendar/imports/{imported['source_id']}/snapshots?include_content=false"
    ).json()
    assert len(lean) == 1
    assert lean[0]["content"] is None

    for i in range(4):
        client.post("/api/tasks", json={"title": f"Task {i}"})
    limited = client.get("/api/tasks?limit=2").json()
    assert len(limited) == 2


@pytest.mark.anyio
async def test_user_timezone_daily_boundaries_and_dst(client):
    # Spring-forward in America/Los_Angeles (2026-03-08): 23-hour day
    s_sf, e_sf = day_bounds(dt.date(2026, 3, 8), "America/Los_Angeles")
    assert e_sf - s_sf == dt.timedelta(hours=23)
    assert s_sf.tzinfo is None and e_sf.tzinfo is None

    # Fall-back in America/Los_Angeles (2026-11-01): 25-hour day
    s_fb, e_fb = day_bounds(dt.date(2026, 11, 1), "America/Los_Angeles")
    assert e_fb - s_fb == dt.timedelta(hours=25)

    # Asia/Kolkata (+05:30) and Pacific/Kiritimati (+14:00)
    s_ist, e_ist = day_bounds(dt.date(2026, 6, 15), "Asia/Kolkata")
    assert s_ist == dt.datetime(2026, 6, 14, 18, 30)
    assert e_ist == dt.datetime(2026, 6, 15, 18, 30)

    s_ki, e_ki = day_bounds(dt.date(2026, 6, 15), "Pacific/Kiritimati")
    assert s_ki == dt.datetime(2026, 6, 14, 10, 0)
    assert e_ki == dt.datetime(2026, 6, 15, 10, 0)

    # Invalid timezone rejected
    assert client.put("/api/settings/app", json={"user_timezone": "Mars/Olympus"}).status_code == 422

    # Set user_timezone to America/Los_Angeles (UTC-7 in summer)
    r = client.put("/api/settings/app", json={"user_timezone": "America/Los_Angeles"})
    assert r.status_code == 200
    assert r.json()["user_timezone"] == "America/Los_Angeles"

    # Task completed at 2026-06-16 03:00 UTC = 2026-06-15 20:00 PDT
    async with db.get_sessionmaker()() as session:
        session.add(
            Task(
                title="Evening PST task",
                status="completed",
                created_at=dt.datetime(2026, 6, 15, 18, 0),
                completed_at=dt.datetime(2026, 6, 16, 3, 0),
            )
        )
        await session.commit()

    score_15 = client.get("/api/scores/daily/2026-06-15").json()
    score_16 = client.get("/api/scores/daily/2026-06-16").json()
    assert score_15["metrics"]["tasks_completed"] == 1
    assert score_16["metrics"]["tasks_completed"] == 0


def test_extended_monthly_and_yearly_recurrence():
    # Month-end clamping (non-leap & leap)
    assert recurrence.next_occurrence(
        "RRULE:FREQ=MONTHLY", dt.datetime(2026, 1, 31, 9, 0)
    ) == dt.datetime(2026, 2, 28, 9, 0)
    assert recurrence.next_occurrence(
        "RRULE:FREQ=MONTHLY", dt.datetime(2024, 1, 31, 9, 0)
    ) == dt.datetime(2024, 2, 29, 9, 0)
    assert recurrence.next_occurrence(
        "RRULE:FREQ=MONTHLY;INTERVAL=2", dt.datetime(2026, 11, 30, 14, 30)
    ) == dt.datetime(2027, 1, 30, 14, 30)

    # Yearly leap-day clamping
    assert recurrence.next_occurrence(
        "RRULE:FREQ=YEARLY", dt.datetime(2024, 2, 29, 8, 0)
    ) == dt.datetime(2025, 2, 28, 8, 0)
    assert recurrence.next_occurrence(
        "RRULE:FREQ=YEARLY;INTERVAL=4", dt.datetime(2024, 2, 29, 8, 0)
    ) == dt.datetime(2028, 2, 29, 8, 0)
