from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy import func
from sqlmodel import SQLModel, select

from app.ai_factory import (
    OVERRIDABLE_KEYS,
    ApiKeyStorage,
    load_ai_settings_with_storage,
    load_prompt_overrides,
    save_ai_settings,
)
from app.agents import PROMPT_DEFAULTS
from app.config import AISettings
from app.credentials import CredentialStoreError
from app.models import AiUsage
from app.routers.deps import SessionDep
from app.schemas import AISettingsUpdate
from app.util import utc_now


class PrivateRoute(APIRoute):
    """Strips raw request bodies from 422 responses so secrets are never echoed."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def private_handler(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(422, "Invalid AI settings payload") from None

        return private_handler


router = APIRouter(prefix="/api/settings/ai", tags=["settings"], route_class=PrivateRoute)

_FIELD_TO_KEY = {
    "provider": "ai_provider",
    "model_name": "ai_model_name",
    "fast_model_name": "ai_fast_model_name",
    "base_url": "ai_base_url",
    "api_key": "ai_api_key",
}


class AISettingsView(SQLModel):
    """Effective config; the API key itself is never returned."""

    provider: str
    model_name: str
    fast_model_name: str | None
    base_url: str | None
    api_key_set: bool
    api_key_storage: ApiKeyStorage = "none"


def _view(settings: AISettings, storage: ApiKeyStorage) -> AISettingsView:
    return AISettingsView(
        provider=settings.ai_provider,
        model_name=settings.ai_model_name,
        fast_model_name=settings.ai_fast_model_name,
        base_url=settings.ai_base_url,
        api_key_set=bool(settings.ai_api_key),
        api_key_storage=storage,
    )


@router.get("", response_model=AISettingsView)
async def get_ai_config(session: SessionDep):
    settings, storage = await load_ai_settings_with_storage(session)
    return _view(settings, storage)


@router.put("", response_model=AISettingsView)
async def update_ai_config(payload: AISettingsUpdate, session: SessionDep):
    """Set overrides; send "" to clear a field back to its env default."""
    dumped = payload.model_dump(exclude_unset=True)
    allow_fallback = bool(dumped.pop("allow_database_fallback", False))
    updates = {
        _FIELD_TO_KEY[field]: value
        for field, value in dumped.items()
        if field in _FIELD_TO_KEY
    }
    try:
        await save_ai_settings(session, updates, allow_database_fallback=allow_fallback)
    except CredentialStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    settings, storage = await load_ai_settings_with_storage(session)
    return _view(settings, storage)


@router.delete("", response_model=AISettingsView)
async def reset_ai_config(session: SessionDep):
    """Drop all DB/keyring overrides so env/.env values apply again."""
    await save_ai_settings(session, {key: None for key in OVERRIDABLE_KEYS})
    settings, storage = await load_ai_settings_with_storage(session)
    return _view(settings, storage)


# --- system-prompt overrides ---
class PromptEntry(SQLModel):
    key: str
    default: str
    override: str | None


class PromptsView(SQLModel):
    prompts: list[PromptEntry]


class PromptsUpdate(SQLModel):
    overrides: dict[str, str | None]  # key → new text, or None/"" to reset


@router.get("/prompts", response_model=PromptsView)
async def get_prompts(session: SessionDep):
    overrides = await load_prompt_overrides(session)
    return PromptsView(
        prompts=[
            PromptEntry(key=key, default=default, override=overrides.get(key))
            for key, default in PROMPT_DEFAULTS.items()
        ]
    )


@router.put("/prompts", response_model=PromptsView)
async def update_prompts(payload: PromptsUpdate, session: SessionDep):
    unknown = set(payload.overrides) - set(PROMPT_DEFAULTS)
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown prompt keys: {sorted(unknown)}")
    for key, value in payload.overrides.items():
        await save_ai_settings(session, {f"prompt_{key}": value})
    return await get_prompts(session)


# --- token/duration usage (observability only) ---
class UsageByAgent(SQLModel):
    agent: str
    calls: int
    input_tokens: int
    output_tokens: int


class UsageView(SQLModel):
    days: int
    calls: int
    input_tokens: int
    output_tokens: int
    by_agent: list[UsageByAgent]


@router.get("/usage", response_model=UsageView)
async def get_usage(session: SessionDep, days: int = Query(default=7, ge=1, le=90)):
    since = utc_now() - dt.timedelta(days=days)
    rows = (
        await session.exec(
            select(
                AiUsage.agent,
                func.count(AiUsage.id),
                func.coalesce(func.sum(AiUsage.input_tokens), 0),
                func.coalesce(func.sum(AiUsage.output_tokens), 0),
            )
            .where(AiUsage.ts >= since)
            .group_by(AiUsage.agent)
            .order_by(AiUsage.agent)
        )
    ).all()
    by_agent = [
        UsageByAgent(
            agent=agent,
            calls=int(calls),
            input_tokens=int(in_tok),
            output_tokens=int(out_tok),
        )
        for agent, calls, in_tok, out_tok in rows
    ]
    return UsageView(
        days=days,
        calls=sum(a.calls for a in by_agent),
        input_tokens=sum(a.input_tokens for a in by_agent),
        output_tokens=sum(a.output_tokens for a in by_agent),
        by_agent=by_agent,
    )
