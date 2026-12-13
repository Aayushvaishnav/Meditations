import { MotionConfig } from "framer-motion"
import { FocusTimer } from "@/components/focus-timer"
import { CommandPalette } from "@/components/command-palette"
import { Sidebar } from "@/components/sidebar"
import { useResumeCalendarReconciliation } from "@/hooks/api"
import { THEMES, useUi } from "@/stores/ui"
import { lazy, Suspense, useEffect } from "react"
import { listen } from "@tauri-apps/api/event"
import { SectionLoading } from "@/components/section-loading"
import { ErrorBoundary } from "@/components/error-boundary"
import { BackendStatusBanner } from "@/components/backend-status-banner"
import { TasksView } from "@/components/tasks-view"

const MatrixSection = lazy(() => import("@/components/matrix-section").then((m) => ({ default: m.MatrixSection })))
const JournalView = lazy(() => import("@/components/journal-editor").then((m) => ({ default: m.JournalView })))
const InsightsView = lazy(() => import("@/components/insights").then((m) => ({ default: m.InsightsView })))
const SecondBrain = lazy(() => import("@/components/second-brain").then((m) => ({ default: m.SecondBrain })))
const SettingsView = lazy(() => import("@/components/settings").then((m) => ({ default: m.SettingsView })))

export default function App() {
  const theme = useUi((s) => s.theme)
  useEffect(() => {
    const root = document.documentElement
    const meta = THEMES.find((t) => t.id === theme)
    root.classList.toggle("dark", meta?.dark ?? true)
    root.classList.toggle("light", theme === "light")
    for (const t of THEMES) {
      root.classList.toggle(`theme-${t.id}`, theme === t.id)
    }
  }, [theme])

  const section = useUi((s) => s.section)
  const setSection = useUi((s) => s.setSection)
  useResumeCalendarReconciliation() // app resume triggers one calendar reconciliation pass

  useEffect(() => {
    if (typeof window === "undefined" || !("__TAURI_INTERNALS__" in window)) return
    let unlisten: (() => void) | undefined
    listen("focus-quick-add", () => {
      setSection("tasks")
      window.setTimeout(() => {
        document.getElementById("quick-add-input")?.focus()
      }, 50)
    })
      .then((fn) => {
        unlisten = fn
      })
      .catch(() => {})
    return () => {
      unlisten?.()
    }
  }, [setSection])

  return (
    <MotionConfig reducedMotion="user">
      <div className="flex h-dvh flex-col overflow-hidden text-foreground">
        <BackendStatusBanner />
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden md:flex-row">
          <Sidebar />
          <ErrorBoundary key={section} scope="section">
            <Suspense key={section} fallback={<SectionLoading section={section} />}>
              {section === "journal" ? (
                <JournalView />
              ) : section === "second_brain" ? (
                <SecondBrain />
              ) : section === "insights" ? (
                <InsightsView />
              ) : section === "settings" ? (
                <SettingsView />
              ) : section === "matrix" ? (
                <MatrixSection />
              ) : (
                <TasksView />
              )}
            </Suspense>
          </ErrorBoundary>
          <FocusTimer />
          <CommandPalette />
        </div>
      </div>
    </MotionConfig>
  )
}
