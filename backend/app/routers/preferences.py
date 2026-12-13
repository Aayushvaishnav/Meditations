from __future__ import annotations

import time

from fastapi import APIRouter
from pydantic import BaseModel, Field
from pydantic_ai import Agent
from sqlmodel import SQLModel

from app.ai_factory import create_agent_model, describe_ai_error, load_ai_settings
from app.models import AppSetting
from app.review_scheduler import (
    REVIEW_LOOKBACK_DAYS_KEY,
    SCHEDULED_REVIEWS_ENABLED_KEY,
    count_pending_review_jobs,
    get_review_max_lookback_days,
    get_scheduled_reviews_enabled,
)
from app.routers.deps import SessionDep
from app.score_service import (
    TARGET_HOURS_KEY,
    USER_TIMEZONE_KEY,
    get_effective_target_hours,
    get_effective_timezone,
)
from app.time_zones import ZoneName
from app.util import utc_now

router = APIRouter(prefix="/api/settings", tags=["settings"])


# --- AI provider configuration (masked; the key itself never leaves the server) ---
class AIConnectionTest(BaseModel):
    ok: bool
    model: str
    reply: str | None = None
    latency_ms: int | None = None
    error: str | None = None


@router.post("/ai/test", response_model=AIConnectionTest)
async def test_ai_connection(session: SessionDep):
    """One tiny completion against the effective settings; 200 with ok=false on
    failure so the UI can render the error inline."""
    settings = await load_ai_settings(session)
    started = time.monotonic()
    try:
        agent: Agent[None, str] = Agent(
            create_agent_model(settings, resilient=False),
            output_type=str,
            system_prompt='Reply with exactly: OK',
            retries=0,
        )
        result = await agent.run("ping")
        return AIConnectionTest(
            ok=True,
            model=settings.ai_model_name,
            reply=result.output.strip()[:80],
            latency_ms=int((time.monotonic() - started) * 1000),
        )
    except Exception as exc:  # noqa: BLE001 — the whole point is surfacing the error
        return AIConnectionTest(
            ok=False,
            model=settings.ai_model_name,
            error=describe_ai_error(exc),
            latency_ms=int((time.monotonic() - started) * 1000),
        )


# --- app preferences (keyed app_settings with typed accessors) ---
class AppPrefs(SQLModel):
    """Deep-work hours target feeds the deterministic score (plan §3.4)."""

    target_deep_work_hours: float
    user_timezone: str = "UTC"
    scheduled_reviews_enabled: bool = False
    review_max_lookback_days: int = 7
    pending_review_jobs: int = 0


async def _upsert_setting(session: SessionDep, key: str, value: str) -> None:
    row = await session.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key, value=value)
    else:
        row.value = value
        row.updated_at = utc_now()
    session.add(row)


@router.get("/app", response_model=AppPrefs)
async def get_prefs(session: SessionDep):
    return AppPrefs(
        target_deep_work_hours=await get_effective_target_hours(session),
        user_timezone=await get_effective_timezone(session),
        scheduled_reviews_enabled=await get_scheduled_reviews_enabled(session),
        review_max_lookback_days=await get_review_max_lookback_days(session),
        pending_review_jobs=await count_pending_review_jobs(session),
    )


class AppPrefsUpdate(BaseModel):
    target_deep_work_hours: float | None = Field(default=None, gt=0, le=16)
    user_timezone: ZoneName | None = None
    scheduled_reviews_enabled: bool | None = None
    review_max_lookback_days: int | None = Field(default=None, ge=1, le=365)


@router.put("/app", response_model=AppPrefs)
async def set_prefs(payload: AppPrefsUpdate, session: SessionDep):
    changed = False
    if payload.target_deep_work_hours is not None:
        await _upsert_setting(session, TARGET_HOURS_KEY, str(payload.target_deep_work_hours))
        changed = True
    if payload.user_timezone is not None:
        await _upsert_setting(session, USER_TIMEZONE_KEY, payload.user_timezone)
        changed = True
    if payload.scheduled_reviews_enabled is not None:
        await _upsert_setting(
            session,
            SCHEDULED_REVIEWS_ENABLED_KEY,
            "true" if payload.scheduled_reviews_enabled else "false",
        )
        changed = True
    if payload.review_max_lookback_days is not None:
        await _upsert_setting(
            session,
            REVIEW_LOOKBACK_DAYS_KEY,
            str(payload.review_max_lookback_days),
        )
        changed = True
    if changed:
        await session.commit()
    return await get_prefs(session)
