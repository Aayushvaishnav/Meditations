import { backendAuthHeaders, backendBase, isBackendStopped } from "@/lib/backend-base"

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function formatErrorDetail(detail: unknown): string | null {
  if (typeof detail === "string") return detail
  if (Array.isArray(detail) && detail.length > 0) {
    const parts = detail
      .map((item) => {
        if (typeof item === "string") return item
        if (item && typeof item === "object") {
          const obj = item as { loc?: unknown[]; msg?: unknown }
          const loc = Array.isArray(obj.loc)
            ? obj.loc.filter((seg) => seg !== "body").join(".")
            : ""
          const msg = typeof obj.msg === "string" ? obj.msg : ""
          if (loc && msg) return `${loc}: ${msg}`
          return msg || loc
        }
        return ""
      })
      .filter(Boolean)
    if (parts.length > 0) return parts.join("; ")
  }
  return null
}

async function requestResponse(path: string, init?: RequestInit): Promise<Response> {
  if (isBackendStopped()) {
    throw new ApiError(0, "Local backend is stopped. Restart it from the status banner.")
  }
  const base = backendBase()
  let res: Response
  try {
    res = await fetch(`${base}/api${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...backendAuthHeaders(),
        ...(init?.headers ?? {}),
      },
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err
    }
    throw new ApiError(0, "Cannot reach the API. Is the backend running?")
  }
  if (!res.ok) {
    const text = await res.text().catch(() => "")
    let message = text || `${res.status} ${res.statusText}`
    try {
      // FastAPI error envelope: {"detail": "..." | [{loc, msg, type}, ...]}
      const parsed = JSON.parse(text)
      const formatted = formatErrorDetail(parsed?.detail)
      if (formatted) message = formatted
    } catch {
      // non-JSON body — keep the raw text
    }
    throw new ApiError(res.status, message)
  }
  return res
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await requestResponse(path, init)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export interface RequestOptions {
  signal?: AbortSignal
}

export const api = {
  download: async (path: string, body?: unknown, options?: RequestOptions): Promise<Blob> => {
    const res = await requestResponse(path, {
      method: "POST",
      signal: options?.signal,
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
    return res.blob()
  },
  get: <T>(path: string, options?: RequestOptions) =>
    request<T>(path, options?.signal ? { signal: options.signal } : undefined),
  post: <T>(path: string, body: unknown, options?: RequestOptions) =>
    request<T>(path, { method: "POST", body: JSON.stringify(body), signal: options?.signal }),
  patch: <T>(path: string, body: unknown, options?: RequestOptions) =>
    request<T>(path, { method: "PATCH", body: JSON.stringify(body), signal: options?.signal }),
  put: <T>(path: string, body: unknown, options?: RequestOptions) =>
    request<T>(path, { method: "PUT", body: JSON.stringify(body), signal: options?.signal }),
  delete: <T>(path: string, options?: RequestOptions) =>
    request<T>(path, { method: "DELETE", signal: options?.signal }),
}
