import { create } from "zustand"
import type { CitationSource } from "@/api/types"

export interface ChatMessage {
  role: "user" | "assistant"
  content: string
  sources?: CitationSource[]
  error?: boolean // failed turns are excluded from follow-up history
}

interface ChatStore {
  messages: ChatMessage[]
  setMessages: (updater: ChatMessage[] | ((prev: ChatMessage[]) => ChatMessage[])) => void
  reset: () => void
}

/** In-memory Second Brain conversation store so navigating to a cited journal
 * entry and returning preserves the chat thread. */
export const useChatStore = create<ChatStore>((set) => ({
  messages: [],
  setMessages: (updater) =>
    set((state) => ({
      messages: typeof updater === "function" ? updater(state.messages) : updater,
    })),
  reset: () => set({ messages: [] }),
}))
