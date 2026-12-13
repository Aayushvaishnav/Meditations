import { useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import type { Task, TaskList, TaskStatus } from "@/api/types"
import { useUpdateTask } from "@/hooks/api"
import { BulkSelectionContext as Context, type BulkContext } from "@/hooks/bulk-selection"
import { Button } from "@/components/ui/button"
import { bulkTaskPatch, describeBulkAction, selectableTasks, type BulkTaskAction } from "@/lib/bulk-tasks"

type Failure = { id: string; title: string; message: string }
type Confirmation = { action: BulkTaskAction; ids: string[]; recurring: boolean }

const EMPTY_SELECTION = new Set<string>()

type BulkState = {
  resetKey: string | undefined
  active: boolean
  selected: Set<string>
  pending: boolean
}

export function BulkTasksProvider({ tasks, eligible, lists, resetKey, children }: {
  tasks: Task[]; eligible: Task[]; lists: TaskList[]; resetKey?: string; children: ReactNode
}) {
  const [state, setState] = useState<BulkState>(() => ({
    resetKey,
    active: false,
    selected: new Set<string>(),
    pending: false,
  }))

  if (state.resetKey !== resetKey) {
    setState({ resetKey, active: false, selected: new Set<string>(), pending: false })
  }

  const active = state.resetKey === resetKey ? state.active : false
  const selected = state.resetKey === resetKey ? state.selected : EMPTY_SELECTION
  const pending = state.resetKey === resetKey ? state.pending : false

  const setActive = useCallback((value: boolean) => {
    setState(previous => {
      const base = previous.resetKey === resetKey ? previous : { resetKey, active: false, selected: new Set<string>(), pending: false }
      return base.active === value ? base : { ...base, active: value }
    })
  }, [resetKey])

  const setSelected = useCallback<React.Dispatch<React.SetStateAction<Set<string>>>>((update) => {
    setState(previous => {
      const base = previous.resetKey === resetKey ? previous : { resetKey, active: false, selected: new Set<string>(), pending: false }
      const next = typeof update === "function" ? update(base.selected) : update
      return next === base.selected ? base : { ...base, selected: next }
    })
  }, [resetKey])

  const setPending = useCallback((value: boolean) => {
    setState(previous => {
      const base = previous.resetKey === resetKey ? previous : { resetKey, active: false, selected: new Set<string>(), pending: false }
      return base.pending === value ? base : { ...base, pending: value }
    })
  }, [resetKey])

  useEffect(() => {
    if (!active) return
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented && !pending) {
        setActive(false)
        setSelected(new Set())
      }
    }
    document.addEventListener("keydown", escape)
    return () => document.removeEventListener("keydown", escape)
  }, [active, pending, setActive, setSelected])

  const eligibleIds = useMemo(() => new Set(eligible.map(item => item.id)), [eligible])
  const value = useMemo<BulkContext>(() => ({
    tasks,
    eligible,
    eligibleIds,
    lists,
    resetKey,
    active,
    setActive,
    selected,
    setSelected,
    pending,
    setPending,
  }), [tasks, eligible, eligibleIds, lists, resetKey, active, setActive, selected, setSelected, pending, setPending])

  return <Context.Provider value={value}>{children}</Context.Provider>
}

export function BulkTaskCheckbox({ task }: { task: Task }) {
  const context = useContext(Context)
  if (!context?.active || task.id.startsWith("temp-") || !context.eligibleIds.has(task.id)) return null
  return <input type="checkbox" aria-label={`Select "${task.title}"`} checked={context.selected.has(task.id)} disabled={context.pending}
    className="size-4 shrink-0 accent-primary focus-visible:outline-2 focus-visible:outline-ring"
    onPointerDown={event => event.stopPropagation()} onMouseDown={event => event.stopPropagation()}
    onClick={event => event.stopPropagation()} onKeyDown={event => { if (event.key === " " || event.key === "Enter") event.stopPropagation() }}
    onChange={() => context.setSelected(previous => {
      const next = new Set(previous)
      if (next.has(task.id)) next.delete(task.id)
      else next.add(task.id)
      return next
    })} />
}

export function BulkTaskToolbar() {
  const context = useContext(Context)
  if (!context) return null
  return <BulkTaskToolbarInner key={context.resetKey} context={context} />
}

