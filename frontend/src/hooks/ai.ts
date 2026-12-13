import { useUi } from "@/stores/ui"
import { useChatStore, type ChatMessage } from "@/stores/chat"
import { useCallback, useEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { api } from "@/api/client"
import { sseEvents } from "@/lib/stream"
import { invalidateTasks } from "./task-cache"
import { invalidateTelemetry } from "./invalidation"
import type { Task, AISettingsView, AIConnectionTest, CaptureResult, CitationSource, Briefing, PromptEntry, AiUsageView } from "@/api/types"

export type { ChatMessage }

function useAbortableController() {
  const abortRef = useRef<AbortController | null>(null)
  useEffect(() => () => {
    abortRef.current?.abort()
  }, [])
  const next = useCallback(() => {
    abortRef.current?.abort()
    const ac = new AbortController()
    abortRef.current = ac
    return ac
  }, [])
  const abort = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
  }, [])
  return { next, abort }
}

export function useDecomposeTask() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (taskId: string) => api.post<{ subtasks: Task[]; advice: string }>(`/agents/decompose`, { task_id: taskId }),
    onSuccess: (data) => {
      invalidateTasks(qc)
      toast.success(data.subtasks.length > 0 ? `Added ${data.subtasks.length} subtasks` : "No subtasks suggested", {
        description: data.advice || undefined,
      })
    },
    onError: () => toast.error("AI breakdown failed — is the AI provider reachable?"),
  })
}
export function useAISettings(enabled: boolean) {
  return useQuery({ queryKey: ["ai-settings"], queryFn: ({ signal }) => api.get<AISettingsView>("/settings/ai", { signal }), enabled })
}
export function useSaveAISettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (input: { provider: string; model_name: string; fast_model_name?: string; base_url: string | null; api_key?: string }) =>
      api.put<AISettingsView>("/settings/ai", input),
    onSuccess: (data) => {
      qc.setQueryData(["ai-settings"], data)
      qc.invalidateQueries({ queryKey: ["ai-settings"] })
      toast.success("AI settings saved")
    },
    onError: () => toast.error("Couldn't save AI settings"),
  })
}
export function useResetAISettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.delete<AISettingsView>("/settings/ai"),
    onSuccess: (data) => {
      qc.setQueryData(["ai-settings"], data)
      qc.invalidateQueries({ queryKey: ["ai-settings"] })
      toast.success("Reset to env defaults")
    },
    onError: () => toast.error("Couldn't reset AI settings"),
  })
}
export function useTestAI() {
  return useMutation({
    mutationFn: () => api.post<AIConnectionTest>("/settings/ai/test", {}),
    onError: () => toast.error("Test failed — is the backend running?"),
  })
}
export function useCapture() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (text: string) => api.post<CaptureResult>("/agents/capture", { text }),
    onSuccess: (data) => {
      invalidateTasks(qc)
      qc.invalidateQueries({ queryKey: ["journal"] })
      qc.invalidateQueries({ queryKey: ["journal-status"] })
      qc.invalidateQueries({ queryKey: ["journal-days"] })
      void invalidateTelemetry(qc)
      toast.success(`Captured ${data.tasks.length} task${data.tasks.length === 1 ? "" : "s"}`, {
        description: data.journal_snippet ? "Snippet added to today's journal." : undefined,
      })
    },
    onError: (e) =>
      toast.error("Capture failed", {
        description: e instanceof Error && e.message ? e.message : "Is the AI provider reachable?",
      }),
  })
}

/** Ask-my-second-brain chat: answers stream in with citation sources attached. */
export function useSecondBrainChat() {
  const messages = useChatStore((s) => s.messages)
  const setMessages = useChatStore((s) => s.setMessages)
  const resetStore = useChatStore((s) => s.reset)
  const [pending, setPending] = useState(false)
  const stream = useAbortableController()

  const send = useCallback(
    async (question: string) => {
      const current = useChatStore.getState().messages
      // error bubbles are not real assistant turns — never replay them as context
      const history = current
        .filter((m) => !m.error)
        .map((m) => ({ role: m.role, content: m.content }))
      setPending(true)
      const ac = stream.next()
      // patch by index: an aborted older stream must never touch the new turn
      const answerIdx = current.length + 1
      setMessages((m) => [...m, { role: "user", content: question }, { role: "assistant", content: "" }])
      const patchAt = (patch: Partial<ChatMessage>, allowAborted = false) =>
        setMessages((m) => {
          if ((!allowAborted && ac.signal.aborted) || m[answerIdx]?.role !== "assistant") return m
          const copy = [...m]
          copy[answerIdx] = { ...copy[answerIdx], ...patch }
          return copy
        })
      try {
        for await (const { event, data } of sseEvents("/agents/ask/stream", { question, history }, ac.signal)) {
          const payload = data as { text?: string; message?: string }
          if (event === "partial" && typeof payload.text === "string") patchAt({ content: payload.text })
          else if (event === "sources") patchAt({ sources: data as CitationSource[] })
          else if (event === "error") throw new Error(payload.message ?? "The answer failed.")
        }
      } catch (e) {
        if (ac.signal.aborted) {
          patchAt({ content: "Stopped.", error: true }, true)
        } else {
          patchAt({ content: `⚠ ${e instanceof Error ? e.message : "The answer failed."}`, error: true })
        }
      } finally {
        if (!ac.signal.aborted) setPending(false)
      }
    },
    [setMessages, stream],
  )

  const reset = useCallback(() => {
    stream.abort()
    resetStore()
    setPending(false)
  }, [resetStore, stream])

  return { messages, pending, send, reset }
}

