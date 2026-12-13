import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { api } from "@/api/client"
import { invalidateTelemetry } from "./invalidation"

export interface Habit {
  id: string
  name: string
  target_frequency: string
  created_at: string
}

export interface HabitLog {
  id: string
  habit_id: string
  date: string
  completed: boolean
}

export function useHabits(enabled = true) {
  return useQuery({
    queryKey: ["habits"],
    queryFn: ({ signal }) => api.get<Habit[]>("/habits", { signal }),
    enabled,
  })
}

export function useCreateHabit() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (input: { name: string; target_frequency?: string }) =>
      api.post<Habit>("/habits", { name: input.name, target_frequency: input.target_frequency ?? "daily" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["habits"] })
      void invalidateTelemetry(qc)
      toast.success("Habit added")
    },
    onError: () => toast.error("Couldn't create habit"),
  })
}

export function useDeleteHabit() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.delete<void>(`/habits/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["habits"] })
      qc.invalidateQueries({ queryKey: ["habit-logs"] })
      void invalidateTelemetry(qc)
      toast.success("Habit removed")
    },
    onError: () => toast.error("Couldn't remove habit"),
  })
}

export function useHabitLogs(onDate: string, enabled = true) {
  return useQuery({
    queryKey: ["habit-logs", onDate],
    queryFn: ({ signal }) => api.get<HabitLog[]>(`/habits/logs?on_date=${onDate}`, { signal }),
    enabled,
  })
}

export function useToggleHabitLog() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (input: { habitId: string; date: string; completed: boolean }) =>
      api.put<HabitLog>(`/habits/${input.habitId}/logs`, {
        date: input.date,
        completed: input.completed,
      }),
    onSettled: (_d, _e, input) => {
      qc.invalidateQueries({ queryKey: ["habit-logs", input.date] })
      void invalidateTelemetry(qc)
    },
    onError: () => toast.error("Couldn't update habit log"),
  })
}
