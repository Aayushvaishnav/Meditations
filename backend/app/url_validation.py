"""Unified HTTP(S) URL and SSRF validation helpers."""
from __future__ import annotations

from ipaddress import ip_address, ip_network
from urllib.parse import unquote, urlsplit, urlunsplit

_ZERO_NET_V4 = ip_network("0.0.0.0/8")


def is_loopback_host(host: str) -> bool:
    lowered = host.lower()
    if lowered == "localhost":
        return True
    try:
        return ip_address(lowered).is_loopback
    except ValueError:
        return False


def validate_http_url(
    raw_url: str,
    *,
    allow_insecure_http: bool = False,
    allow_loopback_http: bool = True,
    allow_query: bool = False,
    block_link_local: bool = False,
    block_private: bool = False,
    error_message: str = "URL must be HTTP(S) without credentials, query, fragment, or control characters",
    insecure_message: str = "Remote plaintext HTTP URLs are not allowed; use HTTPS",
) -> str:
    """Validate and normalize an HTTP(S) URL with optional SSRF/scheme guards."""
    if not isinstance(raw_url, str) or not raw_url:
        raise ValueError(error_message)
    if any(ord(c) <= 32 or ord(c) == 127 for c in raw_url) or any(
        ord(c) <= 32 or ord(c) == 127 for c in unquote(raw_url)
    ):
        raise ValueError(error_message)
    if "\\" in raw_url or "#" in raw_url or (not allow_query and "?" in raw_url):
        raise ValueError(error_message)

    try:
        parts = urlsplit(raw_url)
        port = parts.port
    except ValueError:
        raise ValueError(error_message) from None

    host = parts.hostname
    if (
        parts.scheme not in {"http", "https"}
        or not host
        or parts.username is not None
        or parts.password is not None
        or parts.fragment
        or (not allow_query and parts.query)
    ):
        raise ValueError(error_message)

    loopback = is_loopback_host(host)
    if parts.scheme == "http" and not allow_insecure_http and not (allow_loopback_http and loopback):
        raise ValueError(insecure_message)

    try:
        addr = ip_address(host)
    except ValueError:
        addr = None

    if addr is not None:
        if block_link_local and (
            addr.is_link_local
            or addr.is_unspecified
            or (addr.version == 4 and addr in _ZERO_NET_V4)
        ):
            raise ValueError("Link-local and unspecified IP addresses are not allowed")
        if block_private and not loopback and (
            addr.is_private or addr.is_multicast or addr.is_reserved
        ):
            raise ValueError("Private or reserved IP addresses are not allowed")

    hostname = host.lower()
    authority = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None:
        authority += f":{port}"
    return urlunsplit((parts.scheme, authority, parts.path or "/", parts.query if allow_query else "", ""))
