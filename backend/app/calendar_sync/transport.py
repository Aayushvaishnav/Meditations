"""Credential-scoped CalDAV clients; no environment authentication or proxies."""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx

from app.url_validation import validate_http_url

from .adapter import CalDAVAdapter

if TYPE_CHECKING:
    from .credentials import Credentials

CALDAV_TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=15.0, pool=10.0)


def normalize_server_url(server_url: str, *, allow_insecure_http: bool = False) -> str:
    """Validate a server URL; remote plaintext requires explicit caller consent."""
    return validate_http_url(
        server_url,
        allow_insecure_http=allow_insecure_http,
        allow_loopback_http=True,
        allow_query=False,
        error_message="CalDAV server URL must be HTTP(S), without credentials, query, fragment, or controls",
        insecure_message="Remote plaintext CalDAV requires explicit permission",
    )


def same_origin(first: str, second: str) -> bool:
    """Compare validated URL origins, including effective default ports."""
    def origin(value: str) -> tuple[str, str | None, int]:
        parts = urlsplit(normalize_server_url(value, allow_insecure_http=True))
        port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
        return parts.scheme, parts.hostname, port

    return origin(first) == origin(second)


@asynccontextmanager
async def open_adapter(
    server_url: str,
    credentials: "Credentials",
    *,
    allow_insecure_http: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[CalDAVAdapter]:
    """Yield an authenticated adapter; close its isolated client on every exit."""
    url = normalize_server_url(server_url, allow_insecure_http=allow_insecure_http)
    auth_classes = {"basic": httpx.BasicAuth, "digest": httpx.DigestAuth}
    if credentials.auth_type not in auth_classes:
        raise ValueError("Unsupported CalDAV authentication type")
    auth = auth_classes[credentials.auth_type](credentials.username, credentials.password)
    async with httpx.AsyncClient(
        auth=auth, trust_env=False, follow_redirects=False, timeout=CALDAV_TIMEOUT,
        verify=True, transport=transport,
    ) as client:
        yield CalDAVAdapter(url, client)
