// @vitest-environment jsdom
import { useState } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { ApiError } from "@/api/client"
import type { useTasks } from "@/hooks/api"
import { ErrorBoundary } from "./error-boundary"
import { TaskQueryBoundary } from "./task-query-boundary"

function Crasher({ shouldThrow }: { shouldThrow: boolean }) {
  if (shouldThrow) throw new Error("Boom in section")
  return <div>Recovered content</div>
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  delete (window as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__
})

describe("ErrorBoundary", () => {
  it("catches render errors, shows details, and recovers on retry", () => {
    vi.spyOn(console, "error").mockImplementation(() => {})
    function Wrapper() {
      const [broken, setBroken] = useState(true)
      return (
        <ErrorBoundary scope="section" onReset={() => setBroken(false)}>
          <Crasher shouldThrow={broken} />
        </ErrorBoundary>
      )
    }

    render(<Wrapper />)
    expect(screen.getByRole("alert")).toBeTruthy()
    expect(screen.getByText("This section ran into an error")).toBeTruthy()
    expect(screen.getByText("Boom in section")).toBeTruthy()

    fireEvent.click(screen.getByRole("button", { name: "Retry section" }))
    expect(screen.getByText("Recovered content")).toBeTruthy()
  })

  it("resets when keyed by section", () => {
    vi.spyOn(console, "error").mockImplementation(() => {})
    const { rerender } = render(
      <ErrorBoundary key="journal" scope="section">
        <Crasher shouldThrow />
      </ErrorBoundary>,
    )
    expect(screen.getByRole("alert")).toBeTruthy()

    rerender(
      <ErrorBoundary key="tasks" scope="section">
        <Crasher shouldThrow={false} />
      </ErrorBoundary>,
    )
    expect(screen.getByText("Recovered content")).toBeTruthy()
  })
})

describe("TaskQueryBoundary", () => {
  function queryWith(overrides: Partial<ReturnType<typeof useTasks>>): ReturnType<typeof useTasks> {
    return {
      data: undefined,
      isLoading: false,
      isError: true,
      error: null,
      refetch: vi.fn(),
      ...overrides,
    } as ReturnType<typeof useTasks>
  }

  it("distinguishes server errors and shows the error message", () => {
    const refetch = vi.fn()
    render(
      <TaskQueryBoundary query={queryWith({ error: new ApiError(500, "Database locked"), refetch })}>
        {() => <div>Tasks</div>}
      </TaskQueryBoundary>,
    )
    expect(screen.getByRole("alert")).toBeTruthy()
    expect(screen.getByText("Couldn't load tasks (HTTP 500).")).toBeTruthy()
    expect(screen.getByText("Database locked")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Retry" }))
    expect(refetch).toHaveBeenCalledTimes(1)
  })

  it("omits port 8000 copy for network errors under Tauri", () => {
    ;(window as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {}
    render(
      <TaskQueryBoundary query={queryWith({ error: new ApiError(0, "Cannot reach the API") })}>
        {() => <div>Tasks</div>}
      </TaskQueryBoundary>,
    )
    const alert = screen.getByRole("alert")
    expect(alert.textContent).not.toContain("8000")
    expect(alert.textContent).toContain("local backend")
  })

  it("shows API reachability copy outside Tauri without hardcoded port 8000", () => {
    render(
      <TaskQueryBoundary query={queryWith({ error: new ApiError(0, "Cannot reach the API") })}>
        {() => <div>Tasks</div>}
      </TaskQueryBoundary>,
    )
    expect(screen.getByText("Can't reach the API. Is the backend running?")).toBeTruthy()
  })
})
