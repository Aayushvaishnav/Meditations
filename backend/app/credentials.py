"""Shared OS-backed credential and secret storage; no silent plaintext fallback."""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol, TypeVar
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncEngine


class CredentialStoreError(Exception):
    """Credential storage is unavailable or its data is invalid."""


@dataclass(frozen=True)
class Credentials:
    username: str = field(repr=False)
    password: str = field(repr=False)
    auth_type: Literal["basic", "digest"]

    def __post_init__(self) -> None:
        if (
            not isinstance(self.username, str)
            or not isinstance(self.password, str)
            or self.auth_type not in ("basic", "digest")
        ):
            raise CredentialStoreError("Invalid credentials")


class CredentialStore(Protocol):
    async def get(self, connection_id: str) -> Credentials | None: ...
    async def put(self, connection_id: str, credentials: Credentials) -> None: ...
    async def delete(self, connection_id: str) -> None: ...


class SecretStore(Protocol):
    async def get_secret(self, key: str) -> str | None: ...
    async def put_secret(self, key: str, value: str) -> None: ...
    async def delete_secret(self, key: str) -> None: ...


class KeyringBackend(Protocol):
    def get_password(self, service: str, username: str) -> str | None: ...
    def set_password(self, service: str, username: str, password: str) -> None: ...
    def delete_password(self, service: str, username: str) -> None: ...


# Select one platform vault; never invoke plugin/chainer selection or fall back
_OS_BACKENDS = {
    "linux": ("keyring.backends.SecretService", "Keyring"),
    "darwin": ("keyring.backends.macOS", "Keyring"),
    "win32": ("keyring.backends.Windows", "WinVaultKeyring"),
}


def _select_backend() -> KeyringBackend:
    try:
        module, name = _OS_BACKENDS[sys.platform]
        cls = getattr(importlib.import_module(module), name)
        if cls.priority > 0:
            return cls()
    except Exception:
        pass
    raise CredentialStoreError("OS credential store unavailable") from None


def database_namespace_hash(engine: AsyncEngine) -> str:
    """Stable per-database hash for scoping OS keyring entries."""
    database = engine.url.database
    identity = (
        str(Path(database).resolve())
        if database not in (None, "", ":memory:")
        else str(uuid4())
    )
    return hashlib.sha256(identity.encode()).hexdigest()


T = TypeVar("T")


async def _run(operation: Callable[[], T]) -> T:
    worker = asyncio.create_task(asyncio.to_thread(operation))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        # Threads cannot be cancelled; drain before lifecycle cleanup proceeds
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not worker.cancelled():
            worker.exception()
        raise
    except Exception:
        raise CredentialStoreError("OS credential operation failed") from None


class OSSecretStore:
    """Plain string secret store backed by the OS keyring."""

    def __init__(
        self,
        namespace_prefix: str,
        database_namespace: str,
        *,
        backend_factory: Callable[[], KeyringBackend] = _select_backend,
    ) -> None:
        if not isinstance(namespace_prefix, str) or not namespace_prefix.strip():
            raise CredentialStoreError("Namespace prefix required")
        if not isinstance(database_namespace, str) or not database_namespace.strip():
            raise CredentialStoreError("Database namespace required")
        self._service = f"{namespace_prefix.rstrip('/')}/{database_namespace}"
        self._backend_factory = backend_factory

    async def get_secret(self, key: str) -> str | None:
        def read() -> str | None:
            return self._backend_factory().get_password(self._service, key)

        return await _run(read)

    async def put_secret(self, key: str, value: str) -> None:
        def write() -> None:
            self._backend_factory().set_password(self._service, key, value)

        await _run(write)

    async def delete_secret(self, key: str) -> None:
        def remove() -> None:
            backend = self._backend_factory()
            if backend.get_password(self._service, key) is None:
                return
            backend.delete_password(self._service, key)

        await _run(remove)


class OSCredentialStore:
    """Structured username/password/auth_type store with optional legacy read-fallback."""

    def __init__(
        self,
        database_namespace: str,
        *,
        namespace_prefix: str = "Journal/CalDAV",
        legacy_namespace_prefix: str | None = None,
        backend_factory: Callable[[], KeyringBackend] = _select_backend,
    ) -> None:
        if not isinstance(database_namespace, str) or not database_namespace.strip():
            raise CredentialStoreError("Database namespace required")
        if not isinstance(namespace_prefix, str) or not namespace_prefix.strip():
            raise CredentialStoreError("Namespace prefix required")
        self._service = f"{namespace_prefix.rstrip('/')}/{database_namespace}"
        self._legacy_service = (
            f"{legacy_namespace_prefix.rstrip('/')}/{database_namespace}"
            if legacy_namespace_prefix
            else None
        )
        self._backend_factory = backend_factory

    @staticmethod
    def _decode(blob: str) -> Credentials:
        data = json.loads(blob)
        if (
            not isinstance(data, dict)
            or set(data) != {"version", "username", "password", "auth_type"}
            or type(data["version"]) is not int
            or data["version"] != 1
        ):
            raise CredentialStoreError("Invalid stored credentials")
        return Credentials(data["username"], data["password"], data["auth_type"])

    async def get(self, connection_id: str) -> Credentials | None:
        def read() -> Credentials | None:
            backend = self._backend_factory()
            blob = backend.get_password(self._service, connection_id)
            if blob is not None:
                return self._decode(blob)
            if self._legacy_service is not None:
                legacy_blob = backend.get_password(self._legacy_service, connection_id)
                if legacy_blob is not None:
                    creds = self._decode(legacy_blob)
                    # Lazy migration to the new namespace
                    try:
                        backend.set_password(self._service, connection_id, legacy_blob)
                        backend.delete_password(self._legacy_service, connection_id)
                    except Exception:
                        pass
                    return creds
            return None

        return await _run(read)

    async def put(self, connection_id: str, credentials: Credentials) -> None:
        def write() -> None:
            blob = json.dumps(
                {
                    "version": 1,
                    "username": credentials.username,
                    "password": credentials.password,
                    "auth_type": credentials.auth_type,
                }
            )
            backend = self._backend_factory()
            backend.set_password(self._service, connection_id, blob)
            if self._legacy_service is not None:
                try:
                    if backend.get_password(self._legacy_service, connection_id) is not None:
                        backend.delete_password(self._legacy_service, connection_id)
                except Exception:
                    pass

        await _run(write)

    async def delete(self, connection_id: str) -> None:
        def remove() -> None:
            backend = self._backend_factory()
            if backend.get_password(self._service, connection_id) is not None:
                # PasswordDeleteError also represents denied/locked deletion; do not swallow it
                backend.delete_password(self._service, connection_id)
            if self._legacy_service is not None:
                if backend.get_password(self._legacy_service, connection_id) is not None:
                    backend.delete_password(self._legacy_service, connection_id)

        await _run(remove)
