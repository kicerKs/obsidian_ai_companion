import type { ChatMessage, ChatSession } from "../types.js";
import { toChatMessage } from "./ApiService.js";
import type AIChatPlugin from "../main.js";

export class ChatStorage {
  data: { activeSessionId: string | null; sessions: ChatSession[] } = {
    activeSessionId: null,
    sessions: [],
  };

  constructor(private plugin: AIChatPlugin) {}

  async load(): Promise<void> {
    await this.refresh();
    const requestedId = this.plugin.settings.activeSessionId;
    const active = requestedId && this.data.sessions.some((s) => s.id === requestedId)
      ? requestedId
      : this.data.sessions[0]?.id ?? null;
    this.data.activeSessionId = active;
    if (active) await this.loadSession(active);
    this.plugin.settings.activeSessionId = active;
    await this.plugin.saveSettings();
  }

  async refresh(): Promise<void> {
    const summaries = await this.plugin.api.listConversations();
    const previous = new Map(this.data.sessions.map((session) => [session.id, session]));
    this.data.sessions = summaries.map((summary) => {
      const existing = previous.get(summary.id);
      return existing ?? {
        id: summary.id,
        title: summary.preview || "Rozmowa",
        messages: [],
        createdAt: Date.now(),
        updatedAt: Date.now(),
      };
    });
  }

  async loadSession(id: string): Promise<ChatSession> {
    const remote = await this.plugin.api.getConversation(id);
    const session = this.data.sessions.find((item) => item.id === id);
    const messages = remote.messages.map((message, index) => toChatMessage(message, index));
    const loaded: ChatSession = session ?? {
      id,
      title: messages.find((m) => m.role === "user")?.content.slice(0, 40) || "Rozmowa",
      messages,
      createdAt: Date.now(),
      updatedAt: Date.now(),
    };
    loaded.messages = messages;
    if (!session) this.data.sessions.unshift(loaded);
    return loaded;
  }

  getSessions(): ChatSession[] {
    return [...this.data.sessions].sort((a, b) => b.updatedAt - a.updatedAt);
  }

  getActiveSession(): ChatSession | undefined {
    return this.data.sessions.find((session) => session.id === this.data.activeSessionId);
  }

  async setActiveSession(id: string): Promise<void> {
    const session = await this.loadSession(id);
    this.data.activeSessionId = session.id;
    this.plugin.settings.activeSessionId = session.id;
    await this.plugin.saveSettings();
  }

  async createSession(): Promise<ChatSession> {
    const now = Date.now();
    const session: ChatSession = {
      id: crypto.randomUUID(),
      title: "Nowy czat",
      createdAt: now,
      updatedAt: now,
      messages: [],
    };
    this.data.sessions.unshift(session);
    this.data.activeSessionId = session.id;
    this.plugin.settings.activeSessionId = session.id;
    await this.plugin.saveSettings();
    return session;
  }

  /**
   * Sends a message and resolves with the assistant's reply.
   * `onUserMessage` fires right after the user's message is added locally,
   * i.e. before the (slow) backend call, so the UI can show it together with
   * a loading indicator.
   */
  async sendMessage(
    sessionId: string,
    content: string,
    onUserMessage?: (message: ChatMessage) => void,
  ): Promise<ChatMessage> {
    const session = this.data.sessions.find((item) => item.id === sessionId);
    if (!session) throw new Error("Nie znaleziono aktywnej rozmowy.");

    const now = Date.now();
    const userMessage: ChatMessage = {
      id: `user-${now}`, role: "user", content, timestamp: now,
    };
    session.messages.push(userMessage);
    if (session.messages.length === 1) {
      session.title = content.length > 40 ? `${content.slice(0, 40)}…` : content;
    }
    onUserMessage?.(userMessage);

    try {
      const { reply, proposals } = await this.plugin.api.sendMessage(sessionId, content);
      const assistantMessage: ChatMessage = {
        id: `assistant-${Date.now()}`, role: "assistant", content: reply, timestamp: Date.now(),
        ...(proposals.length ? { proposals } : {}),
      };
      session.messages.push(assistantMessage);
      session.updatedAt = Date.now();
      await this.refresh();
      return assistantMessage;
    } catch (error) {
      // Backend zapisuje wiadomość użytkownika przed generowaniem odpowiedzi;
      // odświeżenie historii pozwala zachować stan zgodny z serwerem.
      try { await this.loadSession(sessionId); } catch { /* zachowaj lokalny wpis */ }
      throw error;
    }
  }

  async deleteSession(id: string): Promise<void> {
    await this.plugin.api.deleteConversation(id);
    this.data.sessions = this.data.sessions.filter((session) => session.id !== id);
    if (this.data.activeSessionId === id) {
      this.data.activeSessionId = this.data.sessions[0]?.id ?? null;
      this.plugin.settings.activeSessionId = this.data.activeSessionId;
      if (this.data.activeSessionId) await this.loadSession(this.data.activeSessionId);
      await this.plugin.saveSettings();
    }
  }
}
