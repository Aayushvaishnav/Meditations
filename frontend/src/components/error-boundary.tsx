import { Component, type ErrorInfo, type ReactNode } from "react"
import { AlertTriangle, RotateCcw } from "lucide-react"
import { Button } from "@/components/ui/button"

interface ErrorBoundaryProps {
  children: ReactNode
  scope?: "app" | "section"
  onReset?: () => void
}

interface ErrorBoundaryState {
  error: Error | null
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("ErrorBoundary caught an error:", error, info.componentStack)
  }

  private handleReset = () => {
    this.props.onReset?.()
    this.setState({ error: null })
  }

  private handleReload = () => {
    window.location.reload()
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children

    const isApp = this.props.scope === "app"
    const detail = error.message || "An unexpected error occurred."

    return (
      <div
        role="alert"
        className={
          isApp
            ? "flex min-h-dvh flex-col items-center justify-center bg-background p-6 text-center text-foreground"
            : "flex min-h-0 flex-1 flex-col items-center justify-center p-6 text-center text-foreground"
        }
      >
        <div className="flex max-w-md flex-col items-center gap-4">
          <AlertTriangle className="size-8 text-destructive" aria-hidden="true" />
          <div className="space-y-1">
            <h2 className="text-base font-semibold">
              {isApp ? "Something went wrong" : "This section ran into an error"}
            </h2>
            <p className="text-sm text-muted-foreground">
              {isApp
                ? "The app hit an unexpected problem. You can try recovering or reload the window."
                : "Other sections are still available. You can retry this section or reload the app."}
            </p>
          </div>
          <details className="w-full rounded-lg border border-border bg-muted/30 px-3 py-2 text-left text-xs text-muted-foreground">
            <summary className="cursor-pointer select-none font-medium text-foreground">
              Error details
            </summary>
            <p className="mt-2 break-words font-mono text-[11px]">{detail}</p>
          </details>
          <div className="flex flex-wrap items-center justify-center gap-2">
            <Button variant="outline" size="sm" onClick={this.handleReset}>
              <RotateCcw className="mr-1.5 size-3.5" aria-hidden="true" />
              {isApp ? "Try again" : "Retry section"}
            </Button>
            <Button variant="ghost" size="sm" onClick={this.handleReload}>
              Reload app
            </Button>
          </div>
        </div>
      </div>
    )
  }
}
