"""Server-sent-event formatting for the streaming AI endpoints.

Wire format per message: `event: <name>\ndata: <json>\n\n`. The frontend
consumes these with a plain fetch + ReadableStream reader (no EventSource,
because we need POST bodies).
"""

from __future__ import annotations

import asyncio
import json

from fastapi.responses import StreamingResponse

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",  # don't buffer when proxied
}
KEEPALIVE_INTERVAL_SECONDS = 15.0


def sse(event: str, data: object) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


async def _with_keepalive(generator, interval: float = KEEPALIVE_INTERVAL_SECONDS):
    """Emit `: keepalive` SSE comments when the upstream stream is idle during retries."""
    aiter = generator.__aiter__()
    pending: asyncio.Task | None = None
    try:
        while True:
            if pending is None:
                pending = asyncio.create_task(aiter.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=interval)
            if not done:
                yield ": keepalive\n\n"
                continue
            task = pending
            pending = None
            try:
                yield task.result()
            except StopAsyncIteration:
                break
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            try:
                await pending
            except BaseException:
                pass
        if hasattr(aiter, "aclose"):
            await aiter.aclose()


def stream_response(generator) -> StreamingResponse:
    return StreamingResponse(
        _with_keepalive(generator),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
