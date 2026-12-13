import { useContext, useSyncExternalStore } from "react"
import { AlertTriangle, RefreshCw } from "lucide-react"
import { QueryClientContext } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import {
  getBackendStatus,
  restartBackend,
  subscribeBackendStatus,
} from "@/lib/backend-base"

export function BackendStatusBanner() {
  const { status, error, logDir } = useSyncExternalStore(
    subscribeBackendStatus,
    getBackendStatus,
    getBackendStatus,
  )
  const qc = useContext(QueryClientContext)

  if (status === "dev" || status === "running") return null

  const restarting = status === "restarting"

  async function handleRestart() {
    const info = await restartBackend()
    if (info?.status === "running" && qc) {
      await qc.invalidateQueries()
    }
  }

  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-destructive/30 bg-destructive/10 px-4 py-2 text-xs text-destructive"
    >
      <div className="flex min-w-0 items-center gap-2">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        <div className="min-w-0">
          <span className="font-medium">
            {restarting ? "Restarting local backend…" : "Local backend stopped."}
          </span>
          {error && <span className="ml-1.5 opacity-90">{error}</span>}
          {logDir && (
            <span className="ml-1.5 opacity-75">
              Logs: <code className="font-mono">{logDir}</code>
            </span>
          )}
        </div>
      </div>
      <Button
        size="sm"
        variant="outline"
        className="h-7 text-xs"
        disabled={restarting}
        onClick={handleRestart}
      >
        <RefreshCw className={`mr-1.5 h-3 w-3 ${restarting ? "animate-spin" : ""}`} />
        {restarting ? "Restarting…" : "Restart backend"}
      </Button>
    </div>
  )
}
