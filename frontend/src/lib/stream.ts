/** Minimal SSE-over-fetch client for the streaming AI endpoints.
 *
 * Uses a plain POST + ReadableStream (EventSource can't send bodies).
 * Yields {event, data} pairs with data parsed as JSON; `signal` aborts.
 */
import { ApiError } from "@/api/client"
import { backendAuthHeaders, backendBase, isBackendStopped } from "@/lib/backend-base"

export interface SseFrame {
  event: string
  data: unknown
}

export async function* sseEvents(
  path: string,
  body: unknown,
  signal?: AbortSignal,
): AsyncGenerator<SseFrame> {
  if (isBackendStopped()) {
    throw new ApiError(0, "Local backend is stopped. Restart it from the status banner.")
  }
  let res: Response
  try {
    res = await fetch(`${backendBase()}/api${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...backendAuthHeaders(),
      },
      body: JSON.stringify(body),
      signal,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err
    throw new ApiError(0, "Cannot reach the API. Is the backend running?")
  }
  if (!res.ok || !res.body) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const parsed = await res.json()
      if (typeof parsed?.detail === "string") detail = parsed.detail
    } catch {
      // non-JSON error body
    }
    throw new ApiError(res.status, detail)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ""
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) {
        buffer += decoder.decode()
        break
      }
      buffer += decoder.decode(value, { stream: true })
      let idx
      while ((idx = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 2)
        const parsed = parseFrame(frame)
        if (parsed) yield parsed
      }
    }
    if (buffer.trim()) {
      const parsed = parseFrame(buffer)
      if (parsed) yield parsed
    }
  } finally {
    await reader.cancel().catch(() => {}) // never leak the body when the consumer breaks early
  }
}

function parseFrame(frame: string): SseFrame | null {
  let event = "message"
  const dataLines: string[] = []
  for (const rawLine of frame.split(/\r?\n/)) {
    if (!rawLine || rawLine.startsWith(":")) continue // SSE comment / keepalive
    if (rawLine.startsWith("event:")) event = rawLine.slice(6).trim()
    else if (rawLine.startsWith("data:")) {
      const val = rawLine.slice(5)
      dataLines.push(val.startsWith(" ") ? val.slice(1) : val)
    }
  }
  if (dataLines.length === 0) return null
  const payload = dataLines.join("\n")
  try {
    return { event, data: JSON.parse(payload) as unknown }
  } catch {
    return null
  }
}
