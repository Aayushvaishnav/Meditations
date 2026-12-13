import { invoke } from "@tauri-apps/api/core"
import { listen } from "@tauri-apps/api/event"

declare global {
  interface Window {
    /** Set when running under Tauri with a live sidecar; see resolveBackendBase(). */
    __BACKEND_BASE__?: string
  }
}

export type BackendRuntimeStatus = "dev" | "running" | "restarting" | "stopped"

export interface BackendConnectionInfo {
  port: number | null
  token: string | null
  status: BackendRuntimeStatus
  error: string | null
  log_dir: string | null
}

export interface BackendStatusSnapshot {
  status: BackendRuntimeStatus
  error: string | null
  logDir: string | null
}

const DEFAULT_BASE = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000"

let apiToken: string | null = null
let tauriManaged = false
let listenerAttached = false
let snapshot: BackendStatusSnapshot = {
  status: "dev",
  error: null,
  logDir: null,
}
const listeners = new Set<() => void>()

function emitSnapshot(next: BackendStatusSnapshot): void {
  if (
    snapshot.status === next.status &&
    snapshot.error === next.error &&
    snapshot.logDir === next.logDir
  ) {
    return
  }
  snapshot = next
  for (const fn of listeners) fn()
}

function applyConnection(info: BackendConnectionInfo): void {
  if (info.status === "dev") {
    tauriManaged = false
    apiToken = null
    if (typeof window !== "undefined") delete window.__BACKEND_BASE__
    emitSnapshot({ status: "dev", error: null, logDir: info.log_dir })
    return
  }

  tauriManaged = true
  if (info.status === "running" && info.port) {
    apiToken = info.token
    if (typeof window !== "undefined") {
      window.__BACKEND_BASE__ = `http://127.0.0.1:${info.port}`
    }
    emitSnapshot({ status: "running", error: null, logDir: info.log_dir })
  } else {
    apiToken = null
    if (typeof window !== "undefined") delete window.__BACKEND_BASE__
    emitSnapshot({
      status: info.status === "restarting" ? "restarting" : "stopped",
      error: info.error,
      logDir: info.log_dir,
    })
  }
}

/** Called once before React mounts: under Tauri, query sidecar connection
 * info (port + per-launch bearer token) and subscribe to lifecycle updates. */
export async function resolveBackendBase(): Promise<void> {
  if (typeof window === "undefined") return
  if (!("__TAURI_INTERNALS__" in window)) return

  if (!listenerAttached) {
    listenerAttached = true
    listen<BackendConnectionInfo>("backend-status", (event) => {
      applyConnection(event.payload)
    }).catch(() => {
      listenerAttached = false
    })
  }

  try {
    const info = await invoke<BackendConnectionInfo>("backend_connection")
    applyConnection(info)
    return
  } catch {
    // Fallback for older shells exposing only backend_port
  }

  try {
    const port = await invoke<number | null>("backend_port")
    if (port) {
      tauriManaged = true
      window.__BACKEND_BASE__ = `http://127.0.0.1:${port}`
      emitSnapshot({ status: "running", error: null, logDir: null })
    }
  } catch {
    // shell without a sidecar — keep the default
  }
}

/** Sync base URL for fetch calls; must run after resolveBackendBase(). */
export function backendBase(): string {
  if (typeof window === "undefined") return DEFAULT_BASE
  if (window.__BACKEND_BASE__) return window.__BACKEND_BASE__
  if (tauriManaged) return ""
  return DEFAULT_BASE
}

/** True when a packaged Tauri shell manages the backend and it is not running. */
export function isBackendStopped(): boolean {
  return tauriManaged && snapshot.status !== "running"
}

/** Authorization header for per-launch sidecar bearer auth (module-private token). */
export function backendAuthHeaders(): Record<string, string> {
  return apiToken ? { Authorization: `Bearer ${apiToken}` } : {}
}

export function getBackendStatus(): BackendStatusSnapshot {
  return snapshot
}

export function subscribeBackendStatus(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export async function restartBackend(): Promise<BackendConnectionInfo | null> {
  if (typeof window === "undefined" || !("__TAURI_INTERNALS__" in window)) {
    return null
  }
  emitSnapshot({ ...snapshot, status: "restarting", error: null })
  try {
    const info = await invoke<BackendConnectionInfo>("restart_backend")
    applyConnection(info)
    return info
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err)
    emitSnapshot({ ...snapshot, status: "stopped", error: message })
    return null
  }
}
