import { requestUrl } from "obsidian";
import type { ChatMessage, EditProposal } from "../types.js";

export interface ApiConversationSummary {
  id: string;
  preview: string;
}

export interface ApiConversation {
  id: string;
  messages: Array<{ role: "user" | "assistant"; content: string; proposals?: EditProposal[] }>;
}

export interface ChatReply {
  reply: string;
  proposals: EditProposal[];
}

interface ChatResponse {
  session_id: string;
  reply: string;
  proposals?: EditProposal[];
}

export class ApiService {
  constructor(private baseUrl: string) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  setBaseUrl(url: string): void {
    this.baseUrl = url.replace(/\/+$/, "");
  }

  private async request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
    let response;
    try {
      response = await requestUrl({
        url: `${this.baseUrl}${path}`,
        method,
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        headers: body === undefined ? undefined : { "Content-Type": "application/json" },
        throw: false,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      throw new Error(`Nie można połączyć się z backendem (${this.baseUrl}). ${message}`);
    }

    if (response.status < 200 || response.status >= 300) {
      // the backend answered, so this is not a connection problem: show what it said
      let detail: unknown;
      try {
        detail = (response.json as { detail?: unknown } | null)?.detail;
      } catch {
        detail = undefined;
      }
      throw new Error(typeof detail === "string" ? detail : `Błąd backendu (HTTP ${response.status}).`);
    }
    return response.json as T;
  }

  health(): Promise<{ status: string; model?: string }> {
    return this.request("/health");
  }

  listConversations(): Promise<ApiConversationSummary[]> {
    return this.request("/conversations");
  }

  getConversation(id: string): Promise<ApiConversation> {
    return this.request(`/conversations/${encodeURIComponent(id)}`);
  }

  async sendMessage(sessionId: string, message: string, usersAddedContext = ""): Promise<ChatReply> {
    const result = await this.request<ChatResponse>("/chat", "POST", {
      session_id: sessionId,
      message,
      users_added_context: usersAddedContext,
    });
    return { reply: result.reply, proposals: result.proposals ?? [] };
  }

  applyProposal(id: number): Promise<EditProposal> {
    return this.request(`/proposals/${id}/apply`, "POST");
  }

  rejectProposal(id: number): Promise<EditProposal> {
    return this.request(`/proposals/${id}/reject`, "POST");
  }

  deleteConversation(id: string): Promise<{ deleted: boolean }> {
    return this.request(`/conversations/${encodeURIComponent(id)}`, "DELETE");
  }
}

export function toChatMessage(
  message: { role: "user" | "assistant"; content: string; proposals?: EditProposal[] },
  index: number,
): ChatMessage {
  return {
    id: `message-${index}`,
    role: message.role,
    content: message.content,
    timestamp: Date.now() + index,
    ...(message.proposals?.length ? { proposals: message.proposals } : {}),
  };
}
