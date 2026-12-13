"""Durable at-least-once HTTP delivery; serializes configuration and sends."""

import asyncio
import hashlib
import hmac
import logging
import time
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from sqlalchemy import delete, select

from app.credentials import CredentialStore, OSCredentialStore, database_namespace_hash
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession
from app.models import WebhookDelivery, WebhookEndpoint, utc_now

logger = logging.getLogger(__name__)
MAX_WEBHOOK_ATTEMPTS = 10
WEBHOOK_POLL_INTERVAL_SECONDS = 5.0


class Service:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        store: CredentialStore,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.sessions = sessions
        self.store = store
        self.transport = transport
        self.lock = asyncio.Lock()
        self._wake = asyncio.Event()

    def notify(self) -> None:
        """Wake the delivery loop early when new deliveries are enqueued."""
        self._wake.set()

    async def tick(self) -> None:
        cutoff = utc_now() - timedelta(days=30)
        async with self.sessions() as session:
            await session.execute(
                delete(WebhookDelivery).where(
                    WebhookDelivery.state.in_(["delivered", "cancelled"]),
                    WebhookDelivery.created_at < cutoff,
                )
            )
            await session.commit()
            identifiers = (
                await session.scalars(
                    select(WebhookDelivery.id)
                    .where(
                        WebhookDelivery.state == "pending",
                        WebhookDelivery.next_attempt_at <= utc_now(),
                    )
                    .order_by(WebhookDelivery.created_at, WebhookDelivery.id)
                )
            ).all()
        for identifier in identifiers:
            await self.deliver(identifier)

    async def deliver(self, identifier: str) -> None:
        # Phase A: short DB transaction to claim due delivery and persist attempt count
        async with self.lock:
            async with self.sessions() as session:
                delivery = await session.get(WebhookDelivery, identifier)
                if (
                    delivery is None
                    or delivery.state != "pending"
                    or delivery.next_attempt_at > utc_now()
                ):
                    return
                endpoint = await session.get(WebhookEndpoint, delivery.endpoint_id)
                if not endpoint or not endpoint.enabled:
                    delivery.state = "cancelled"
                    await session.commit()
                    return
                # Persist attempts before sending; interruption keeps the same event pending
                delivery.attempts += 1
                attempts = delivery.attempts
                endpoint_id = endpoint.id
                endpoint_url = endpoint.url
                event_id = delivery.event_id
                payload = delivery.payload
                await session.commit()

        # Phase B: keyring lookup + outbound HTTP completely outside DB session and lock
        outcome_state: str | None = None
        last_error: str | None = None
        try:
            credentials = await self.store.get("webhook:" + endpoint_id)
            if credentials is None:
                raise ValueError("missing credential")
            timestamp = str(int(time.time()))
            body = payload.encode()
            signature = hmac.new(
                credentials.password.encode(),
                timestamp.encode() + b"." + body,
                hashlib.sha256,
            ).hexdigest()
            async with httpx.AsyncClient(
                transport=self.transport,
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(10.0),
            ) as client:
                response = await client.post(
                    endpoint_url,
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Journal-Timestamp": timestamp,
                        "X-Journal-Signature": "sha256=" + signature,
                        "X-Journal-Event-Id": event_id,
                    },
                )
            if 200 <= response.status_code < 300:
                outcome_state = "delivered"
                last_error = None
            else:
                last_error = "Endpoint returned HTTP " + str(response.status_code)
                if response.status_code < 500 and response.status_code not in (408, 425, 429):
                    outcome_state = "failed"
        except Exception:
            last_error = "Delivery unavailable; check endpoint and credential store"

        if outcome_state is None and attempts >= MAX_WEBHOOK_ATTEMPTS:
            outcome_state = "failed"

        # Phase C: short DB transaction to record delivery outcome
        async with self.lock:
            async with self.sessions() as session:
                delivery = await session.get(WebhookDelivery, identifier)
                if delivery is None or delivery.state != "pending":
                    return
                if outcome_state is not None:
                    delivery.state = outcome_state
                delivery.last_error = last_error
                delivery.next_attempt_at = utc_now() + timedelta(
                    seconds=min(3600, 2 ** min(delivery.attempts, 12))
                )
                await session.commit()


def create_service(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession]
) -> Service:
    namespace = "webhook:" + database_namespace_hash(engine)
    return Service(
        sessions,
        OSCredentialStore(
            namespace,
            namespace_prefix="Journal/Webhooks",
            legacy_namespace_prefix="Journal/CalDAV",
        ),
    )


async def serve(service: Service) -> None:
    while True:
        try:
            await asyncio.wait_for(service._wake.wait(), timeout=WEBHOOK_POLL_INTERVAL_SECONDS)
            service._wake.clear()
        except TimeoutError:
            pass
        try:
            await service.tick()
        except Exception:
            # Durable pending rows remain eligible after database availability returns
            logger.exception("Webhook delivery pass failed; pending rows will retry")
            continue
