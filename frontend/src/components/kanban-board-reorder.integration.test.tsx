// @vitest-environment jsdom
import { act, cleanup, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ReactNode } from "react"
import type { DragEndEvent } from "@dnd-kit/core"
import { api } from "@/api/client"
import type { Task, TaskUpdatePayload } from "@/api/types"
import { qk, useTasks } from "@/hooks/api"
import { KanbanBoard } from "./kanban-board"

const drag = vi.hoisted(() => ({ end: (_event: DragEndEvent) => {} }))

vi.mock("@/api/client", () => ({
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  ApiError: class extends Error {},
}))
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }))
vi.mock("@dnd-kit/core", () => ({
  DndContext: ({ children, onDragEnd }: { children: ReactNode; onDragEnd: typeof drag.end }) => {
    drag.end = onDragEnd
    return children
  },
  DragOverlay: () => null,
  KeyboardSensor: class {},
  PointerSensor: class {},
  useDroppable: () => ({}),
  useSensor: () => ({}),
  useSensors: () => [],
}))
vi.mock("@dnd-kit/sortable", () => ({
  SortableContext: ({ children }: { children: ReactNode }) => children,
  useSortable: () => ({}),
  sortableKeyboardCoordinates: () => {},
  verticalListSortingStrategy: () => {},
}))

function makeTask(id: string, order_index: number): Task {
  return {
    id,
    title: id,
    description: null,
    list_id: "work",
    parent_id: null,
    priority: 0,
    importance: "unassigned",
    urgency: "unassigned",
    status: "todo",
    deadline: { kind: "none" },
    due_date: null,
    estimated_minutes: null,
    actual_minutes: 0,
    recurrence_rule: null,
    recurrence_series_id: null,
    recurrence_occurrence: null,
    tags: [],
    order_index,
    completed_at: null,
    created_at: "2026-11-01T00:00:00",
    updated_at: "2026-11-01T00:00:00",
  }
}

function Harness() {
  const { data = [] } = useTasks()
  return <KanbanBoard tasks={data} scope={{ kind: "list", id: "work" }} />
}

let client: QueryClient
let server: Task[]

beforeEach(() => {
  client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  })
  server = [makeTask("first", 1000), makeTask("second", 2000), makeTask("third", 3000)]
  client.setQueryData(qk.tasks, server)
  vi.mocked(api.get).mockImplementation(async () => [...server].sort((a, b) => a.order_index - b.order_index))
  vi.mocked(api.patch).mockImplementation(async (url, body) => {
    const id = url.split("/").pop()!
    const patch = body as TaskUpdatePayload
    server = server.map(task => (task.id === id ? { ...task, ...patch } : task))
    return server.find(task => task.id === id)!
  })
})

afterEach(() => {
  cleanup()
  client.clear()
  vi.resetAllMocks()
})

describe("KanbanBoard drag reorder persistence", () => {
  it("persists order_index through PATCH and keeps card order across refetch", async () => {
    render(<QueryClientProvider client={client}><Harness /></QueryClientProvider>)

    const titles = () =>
      screen.getAllByRole("checkbox").map(el => el.getAttribute("aria-label")!.split('"')[1])

    expect(titles()).toEqual(["first", "second", "third"])

    act(() => {
      drag.end({
        activatorEvent: new Event("pointerup"),
        collisions: [],
        delta: { x: 0, y: 0 },
        active: { id: "third", data: { current: {} }, rect: { current: { initial: null, translated: null } } },
        over: {
          id: "first",
          disabled: false,
          rect: { top: 0, left: 0, bottom: 100, right: 100, width: 100, height: 100 },
          data: { current: { type: "task" } },
        },
      })
    })

    await waitFor(() => {
      expect(api.patch).toHaveBeenCalledWith("/tasks/third", { order_index: 0 })
    })
    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith("/tasks")
    })
    expect(titles()).toEqual(["third", "first", "second"])
  })
})
