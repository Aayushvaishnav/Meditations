import { useCallback, useSyncExternalStore } from "react"

// Browser timers use a signed 32-bit delay; re-arm distant deadlines in chunks.
const MAX_DELAY = 2 ** 31 - 1

interface Entry {
  deadline: number
  onChange: () => void
}

const entries = new Set<Entry>()
let sharedTimer: ReturnType<typeof setTimeout> | undefined
let listenersBound = false

function notifyAndSchedule(): void {
  clearTimeout(sharedTimer)
  sharedTimer = undefined
  const now = Date.now()
  let nextDelay = Infinity
  for (const entry of entries) {
    entry.onChange()
    const remaining = entry.deadline - now + 1
    if (remaining > 0 && remaining < nextDelay) {
      nextDelay = remaining
    }
  }
  if (Number.isFinite(nextDelay)) {
    sharedTimer = setTimeout(notifyAndSchedule, Math.min(nextDelay, MAX_DELAY))
  }
}

function bindGlobalListeners(): void {
  if (listenersBound || typeof window === "undefined") return
  listenersBound = true
  window.addEventListener("focus", notifyAndSchedule)
  document.addEventListener("visibilitychange", notifyAndSchedule)
}

function unbindGlobalListenersIfEmpty(): void {
  if (!listenersBound || entries.size > 0 || typeof window === "undefined") return
  listenersBound = false
  clearTimeout(sharedTimer)
  sharedTimer = undefined
  window.removeEventListener("focus", notifyAndSchedule)
  document.removeEventListener("visibilitychange", notifyAndSchedule)
}

export function useDeadlinePassed(deadline: number | null): boolean {
  const getSnapshot = useCallback(() => deadline !== null && deadline < Date.now(), [deadline])
  const subscribe = useCallback(
    (onChange: () => void) => {
      if (deadline === null) return () => {}
      const entry: Entry = { deadline, onChange }
      entries.add(entry)
      bindGlobalListeners()
      notifyAndSchedule()
      return () => {
        entries.delete(entry)
        unbindGlobalListenersIfEmpty()
      }
    },
    [deadline],
  )
  return useSyncExternalStore(subscribe, getSnapshot, () => false)
}
