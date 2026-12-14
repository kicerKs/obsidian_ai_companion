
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
}

export interface ChatSession {
  id: string;
  title: string;
  messages: ChatMessage[];
  createdAt: number;
  updatedAt: number;
}

export interface ChatData {
  sessions: ChatSession[];
  activeSessionId: string | null;
}