/** The streamed daily review is a DailyReviewOutput, not yet a score row. */
export interface DailyReviewPartial {
  llm_nudge: number
  nudge_rationale: string
  feedback: string
  key_insight: string
  suggested_action_for_tomorrow: string
}

/** Streaming daily review: partials render live (keyed by day); the final one persists server-side. */
export function useDailyRollupStream() {
  const qc = useQueryClient()
  const [partial, setPartial] = useState<{ day: string; output: DailyReviewPartial } | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const stream = useAbortableController()

  async function review(day: string) {
    const ac = stream.next()
    setPending(true)
    setPartial(null)
    setError(null)
    try {
      let done = false
      for await (const { event, data } of sseEvents(`/agents/rollup/daily/stream?day=${day}`, {}, ac.signal)) {
        if (event === "partial") setPartial({ day, output: data as DailyReviewPartial })
        else if (event === "done") {
          const doneData = data as { final_score: number }
          done = true
          setPartial(null)
          qc.invalidateQueries({ queryKey: ["scores-daily", day] })
          qc.invalidateQueries({ queryKey: ["journal-days"] })
          qc.invalidateQueries({ queryKey: ["journal-status", day] })
          qc.invalidateQueries({ queryKey: ["insights"] })
          toast.success(useUi.getState().scoreDisplay === "reflection"
            ? "AI review saved locally"
            : `AI review saved locally; score ${doneData.final_score.toFixed(1)}`)
        } else if (event === "error") throw new Error((data as { message?: string }).message ?? "AI review failed")
      }
      if (!done && !ac.signal.aborted) throw new Error("Review ended before completion. Run the review again to retry.")
    } catch (e) {
      if (ac.signal.aborted) return
      setPartial(null)
      setError(e instanceof Error ? e.message : "AI review failed")
    } finally {
      if (!ac.signal.aborted) setPending(false)
    }
  }

  return { partial, pending, error, review, cancel: stream.abort }
}

/** Streaming morning briefing; only a final server response enables task actions. */
export function useBriefingStream() {
  const [partial, setPartial] = useState<Briefing | null>(null)
  const [status, setStatus] = useState<"idle" | "streaming" | "complete" | "error">("idle")
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const stream = useAbortableController()

  async function generate() {
    const ac = stream.next()
    setPending(true)
    setStatus("streaming")
    setPartial(null)
    setError(null)
    try {
      let done = false
      for await (const { event, data } of sseEvents("/agents/briefing/stream", {}, ac.signal)) {
        if (event === "partial") setPartial(data as Briefing)
        else if (event === "done") {
          setPartial(data as Briefing)
          setStatus("complete")
          done = true
        } else if (event === "error") throw new Error((data as { message?: string }).message ?? "Briefing failed")
      }
      if (!done && !ac.signal.aborted) throw new Error("Briefing ended before completion. Try generating it again.")
    } catch (e) {
      if (ac.signal.aborted) return
      setStatus("error")
      setError(e instanceof Error ? e.message : "Briefing failed")
    } finally {
      if (!ac.signal.aborted) setPending(false)
    }
  }

  return { partial, pending, error, status, generate, cancel: stream.abort }
}
export type AssistAction = "improve" | "continue" | "summarize"

/** Editor assist: streams the proposed markdown into `text`; caller decides accept/discard. */
export function useEditorAssist() {
  const [text, setText] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const stream = useAbortableController()

  async function run(action: AssistAction, source: string): Promise<string | null> {
    const ac = stream.next()
    setPending(true)
    setError(null)
    setText("")
    try {
      let final: string | null = null
      for await (const { event, data } of sseEvents("/agents/assist/stream", { action, text: source }, ac.signal)) {
        const payload = data as { text?: string; message?: string }
        if (event === "partial" && typeof payload.text === "string") setText(payload.text)
        else if (event === "done" && typeof payload.text === "string") {
          final = payload.text
          setText(payload.text)
        } else if (event === "error") throw new Error(payload.message ?? "The assist failed.")
      }
      return final
    } catch (e) {
      if (ac.signal.aborted) return null
      const message = e instanceof Error ? e.message : "The assist failed."
      setError(message)
      setText(null)
      toast.error("AI assist failed", { description: message })
      return null
    } finally {
      if (!ac.signal.aborted) setPending(false)
    }
  }

  const clear = useCallback(() => {
    stream.abort()
    setText(null)
    setError(null)
  }, [stream])

  return { text, pending, error, run, clear }
}

// --- AI settings: prompts + usage ---
export function usePrompts(enabled: boolean) {
  return useQuery({
    queryKey: ["ai-prompts"],
    queryFn: ({ signal }) => api.get<{ prompts: PromptEntry[] }>("/settings/ai/prompts", { signal }),
    enabled,
  })
}
export function useSavePrompts() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (overrides: Record<string, string | null>) =>
      api.put<{ prompts: PromptEntry[] }>("/settings/ai/prompts", { overrides }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ai-prompts"] })
      toast.success("Prompts saved")
    },
    onError: () => toast.error("Couldn't save prompts"),
  })
}
export function useAIUsage(days: number, enabled: boolean) {
  return useQuery({
    queryKey: ["ai-usage", days],
    queryFn: ({ signal }) => api.get<AiUsageView>(`/settings/ai/usage?days=${days}`, { signal }),
    enabled,
  })
}
