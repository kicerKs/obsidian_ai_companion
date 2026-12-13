import { requestUrl } from "obsidian";
import type { ChatMessage } from "../types.js";

export interface ApiConversationSummary {
  id: string;
  preview: string;
}

export interface ApiConversation {
  id: string;
  messages: Array<{ role: "user" | "assistant"; content: string }>;
}

interface ChatResponse {
  session_id: string;
  reply: string;
}

export class ApiService {
  constructor(private baseUrl: string) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  setBaseUrl(url: string): void {
    this.baseUrl = url.replace(/\/+$/, "");
  }

  private async request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
    try {
      const response = await requestUrl({
        url: `${this.baseUrl}${path}`,
        method,
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        headers: body === undefined ? undefined : { "Content-Type": "application/json" },
        throw: false,
      });

      if (response.status < 200 || response.status >= 300) {
        const detail = response.json?.detail;
        throw new Error(typeof detail === "string" ? detail : `HTTP ${response.status}`);
      }
      return response.json as T;
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      throw new Error(`Nie można połączyć się z backendem (${this.baseUrl}). ${message}`);
    }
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

  async sendMessage(sessionId: string, message: string, usersAddedContext = ""): Promise<string> {
    const result = await this.request<ChatResponse>("/chat", "POST", {
      session_id: sessionId,
      message,
      users_added_context: usersAddedContext,
    });
    return result.reply;
  }

  deleteConversation(id: string): Promise<{ deleted: boolean }> {
    return this.request(`/conversations/${encodeURIComponent(id)}`, "DELETE");
  }
}

export function toChatMessage(
  message: { role: "user" | "assistant"; content: string },
  index: number,
): ChatMessage {
  return {
    id: `message-${index}`,
    role: message.role,
    content: message.content,
    timestamp: Date.now() + index,
  };
}
