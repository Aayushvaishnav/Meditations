import { useMemo } from "react"
import { AnimatePresence, motion } from "framer-motion"
import { Inbox, PartyPopper, SearchX } from "lucide-react"
import type { Task, TaskList } from "@/api/types"
import { GROUP_LABELS } from "@/lib/dates"
import { useUi, type SmartView } from "@/stores/ui"
import { Button } from "@/components/ui/button"
import { TaskItem } from "@/components/task-item"
import { taskSections } from "@/lib/task-sections"

const EMPTY_MESSAGES: Record<string, string> = {
  today: "Nothing due today. Enjoy the calm.",
  overdue: "No overdue tasks. Clean slate.",
  upcoming: "The future is clear.",
  all: "No tasks yet. Capture your first one above.",
  completed: "Nothing completed yet.",
  list: "This list is empty.",
}

export function TaskSections({
  tasks,
  scope,
  search,
  lists,
}: {
  tasks: Task[]
  scope: { kind: "smart"; id: SmartView } | { kind: "list"; id: string }
  search: string
  lists: TaskList[]
}) {
  const { sections, hasAny, visible } = useMemo(() => taskSections(tasks, scope, search), [tasks, scope, search])
  const listBadges = useMemo(() => lists.map((l) => ({ id: l.id, name: l.name })), [lists])
  const subtasksByParent = useMemo(() => {
    const map = new Map<string, Task[]>()
    for (const t of visible) {
      if (!t.parent_id) continue
      const bucket = map.get(t.parent_id)
      if (bucket) bucket.push(t)
      else map.set(t.parent_id, [t])
    }
    return map
  }, [visible])

  if (!hasAny) {
    if (search) {
      return (
        <div className="flex flex-col items-center gap-3 pt-24 text-center text-muted-foreground">
          <SearchX className="size-8 text-muted-foreground/50" />
          <p className="text-sm">
            No tasks match <span className="font-medium text-foreground">“{search}”</span>
          </p>
          <p className="text-xs">Search matches task titles and tags.</p>
          <Button variant="outline" size="sm" onClick={() => useUi.getState().setSearch("")}>
            Clear filter
          </Button>
        </div>
      )
    }
    return (
      <div className="flex flex-col items-center gap-3 pt-24 text-center text-muted-foreground">
        {scope.kind === "smart" && scope.id === "today" ? (
          <PartyPopper className="size-8 text-primary/70" />
        ) : (
          <Inbox className="size-8 text-muted-foreground/50" />
        )}
        <p className="text-sm">
          {scope.kind === "list" ? EMPTY_MESSAGES.list : EMPTY_MESSAGES[scope.id]}
        </p>
      </div>
    )
  }

  return (
    <div className="space-y-6 px-6 pb-24">
      {sections.map((section) => (
        <section key={section.group}>
          <h2 className="mb-1.5 flex items-center gap-2 px-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            {GROUP_LABELS[section.group]}
            <span className="font-normal opacity-60">{section.tasks.length}</span>
          </h2>
          <AnimatePresence initial={false}>
            {section.tasks.map((task) => (
              <motion.div
                key={task.id}
                initial={{ opacity: 0, y: -4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.98 }}
                transition={{ duration: 0.15 }}
              >
                <TaskItem
                  task={task}
                  subtasks={subtasksByParent.get(task.id) ?? []}
                  lists={listBadges}
                  showList={scope.kind === "smart" && (scope.id === "all" || scope.id === "today")}
                />
              </motion.div>
            ))}
          </AnimatePresence>
        </section>
      ))}
    </div>
  )
}
