import type { ReactNode } from "react"
import { AlertCircle } from "lucide-react"
import { ApiError } from "@/api/client"
import type { Task } from "@/api/types"
import type { useTasks } from "@/hooks/api"
import { TaskListSkeleton } from "@/components/skeletons"
import { Button } from "@/components/ui/button"

function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window
}

function describeTaskError(error: unknown): { title: string; detail?: string } {
  if (error instanceof ApiError) {
    if (error.status === 0) {
      return {
        title: isTauriRuntime()
          ? "Can't reach the local backend. Try retrying or restarting the app."
          : "Can't reach the API. Is the backend running?",
      }
    }
    return {
      title: `Couldn't load tasks (HTTP ${error.status}).`,
      detail: error.message,
    }
  }
  if (error instanceof Error && error.message) {
    return { title: "Couldn't load tasks.", detail: error.message }
  }
  return {
    title: isTauriRuntime()
      ? "Can't reach the local backend. Try retrying or restarting the app."
      : "Can't reach the API. Is the backend running?",
  }
}

export function TaskQueryBoundary({ query: tasks, children, loading = <TaskListSkeleton /> }: {
  query: ReturnType<typeof useTasks>
  children: (tasks: Task[]) => ReactNode
  loading?: ReactNode
}) {
  if (tasks.isError) {
    const { title, detail } = describeTaskError(tasks.error)
    return (
      <div role="alert" className="flex flex-col items-center gap-3 px-4 pt-24 text-center text-muted-foreground">
        <AlertCircle className="size-8 text-destructive" aria-hidden="true" />
        <p className="text-sm text-foreground">{title}</p>
        {detail && <p className="max-w-md break-words text-xs text-muted-foreground">{detail}</p>}
        <Button variant="outline" size="sm" onClick={() => void tasks.refetch()}>Retry</Button>
      </div>
    )
  }
  if (tasks.isLoading) return loading
  return children(tasks.data ?? [])
}
