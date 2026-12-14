
export type ProposalStatus = "pending" | "applied" | "rejected" | "failed";

/** A change to a note that the assistant proposed; nothing is written until the user applies it. */
export interface EditProposal {
  id: number;
  session_id: string;
  turn_id: number;
  operation: "create" | "append" | "replace";
  path: string;
  diff: string;
  status: ProposalStatus;
  error: string | null;
  created_at: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: number;
  proposals?: EditProposal[];
  /** Vault paths of images attached to a user message. */
  images?: string[];
  /**
   * Set only in the plugin, on a user message the backend could not answer. The backend stores nothing for
   * such a message, so it exists only here until the user retries or cancels it.
   */
  status?: "failed";
  error?: string;
}

export interface ChatSession {
  id: string;
  title: string;
  messages: ChatMessage[];
  /** The user gave this name; the backend does not know it yet (the chat has no answered message). */
  titleNotSynced?: boolean;
  createdAt: number;
  updatedAt: number;
}

export interface ChatData {
  sessions: ChatSession[];
  activeSessionId: string | null;
}
