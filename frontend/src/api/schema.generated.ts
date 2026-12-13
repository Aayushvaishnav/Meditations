/* eslint-disable */
/** AUTO-GENERATED from FastAPI OpenAPI schema — do not edit by hand.
 *  Regenerate with: npm run api:gen
 */

export interface components {
  schemas: {
    "AIConnectionTest": {
      "error"?: string | null
      "latency_ms"?: number | null
      "model": string
      "ok": boolean
      "reply"?: string | null
    }
    "AISettingsUpdate": {
      "allow_database_fallback"?: boolean
      "api_key"?: string | null
      "base_url"?: string | null
      "fast_model_name"?: string | null
      "model_name"?: string | null
      "provider"?: "openai_compatible" | "openai" | "anthropic" | "" | null
    }
    "AISettingsView": {
      "api_key_set": boolean
      "api_key_storage"?: "keyring" | "env" | "database_fallback" | "none"
      "base_url": string | null
      "fast_model_name": string | null
      "model_name": string
      "provider": string
    }
    "ActivityHabit": {
      "completed": boolean
      "id": string
      "name": string
    }
    "ActivityTask": {
      "id": string
      "title": string
    }
    "AllDayBlockWrite": {
      "end_date": string
      "kind": "all_day"
      "start_date": string
      "task_id": string
    }
    "AppPrefs": {
      "pending_review_jobs"?: number
      "review_max_lookback_days"?: number
      "scheduled_reviews_enabled"?: boolean
      "target_deep_work_hours": number
      "user_timezone"?: string
    }
    "AppPrefsUpdate": {
      "review_max_lookback_days"?: number | null
      "scheduled_reviews_enabled"?: boolean | null
      "target_deep_work_hours"?: number | null
      "user_timezone"?: string | null
    }
    "AskRequest": {
      "history"?: components["schemas"]["ChatTurn"][]
      "question": string
    }
    "AssistRequest": {
      "action": "improve" | "continue" | "summarize"
      "text": string
    }
    "AuthenticationInput": {
      "auth_type": "basic" | "digest"
      "password": string
      "username": string
    }
    "Calendar": {
      "display_name": string
      "supports_vevent": boolean
      "url": string
      "writable": boolean
    }
    "CalendarConnection": {
      "calendar_url": string
      "created_at"?: string
      "credential_state"?: string
      "enabled"?: boolean
      "id"?: string
      "server_url": string
      "state"?: string
      "updated_at"?: string
    }
    "CalendarExportRequest": {
      "block_ids": string[]
    }
    "CalendarLink": {
      "acknowledged_action"?: string
      "acknowledged_revision"?: number
      "block_id"?: string | null
      "connection_id": string
      "created_at"?: string
      "desired_action"?: string
      "error_state"?: string
      "etag"?: string | null
      "id"?: string
      "last_error"?: string | null
      "last_synced_at"?: string | null
      "local_block_id": string
      "local_revision"?: number
      "payload"?: string | null
      "payload_state"?: string
      "resource_url": string
      "selection_state"?: string
      "state"?: string
      "uid": string
      "updated_at"?: string
    }
    "CalendarOverlay": {
      "items": components["schemas"]["PlacedEvent"][]
      "source_id": string
      "unplaced": components["schemas"]["UnplacedEvent"][]
    }
    "CaptureRequest": {
      "text": string
    }
    "CatchupJobItem": {
      "kind": "daily" | "weekly" | "monthly"
      "period": string
    }
    "CatchupPreviewResponse": {
      "jobs": components["schemas"]["CatchupJobItem"][]
      "pending_count": number
    }
    "CatchupRunResponse": {
      "executed": number
      "remaining": number
    }
    "ChatTurn": {
      "content": string
      "role": "user" | "assistant"
    }
    "ConnectInput": {
      "auth_type": "basic" | "digest"
      "calendar_url": string
      "password": string
      "username": string
    }
    "ConnectionDraft": {
      "calendar_url": string
      "server_url": string
    }
    "DailyMetrics": {
      "deep_work_hours"?: number
      "habits_completed"?: number
      "habits_scheduled"?: number
      "tasks_completed"?: number
      "tasks_planned"?: number
    }
    "DailyScoreResponse": {
      "date": string
      "feedback"?: string | null
      "final_score": number
      "focus_score": number
      "habit_score": number
      "insight"?: string | null
      "llm_nudge": number
      "metrics": components["schemas"]["DailyMetrics"]
      "persisted"?: boolean
      "saved_review_score"?: number | null
      "score_basis"?: "live" | "review_snapshot"
      "suggested_action_for_tomorrow"?: string
      "target_deep_work_hours": number
      "task_score": number
      "weighted_score": number
    }
    "DateDeadline": {
      "date": string
      "kind": "date"
    }
    "DateInterval": {
      "end": string
      "kind"?: "date"
      "start": string
    }
    "DecomposeRequest": {
      "task_id": string
    }
    "EventInventory": {
      "end_value": string | null
      "has_recurrence": boolean
      "id": string
      "recurrence_id": string
      "recurrence_kind": "master" | "date" | "utc" | "local" | "floating"
      "recurrence_time_zone": string | null
      "representation"?: "opaque"
      "start_kind": "date" | "utc" | "local" | "floating" | "unspecified"
      "start_value": string | null
      "status": string
      "summary": string
      "time_zone": string | null
      "uid": string
    }
    "ExistingSource": {
      "kind": "existing"
      "source_id": string
    }
    "FloatingInterval": {
      "end": string
      "kind"?: "floating"
      "start": string
    }
    "FocusSession": {
      "created_at"?: string
      "duration_minutes": number
      "id"?: string
      "notes"?: string | null
      "session_type"?: string
      "task_id"?: string | null
    }
    "FocusSessionCreate": {
      "created_at"?: string | null
      "duration_minutes": number
      "notes"?: string | null
      "session_type"?: "pomodoro" | "stopwatch"
      "task_id"?: string | null
    }
    "FocusSummary": {
      "date": string
      "sessions": number
      "total_minutes": number
    }
    "HTTPValidationError": {
      "detail"?: components["schemas"]["ValidationError"][]
    }
    "Habit": {
      "created_at"?: string
      "id"?: string
      "name": string
      "target_frequency"?: string
    }
    "HabitCreate": {
      "name": string
      "target_frequency"?: string
    }
    "HabitInsight": {
      "current_streak": number
      "id": string
      "name": string
      "rate_30": number
    }
    "HabitLog": {
      "completed"?: boolean
      "date": string
      "habit_id": string
      "id"?: string
    }
    "HabitLogUpsert": {
      "completed"?: boolean
      "date": string
    }
    "ImportRequest": {
      "content": string
      "target": components["schemas"]["NewSource"] | components["schemas"]["ExistingSource"]
    }
    "ImportResult": {
      "created": number
      "source_id": string
      "unchanged": number
      "updated": number
    }
    "InboundOverlay": {
      "connection_id": string
      "items": components["schemas"]["InboundOverlayItem"][]
      "reconciliation": components["schemas"]["ReconciliationStatus"]
      "unplaced": components["schemas"]["InboundOverlayUnplaced"][]
    }
    "InboundOverlayItem": {
      "connection_id": string
      "id": string
      "interval": components["schemas"]["DateInterval"] | components["schemas"]["TimedInterval"] | components["schemas"]["FloatingInterval"]
      "status": string
      "summary": string
      "uid": string
    }
    "InboundOverlayUnplaced": {
      "connection_id": string
      "id": string
      "reason": "cancelled" | "recurrence" | "missing_start" | "unsupported_duration" | "recurrence_limit" | "unsupported_recurrence" | "unknown_timezone" | "invalid_interval" | "incomparable_interval" | "invalid_component" | "ambiguous_local_time" | "nonexistent_local_time" | "unparsable_resource" | "unsupported_resource"
      "status": string
      "summary": string
      "uid": string
    }
    "InsightDay": {
      "date": string
      "deep_work_hours": number
      "energy": number | null
      "habits_completed": number
      "habits_scheduled": number
      "mood": number | null
      "score": number
      "tasks_completed": number
      "tasks_planned": number
    }
    "InsightsResponse": {
      "days": number
      "habits": components["schemas"]["HabitInsight"][]
      "journaling_best": number
      "journaling_streak": number
      "monthly": components["schemas"]["MonthlyTrend"][]
      "series": components["schemas"]["InsightDay"][]
      "totals": Record<string, number | number | null>
      "weekly": components["schemas"]["WeeklyTrend"][]
    }
    "JournalActivity": {
      "date": string
      "focus_minutes": number
      "focus_sessions": number
      "habits": components["schemas"]["ActivityHabit"][]
      "tasks_done": components["schemas"]["ActivityTask"][]
      "tasks_planned": number
    }
    "JournalDay": {
      "date": string
      "energy": number | null
      "mood": number | null
    }
    "JournalDocumentStatus": {
      "date": string
      "entry_exists": boolean
      "keyword": "ready" | "missing" | "not_applicable"
      "semantic": "ready" | "missing" | "unavailable" | "not_applicable"
      "updated_at": string | null
    }
    "JournalEntry": {
      "created_at"?: string
      "date": string
      "energy"?: number | null
      "hours_deep_work"?: number
      "mood"?: number | null
      "raw_markdown": string
      "tasks_done"?: number
      "tasks_planned"?: number
      "updated_at"?: string
    }
    "JournalUpsert": {
      "energy"?: number | null
      "mood"?: number | null
      "raw_markdown": string
    }
    "ListCreate": {
      "color"?: string
      "icon"?: string | null
      "is_favorite"?: boolean
      "name": string
    }
    "ListUpdate": {
      "color"?: string | null
      "icon"?: string | null
      "is_favorite"?: boolean | null
      "name"?: string | null
    }
    "LocalBlockWrite": {
      "end_local": string
      "kind": "local"
      "start_local": string
      "task_id": string
      "timezone": string
    }
    "MonthlyTrend": {
      "avg_score": number
      "month": string
      "trend": string
    }
    "NewSource": {
      "kind": "new"
      "name": string
    }
    "NoDeadline": {
      "kind"?: "none"
    }
    "Patch": {
      "enabled"?: boolean | null
      "events"?: string[] | null
      "include_titles"?: boolean | null
      "name"?: string | null
      "scope"?: components["schemas"]["Scope"] | null
      "secret"?: string | null
      "url"?: string | null
    }
    "PlacedEvent": {
      "id": string
      "interval": components["schemas"]["DateInterval"] | components["schemas"]["TimedInterval"] | components["schemas"]["FloatingInterval"]
      "source_id": string
      "status": string
      "summary": string
      "uid": string
    }
    "PromptEntry": {
      "default": string
      "key": string
      "override": string | null
    }
    "PromptsUpdate": {
      "overrides": Record<string, string | null>
    }
    "PromptsView": {
      "prompts": components["schemas"]["PromptEntry"][]
    }
    "ReconciliationStatus": {
      "capability": "unknown" | "sync_token" | "listing"
      "last_error": string | null
      "last_synced_at": string | null
      "state": "never" | "current" | "error"
    }
    "Scope": {
      "kind"?: "all" | "lists"
      "list_ids"?: string[]
    }
    "SearchHit": {
      "date": string
      "doc_id": string
      "excerpt": string
      "kind": string
      "score": number
      "sources": string[]
      "title": string
    }
    "SnapshotInventory": {
      "content"?: string | null
      "id": string
      "imported_at": string
    }
    "SourceInventory": {
      "event_count": number
      "id": string
      "name": string
      "updated_at": string
    }
    "SyncInput": {
      "enabled": boolean
    }
    "SyncStatus": {
      "conflict_count": number
      "connection": components["schemas"]["CalendarConnection"]
      "detached_count": number
      "error_count": number
      "last_success_at": string | null
      "last_success_state": "observed" | "unknown" | "never"
      "queued_count": number
    }
    "TaskCreate": {
      "deadline"?: components["schemas"]["NoDeadline"] | components["schemas"]["DateDeadline"] | components["schemas"]["TimedDeadline"]
      "description"?: string | null
      "due_date"?: string | null
      "estimated_minutes"?: number | null
      "importance"?: "unassigned" | "important" | "not_important"
      "list_id"?: string | null
      "parent_id"?: string | null
      "priority"?: number
      "recurrence_rule"?: string | null
      "status"?: "todo" | "in_progress" | "completed" | "canceled"
      "tags"?: string[]
      "title": string
      "urgency"?: "unassigned" | "urgent" | "not_urgent"
    }
    "TaskList": {
      "color"?: string
      "created_at"?: string
      "icon"?: string | null
      "id"?: string
      "is_favorite"?: boolean
      "name": string
    }
    "TaskReorder": {
      "list_id"?: string | null
      "ordered_ids": string[]
      "parent_id"?: string | null
    }
    "TaskResponse": {
      "actual_minutes"?: number
      "completed_at"?: string | null
      "created_at"?: string
      "deadline": components["schemas"]["NoDeadline"] | components["schemas"]["DateDeadline"] | components["schemas"]["TimedDeadline"]
      "deadline_date"?: string | null
      "description"?: string | null
      "due_date"?: string | null
      "estimated_minutes"?: number | null
      "id"?: string
      "importance"?: "unassigned" | "important" | "not_important"
      "list_id"?: string | null
      "order_index"?: number
      "parent_id"?: string | null
      "priority"?: number
      "recurrence_occurrence"?: number | null
      "recurrence_rule"?: string | null
      "recurrence_series_id"?: string | null
      "status"?: string
      "tags"?: string[]
      "title": string
      "updated_at"?: string
      "urgency"?: "unassigned" | "urgent" | "not_urgent"
    }
    "TaskUpdate": {
      "deadline"?: components["schemas"]["NoDeadline"] | components["schemas"]["DateDeadline"] | components["schemas"]["TimedDeadline"]
      "description"?: string | null
      "due_date"?: string | null
      "estimated_minutes"?: number | null
      "importance"?: "unassigned" | "important" | "not_important"
      "list_id"?: string | null
      "order_index"?: number | null
      "parent_id"?: string | null
      "priority"?: number | null
      "recurrence_rule"?: string | null
      "status"?: "todo" | "in_progress" | "completed" | "canceled" | null
      "tags"?: string[] | null
      "title"?: string | null
      "urgency"?: "unassigned" | "urgent" | "not_urgent"
    }
    "TimeBlock": {
      "created_at"?: string
      "end_at"?: string | null
      "end_date"?: string | null
      "id"?: string
      "kind"?: string
      "start_at"?: string | null
      "start_date"?: string | null
      "task_id": string
      "timezone"?: string | null
      "updated_at"?: string
    }
    "TimedBlockWrite": {
      "end_at": string
      "kind"?: "timed"
      "start_at": string
      "task_id": string
      "timezone"?: string
    }
    "TimedDeadline": {
      "at": string
      "kind": "timed"
    }
    "TimedInterval": {
      "end": string
      "kind"?: "timed"
      "start": string
    }
    "UnplacedEvent": {
      "id": string
      "reason": "cancelled" | "recurrence" | "missing_start" | "unsupported_duration" | "recurrence_limit" | "unsupported_recurrence" | "unknown_timezone" | "invalid_interval" | "incomparable_interval" | "invalid_component" | "ambiguous_local_time" | "nonexistent_local_time"
      "source_id": string
      "status": string
      "summary": string
      "uid": string
    }
    "UsageByAgent": {
      "agent": string
      "calls": number
      "input_tokens": number
      "output_tokens": number
    }
    "UsageView": {
      "by_agent": components["schemas"]["UsageByAgent"][]
      "calls": number
      "days": number
      "input_tokens": number
      "output_tokens": number
    }
    "ValidationError": {
      "ctx"?: Record<string, unknown>
      "input"?: unknown
      "loc": (string | number)[]
      "msg": string
      "type": string
    }
    "WeeklyTrend": {
      "avg_score": number
      "trend": string
      "week_start": string
    }
    "Write": {
      "enabled"?: boolean
      "events"?: string[]
      "include_titles"?: boolean
      "name": string
      "scope"?: components["schemas"]["Scope"]
      "secret": string
      "url": string
    }
  }
}
