from __future__ import annotations

from app.config import get_app_settings
from app.main import app


def test_bearer_token_enforced_on_api_routes(client, monkeypatch):
    monkeypatch.setenv("JOURNAL_API_TOKEN", "s3cr3t-launch-token")
    get_app_settings.cache_clear()

    # /api/health stays open for sidecar readiness checks
    assert client.get("/api/health").status_code == 200

    # Missing token -> 401
    res = client.get("/api/tasks")
    assert res.status_code == 401
    assert res.headers.get("www-authenticate") == "Bearer"

    # Wrong token -> 401
    res = client.get("/api/tasks", headers={"Authorization": "Bearer wrong"})
    assert res.status_code == 401

    # Valid token -> 200
    res = client.get("/api/tasks", headers={"Authorization": "Bearer s3cr3t-launch-token"})
    assert res.status_code == 200

    # OPTIONS preflight allowed without token
    res = client.options(
        "/api/tasks",
        headers={
            "Origin": "tauri://localhost",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert res.status_code == 200


def test_host_header_validation_blocks_dns_rebinding(client):
    res = client.get("/api/health", headers={"Host": "evil.example"})
    assert res.status_code == 400

    res = client.get("/api/health", headers={"Host": "evil.example:8000"})
    assert res.status_code == 400

    for valid_host in ("127.0.0.1", "127.0.0.1:8747", "localhost:8000", "[::1]:8000", "testserver"):
        ok = client.get("/api/health", headers={"Host": valid_host})
        assert ok.status_code == 200, f"expected 200 for Host={valid_host}"


def test_csrf_sec_fetch_site_blocks_cross_site_mutations_in_dev_mode(client, monkeypatch):
    monkeypatch.delenv("JOURNAL_API_TOKEN", raising=False)
    get_app_settings.cache_clear()

    # External site attempting no-cors POST -> 403
    res = client.post(
        "/api/tasks",
        json={"title": "csrf"},
        headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
    )
    assert res.status_code == 403

    # Missing Origin with Sec-Fetch-Site: cross-site -> 403
    res = client.post(
        "/api/tasks",
        json={"title": "csrf"},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert res.status_code == 403

    # Local dev frontend (localhost:5173 -> 127.0.0.1:8000) allowed
    res = client.post(
        "/api/tasks",
        json={"title": "local dev"},
        headers={"Sec-Fetch-Site": "cross-site", "Origin": "http://localhost:5173"},
    )
    assert res.status_code == 201


def test_authenticated_tauri_webview_cross_site_post_allowed(client, monkeypatch):
    monkeypatch.setenv("JOURNAL_API_TOKEN", "webview-token")
    get_app_settings.cache_clear()

    res = client.post(
        "/api/tasks",
        json={"title": "from tauri"},
        headers={
            "Authorization": "Bearer webview-token",
            "Sec-Fetch-Site": "cross-site",
            "Origin": "tauri://localhost",
        },
    )
    assert res.status_code == 201


def test_cors_prod_mode_disallows_localhost_origins(client, monkeypatch):
    monkeypatch.setenv("JOURNAL_ALLOW_LOCALHOST_CORS", "false")
    get_app_settings.cache_clear()

    res = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert res.status_code == 200
    assert "access-control-allow-origin" not in res.headers

    for origin in ("tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"):
        res = client.get("/api/health", headers={"Origin": origin})
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == origin


def test_internal_shutdown_endpoint(client, monkeypatch):
    monkeypatch.setenv("JOURNAL_API_TOKEN", "shutdown-token")
    get_app_settings.cache_clear()

    # Inactive outside sidecar mode -> 404 (still auth-protected first)
    assert client.post("/api/internal/shutdown").status_code == 401
    assert (
        client.post(
            "/api/internal/shutdown",
            headers={"Authorization": "Bearer shutdown-token"},
        ).status_code
        == 404
    )

    called = False

    def _trigger() -> None:
        nonlocal called
        called = True

    app.state.request_shutdown = _trigger
    try:
        res = client.post(
            "/api/internal/shutdown",
            headers={"Authorization": "Bearer shutdown-token"},
        )
        assert res.status_code == 200
        assert called is True
    finally:
        delattr(app.state, "request_shutdown")
