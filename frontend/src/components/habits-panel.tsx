import { useState } from "react"
import { Check, Plus, Repeat, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useCreateHabit, useDeleteHabit, useHabitLogs, useHabits, useToggleHabitLog } from "@/hooks/habits"
import { cn } from "cn"

function todayIso(): string {
  const d = new Date()
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, "0")
  const day = String(d.getDate()).padStart(2, "0")
  return `${y}-${m}-${day}`
}

export function HabitsPanel() {
  const today = todayIso()
  const habits = useHabits(true)
  const logs = useHabitLogs(today, true)
  const createHabit = useCreateHabit()
  const deleteHabit = useDeleteHabit()
  const toggleLog = useToggleHabitLog()
  const [name, setName] = useState("")

  const habitList = Array.isArray(habits.data) ? habits.data : []
  const logList = Array.isArray(logs.data) ? logs.data : []
  const completedIds = new Set(
    logList.filter((l) => l.completed).map((l) => l.habit_id),
  )

  function handleAdd(e: React.FormEvent) {
    e.preventDefault()
    const trimmed = name.trim()
    if (!trimmed) return
    createHabit.mutate(
      { name: trimmed },
      { onSuccess: () => setName("") },
    )
  }

  return (
    <div className="glass rounded-2xl p-5">
      <h2 className="flex items-center gap-2 text-sm font-semibold">
        <Repeat className="size-4 text-primary" />
        Daily habits
      </h2>
      <p className="mt-1 text-xs text-muted-foreground">
        Check off today&apos;s daily habits ({today}). Feeds the deterministic daily score and insights streaks.
      </p>

      <form onSubmit={handleAdd} className="mt-3 flex items-center gap-2">
        <Input
          aria-label="New daily habit name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Add a daily habit (e.g. Read 20m)…"
          className="h-9"
        />
        <Button type="submit" size="sm" disabled={createHabit.isPending || !name.trim()}>
          <Plus className="size-3.5" /> Add
        </Button>
      </form>

      <div className="mt-3 space-y-1.5">
        {habits.isPending ? (
          <p className="text-xs text-muted-foreground">Loading habits…</p>
        ) : habits.isError ? (
          <p className="text-xs text-destructive">Couldn&apos;t load habits.</p>
        ) : habitList.length === 0 ? (
          <p className="text-xs text-muted-foreground">No habits configured yet.</p>
        ) : (
          habitList.map((habit) => {
            const done = completedIds.has(habit.id)
            return (
              <div
                key={habit.id}
                className="flex items-center gap-2 rounded-lg border border-[var(--glass-border)] px-3 py-2 text-sm"
              >
                <button
                  type="button"
                  role="checkbox"
                  aria-checked={done}
                  aria-label={`Mark ${habit.name} as ${done ? "incomplete" : "complete"}`}
                  onClick={() =>
                    toggleLog.mutate({ habitId: habit.id, date: today, completed: !done })
                  }
                  className={cn(
                    "flex size-5 shrink-0 items-center justify-center rounded border transition-colors",
                    done
                      ? "border-primary bg-primary text-primary-foreground"
                      : "border-[var(--glass-border)] hover:border-primary/50",
                  )}
                >
                  {done && <Check className="size-3.5" />}
                </button>
                <span className={cn("min-w-0 flex-1 truncate", done && "text-muted-foreground line-through")}>
                  {habit.name}
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  aria-label={`Delete habit ${habit.name}`}
                  disabled={deleteHabit.isPending}
                  onClick={() => deleteHabit.mutate(habit.id)}
                >
                  <Trash2 className="size-3.5 text-muted-foreground" />
                </Button>
              </div>
            )
          })
        )}
      </div>
    </div>
  )
}