function BulkTaskToolbarInner({ context }: { context: BulkContext }) {
  const trigger = useRef<HTMLButtonElement>(null)
  const wasActive = useRef(false)
  useLayoutEffect(() => {
    if (!context.active && wasActive.current) trigger.current?.focus()
    wasActive.current = context.active
  }, [context.active])
  if (!context.active) return <div className="px-3 sm:px-6 mb-4"><Button ref={trigger} variant="outline" size="sm" onClick={() => context.setActive(true)}>Select tasks</Button></div>
  return <ActiveToolbar key={context.resetKey} context={context} />
}

const controlClass = "h-8 max-w-full rounded-lg border border-input bg-background px-2 text-sm text-foreground focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50"

function ActiveToolbar({ context }: { context: BulkContext }) {
  const update = useUpdateTask()
  const queryClient = useQueryClient()
  const latest = useRef(context)
  useLayoutEffect(() => { latest.current = context }, [context])
  const running = useRef(false)
  const mounted = useRef(false)
  useLayoutEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      if (running.current) toast.info("Bulk changes stopped after navigation. Updates already sent may still finish.")
    }
  }, [])
  const [actionKind, setActionKind] = useState<BulkTaskAction["kind"]>("status")
  const [status, setStatus] = useState<TaskStatus>("todo")
  const [listId, setListId] = useState("no-list")
  const [tag, setTag] = useState("")
  const [confirmation, setConfirmation] = useState<Confirmation | undefined>()
  const [failures, setFailures] = useState<Failure[]>([])
  const [lastAction, setLastAction] = useState<BulkTaskAction | undefined>()
  const [successCount, setSuccessCount] = useState(0)
  const eligible = useMemo(() => {
    const taskIds = new Set(context.tasks.map(current => current.id))
    return selectableTasks(context.eligible).filter(task => taskIds.has(task.id))
  }, [context.eligible, context.tasks])
  const eligibleIds = useMemo(() => new Set(eligible.map(task => task.id)), [eligible])
  const selectedVisible = useMemo(() => eligible.filter(task => context.selected.has(task.id)), [eligible, context.selected])
  const { pending, setSelected } = context
  useEffect(() => {
    if (pending) return
    setSelected(previous => {
      const next = new Set([...previous].filter(id => eligibleIds.has(id)))
      return next.size === previous.size ? previous : next
    })
  }, [pending, setSelected, eligibleIds])
  const confirmationValid = !confirmation || (
    confirmation.ids.length > 0 &&
    confirmation.ids.every(id => eligibleIds.has(id) && context.selected.has(id)) &&
    confirmation.ids.length === context.selected.size &&
    (confirmation.action.kind !== "list" || confirmation.action.listId === null || context.lists.some(list => confirmation.action.kind === "list" && list.id === confirmation.action.listId))
  )
  if (confirmation && !confirmationValid) setConfirmation(undefined)
  function prepare(action: BulkTaskAction, ids: string[]) {
    const targets = eligible.filter(task => ids.includes(task.id))
    context.setSelected(new Set(targets.map(task => task.id)))
    setConfirmation({ action: { ...action }, ids: targets.map(task => task.id), recurring: action.kind === "status" && action.status === "completed" && targets.some(task => Boolean(task.recurrence_rule)) })
  }
  async function execute(batch: Confirmation) {
    if (running.current || !confirmationValid) return
    running.current = true
    context.setPending(true)
    setConfirmation(undefined)
    setLastAction(batch.action)
    setFailures([])
    setSuccessCount(0)
    const errors: Failure[] = []
    let succeeded = 0
    try {
      for (const id of batch.ids) {
        if (!mounted.current) return
        const currentContext = latest.current
        const cache = queryClient.getQueryData<Task[]>(["tasks"]) ?? currentContext.tasks
        const task = cache.find(item => item.id === id)
        const title = task?.title ?? currentContext.tasks.find(item => item.id === id)?.title ?? id
        if (!task || !currentContext.eligibleIds.has(id)) {
          errors.push({ id, title, message: "No longer available in this view; not updated." })
          continue
        }
        try {
          await update.mutateAsync({ id, patch: bulkTaskPatch(task, batch.action) })
          succeeded++
          if (mounted.current) context.setSelected(previous => { const next = new Set(previous); next.delete(id); return next })
        } catch (error) {
          errors.push({ id, title, message: error instanceof Error ? error.message : "Update failed" })
        }
      }
      if (mounted.current) {
        setSuccessCount(succeeded)
        setFailures(errors)
      }
    } finally {
      running.current = false
      if (mounted.current) context.setPending(false)
    }
  }
  function proposedAction(): BulkTaskAction {
    if (actionKind === "status") return { kind: "status", status }
    if (actionKind === "list") return { kind: "list", listId: listId === "no-list" ? null : listId, label: context.lists.find(list => list.id === listId)?.name ?? "No list" }
    return { kind: actionKind, tag: tag.trim() }
  }
  return <div className="px-3 sm:px-6 mb-4"><section aria-label="Bulk task actions" className="space-y-3 rounded-lg border border-border bg-muted/30 p-3">
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-sm tabular-nums" role="status">{context.selected.size} selected</span>
      <Button size="sm" variant="outline" disabled={context.pending} onClick={() => { setConfirmation(undefined); context.setSelected(new Set(eligibleIds)) }}>Select all visible</Button>
      <Button size="sm" variant="ghost" disabled={context.pending} onClick={() => { setConfirmation(undefined); context.setSelected(new Set()) }}>Clear selection</Button>
      <Button size="sm" variant="ghost" disabled={context.pending} onClick={() => { context.setSelected(new Set()); context.setActive(false) }}>Done selecting</Button>
    </div>
    <fieldset disabled={context.pending || Boolean(confirmation)} className="flex min-w-0 flex-wrap items-center gap-2">
      <select aria-label="Bulk action" className={controlClass} value={actionKind} onChange={event => setActionKind(event.target.value as BulkTaskAction["kind"])}>
        <option value="status">Change status</option><option value="list">Assign list</option><option value="add-tag">Add tag</option><option value="remove-tag">Remove tag</option>
      </select>
      {actionKind === "status" && <select aria-label="New status" className={controlClass} value={status} onChange={event => setStatus(event.target.value as TaskStatus)}>
        <option value="todo">To do</option><option value="in_progress">In progress</option><option value="completed">Completed</option><option value="canceled">Canceled</option>
      </select>}
      {actionKind === "list" && <select aria-label="Destination list" className={controlClass} value={listId} onChange={event => setListId(event.target.value)}>
        <option value="no-list">No list</option>{context.lists.map(list => <option key={list.id} value={list.id}>{list.name}</option>)}
      </select>}
      {(actionKind === "add-tag" || actionKind === "remove-tag") && <input aria-label="Tag" className={controlClass} value={tag} onChange={event => setTag(event.target.value)} />}
      <Button size="sm" disabled={!selectedVisible.length || ((actionKind === "add-tag" || actionKind === "remove-tag") && !tag.trim())} onClick={() => prepare(proposedAction(), selectedVisible.map(task => task.id))}>Review changes</Button>
    </fieldset>
    {confirmation && <div className="space-y-2 text-sm" aria-label="Confirm bulk changes">
      <p>{describeBulkAction(confirmation.action)} for {confirmation.ids.length} {confirmation.ids.length === 1 ? "task" : "tasks"}?</p>
      {confirmation.recurring && <p className="text-muted-foreground">Completing recurring tasks creates their next occurrences. This cannot be undone here.</p>}
      <div className="flex flex-wrap gap-2"><Button size="sm" disabled={context.pending || !confirmationValid} onClick={() => void execute(confirmation)}>Confirm changes</Button><Button size="sm" variant="outline" disabled={context.pending} onClick={() => setConfirmation(undefined)}>Cancel</Button></div>
    </div>}
    {context.pending && <p role="status" className="text-sm">Updating tasks…</p>}
    {!context.pending && successCount > 0 && <p role="status" className="text-sm">Updated {successCount} {successCount === 1 ? "task" : "tasks"}.</p>}
    {failures.length > 0 && <div className="space-y-2 text-sm" role="alert">
      <p>{failures.length} {failures.length === 1 ? "task was" : "tasks were"} not updated.</p>
      <ul className="space-y-1 break-words">{failures.map(failure => <li key={failure.id}><strong>{failure.title}</strong>: {failure.message}</li>)}</ul>
      <Button size="sm" variant="outline" disabled={context.pending || !lastAction || !failures.some(failure => eligibleIds.has(failure.id))} onClick={() => { if (lastAction) prepare(lastAction, failures.map(failure => failure.id)) }}>Retry failed only</Button>
    </div>}
  </section></div>
}
