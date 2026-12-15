import type { ChatMessage, ChatSession } from "../types.js";
import { ApiError, toChatMessage } from "./ApiService.js";
import type AIChatPlugin from "../main.js";

export const MAX_TITLE_LENGTH = 80;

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
      if (existing) {
        if (summary.title && !existing.titleNotSynced) existing.title = summary.title;
        return existing;
      }
      return {
        id: summary.id,
        title: summary.title || summary.preview || "Rozmowa",
        messages: [],
        createdAt: Date.now(),
        updatedAt: Date.now(),
      };
    });
  }

  async loadSession(id: string): Promise<ChatSession> {
    const session = this.data.sessions.find((item) => item.id === id);
    let remote;
    try {
      remote = await this.plugin.api.getConversation(id);
    } catch (error) {
      // a new chat exists only in the plugin until its first message is answered
      if (session && error instanceof ApiError && error.status === 404) return session;
      throw error;
    }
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
   *
   * If the backend cannot answer it stores nothing, so on failure the message is only marked as
   * failed here (see `discardFailed`) and the error is rethrown.
   */
  async sendMessage(
    sessionId: string,
    content: string,
    images: string[] = [],
    onUserMessage?: (message: ChatMessage) => void,
  ): Promise<ChatMessage> {
    const session = this.data.sessions.find((item) => item.id === sessionId);
    if (!session) throw new Error("Nie znaleziono aktywnej rozmowy.");

    // an earlier message that failed was never stored: it must not stay once the user moves on
    session.messages = session.messages.filter((message) => message.status !== "failed");

    const now = Date.now();
    const userMessage: ChatMessage = {
      id: `user-${now}`, role: "user", content, timestamp: now,
      ...(images.length ? { images } : {}),
    };
    session.messages.push(userMessage);
    if (session.messages.length === 1 && !session.titleNotSynced) {
      session.title = this.titleFor(content); // a name the user already gave is kept
    }
    onUserMessage?.(userMessage);

    try {
      const { reply, proposals } = await this.plugin.api.sendMessage(sessionId, content, images);
      const assistantMessage: ChatMessage = {
        id: `assistant-${Date.now()}`, role: "assistant", content: reply, timestamp: Date.now(),
        ...(proposals.length ? { proposals } : {}),
      };
      session.messages.push(assistantMessage);
      session.updatedAt = Date.now();
      if (session.titleNotSynced) await this.syncTitle(session);
      await this.refresh();
      return assistantMessage;
    } catch (error) {
      userMessage.status = "failed";
      userMessage.error = error instanceof Error ? error.message : String(error);
      throw error;
    }
  }

  /** Removes a failed message from the chat and returns it (so it can be retried or edited). */
  discardFailed(sessionId: string, messageId: string): ChatMessage | undefined {
    const session = this.data.sessions.find((item) => item.id === sessionId);
    const message = session?.messages.find((item) => item.id === messageId && item.status === "failed");
    if (!session || !message) return undefined;
    session.messages = session.messages.filter((item) => item !== message);
    if (session.messages.length === 0) session.title = "Nowy czat";
    return message;
  }

  /**
   * Gives a chat a new name. Returns an error message for the user when the name is not acceptable.
   * A chat that has no answered message yet exists only here, so its name is sent once it is stored.
   */
  async renameSession(id: string, rawTitle: string): Promise<void> {
    const session = this.data.sessions.find((item) => item.id === id);
    if (!session) throw new Error("Nie znaleziono rozmowy.");
    const title = rawTitle.split(/\s+/).filter(Boolean).join(" ");
    if (!title) throw new Error("Nazwa rozmowy nie może być pusta.");
    if (title.length > MAX_TITLE_LENGTH) {
      throw new Error(`Nazwa rozmowy może mieć maksymalnie ${MAX_TITLE_LENGTH} znaków.`);
    }
    if (title === session.title) return;

    try {
      await this.plugin.api.renameConversation(id, title);
      session.titleNotSynced = false;
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) throw error;
      session.titleNotSynced = true; // not stored on the backend yet: sent after the first answer
    }
    session.title = title;
  }

  private async syncTitle(session: ChatSession): Promise<void> {
    try {
      await this.plugin.api.renameConversation(session.id, session.title);
      session.titleNotSynced = false;
    } catch {
      // stays marked; it is tried again after the next answer
    }
  }

  private titleFor(content: string): string {
    const text = content.trim();
    if (!text) return "Obraz";
    return text.length > 40 ? `${text.slice(0, 40)}…` : text;
  }

  async deleteSession(id: string): Promise<void> {
    try {
      await this.plugin.api.deleteConversation(id);
    } catch (error) {
      // nothing was ever stored for a chat without an answered message: there is nothing to delete
      if (!(error instanceof ApiError && error.status === 404)) throw error;
    }
    this.data.sessions = this.data.sessions.filter((session) => session.id !== id);
    if (this.data.activeSessionId === id) {
      this.data.activeSessionId = this.getSessions()[0]?.id ?? null;
      this.plugin.settings.activeSessionId = this.data.activeSessionId;
      if (this.data.activeSessionId) await this.loadSession(this.data.activeSessionId);
      await this.plugin.saveSettings();
    }
  }
}
