from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from pydantic_ai import ModelHTTPError

from app import ai_factory, db
from app.calendar_import.schemas import MAX_ICS_IMPORT_CHARS
from app.calendar_sync.adapter import CalDAVAdapter, MAX_CALDAV_RESPONSE_BYTES, ProtocolError
from app.credentials import CredentialStoreError
from app.models import AppSetting
from app.recovery import checkpoint_database


@pytest.mark.anyio
async def test_ai_api_key_stored_in_keyring_not_sqlite_or_backup(client, tmp_path):
    r = client.put(
        "/api/settings/ai",
        json={"model_name": "gpt-4o-mini", "api_key": "sk-keyring-secret"},
    )
    assert r.status_code == 200
    assert r.json()["api_key_set"] is True
    assert r.json()["api_key_storage"] == "keyring"

    # Not stored in SQLite app_settings
    async with db.get_sessionmaker()() as session:
        assert await session.get(AppSetting, "ai_api_key") is None

    # Backup SQLite snapshot does not contain the secret
    backup_res = client.post("/api/backup")
    assert backup_res.status_code == 200
    assert b"sk-keyring-secret" not in backup_res.content


@pytest.mark.anyio
async def test_legacy_plaintext_ai_key_migrates_to_keyring_on_load(client):
    async with db.get_sessionmaker()() as session:
        session.add(AppSetting(key="ai_api_key", value="sk-legacy-plaintext"))
        await session.commit()

    r = client.get("/api/settings/ai")
    assert r.status_code == 200
    assert r.json()["api_key_set"] is True
    assert r.json()["api_key_storage"] == "keyring"

    # Legacy SQLite row was deleted after migration
    async with db.get_sessionmaker()() as session:
        assert await session.get(AppSetting, "ai_api_key") is None
        loaded = await ai_factory.load_ai_settings(session)
        assert loaded.ai_api_key == "sk-legacy-plaintext"


def test_headless_keyring_unavailable_requires_explicit_fallback(client, monkeypatch):
    def _unavailable():
        raise CredentialStoreError("OS credential store unavailable")

    monkeypatch.setattr(ai_factory, "_ai_keyring_backend_factory", _unavailable)

    # Refuses silent plaintext storage -> 503
    r = client.put("/api/settings/ai", json={"api_key": "sk-headless"})
    assert r.status_code == 503

    # Explicit opt-in stores in SQLite fallback and reports storage type
    r2 = client.put(
        "/api/settings/ai",
        json={"api_key": "sk-headless", "allow_database_fallback": True},
    )
    assert r2.status_code == 200
    assert r2.json()["api_key_storage"] == "database_fallback"


def test_ai_settings_422_never_echoes_api_key(client):
    r = client.put(
        "/api/settings/ai",
        json={"provider": "invalid-provider", "api_key": "sk-never-echo-me"},
    )
    assert r.status_code == 422
    assert "sk-never-echo-me" not in r.text


def test_checkpoint_database_prunes_beyond_keep_limit(tmp_path):
    db_file = tmp_path / "journal.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()

    created = [checkpoint_database(db_file, "pre-upgrade", keep=3) for _ in range(5)]
    recovery_dir = tmp_path / "recovery"
    remaining = list(recovery_dir.glob("checkpoint-pre-upgrade-*.db"))
    assert len(remaining) == 3
    assert created[-1] in remaining


def test_ai_settings_url_and_provider_validation(client):
    # Remote plaintext HTTP rejected
    r = client.put("/api/settings/ai", json={"base_url": "http://api.example.com/v1"})
    assert r.status_code == 422

    # Metadata / link-local IP rejected
    r = client.put("/api/settings/ai", json={"base_url": "http://169.254.169.254/latest"})
    assert r.status_code == 422

    # Loopback HTTP (Ollama) allowed
    r = client.put("/api/settings/ai", json={"base_url": "http://127.0.0.1:11434/v1"})
    assert r.status_code == 200

    # Remote HTTPS allowed
    r = client.put("/api/settings/ai", json={"base_url": "https://api.openai.com/v1"})
    assert r.status_code == 200


def test_describe_ai_error_does_not_echo_raw_html():
    exc = ModelHTTPError(
        status_code=500,
        model_name="test-model",
        body="<html><body><h1>Internal Proxy Error: secret-token</h1></body></html>",
    )
    msg = ai_factory.describe_ai_error(exc)
    assert "500" in msg
    assert "<html>" not in msg
    assert "secret-token" not in msg


def test_webhook_ssrf_and_https_validation(client):
    for bad_url in (
        "http://remote.example.com/hook",
        "https://169.254.169.254/hook",
        "http://0.0.0.0/hook",
    ):
        r = client.post(
            "/api/webhooks",
            json={"name": "Bad", "url": bad_url, "secret": "s3cr3t"},
        )
        assert r.status_code == 422, f"expected 422 for {bad_url}"


@pytest.mark.anyio
async def test_caldav_adapter_enforces_max_response_bytes():
    oversized = b"x" * (MAX_CALDAV_RESPONSE_BYTES + 1)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=oversized))
    async with httpx.AsyncClient(transport=transport) as http_client:
        adapter = CalDAVAdapter("https://cal.example.com/dav/", http_client)
        with pytest.raises(ProtocolError, match="size limit"):
            await adapter._request("GET", "https://cal.example.com/dav/event.ics")


def test_ics_import_enforces_max_content_size(client):
    r = client.post(
        "/api/calendar/imports",
        json={
            "target": {"kind": "new", "name": "Too Big"},
            "content": "A" * (MAX_ICS_IMPORT_CHARS + 1),
        },
    )
    assert r.status_code == 422
