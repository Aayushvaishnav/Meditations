"""Migration v18: performance indexes for webhook delivery polling and task creation queries."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncConnection


async def migrate_performance_indexes(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_webhook_deliveries_due "
        "ON webhook_deliveries (state, next_attempt_at)"
    )
    await conn.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_tasks_created_at ON tasks (created_at)"
    )
