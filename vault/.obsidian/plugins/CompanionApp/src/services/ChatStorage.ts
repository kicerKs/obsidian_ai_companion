
import { Plugin } from "obsidian";
import { ChatData, ChatSession, ChatMessage } from "../types.js";

export class ChatStorage {
  private plugin: Plugin;
  data: ChatData;

  constructor(plugin: Plugin) {
    this.plugin = plugin;
    this.data = {
      activeSessionId: null,
      sessions: []
    };
  }

  async load(): Promise<void> {
    const saved = await this.plugin.loadData();

    if (saved && Array.isArray(saved.sessions)) {
      this.data = {
        activeSessionId: saved.activeSessionId ?? null,
        sessions: saved.sessions
      };
    }

    // Pierwsze uruchomienie – dane przykładowe
    if (this.data.sessions.length === 0) {
      this.createInitialData();
      await this.save();
    }

    // Przywrócenie aktywnego czatu
    const activeExists = this.data.sessions.some(
      session => session.id === this.data.activeSessionId
    );

    if (!activeExists) {
      const firstSession = this.data.sessions[0];
      if (firstSession) {
        this.data.activeSessionId = firstSession.id;
        await this.save();
      }
    }
  }

  private createInitialData(): void {
    const now = Date.now();

    this.data = {
      activeSessionId: "chat-demo-1",
      sessions: [
        {
          id: "chat-demo-1",
          title: "Testowa rozmowa",
          createdAt: now,
          updatedAt: now,
          messages: [
            {
              id: "msg-demo-1",
              role: "user",
              content: "Wiadomość od użytkownika",
              timestamp: now
            },
            {
              id: "msg-demo-2",
              role: "assistant",
              content: "Wiadomość od asystenta",
              timestamp: now + 1
            }
          ]
        },
        {
          id: "chat-demo-2",
          title: "Testowa rozmowa 2",
          createdAt: now + 100,
          updatedAt: now + 100,
          messages: []
        }
      ]
    };
  }

  async save(): Promise<void> {
    await this.plugin.saveData(this.data);
  }

  getSessions(): ChatSession[] {
    return [...this.data.sessions].sort(
      (a, b) => b.updatedAt - a.updatedAt
    );
  }

  getActiveSession(): ChatSession | undefined {
    return this.data.sessions.find(
      session => session.id === this.data.activeSessionId
    );
  }

  async setActiveSession(id: string): Promise<void> {
    const exists = this.data.sessions.some(
      session => session.id === id
    );

    if (!exists) return;

    this.data.activeSessionId = id;
    await this.save();
  }

  async createSession(): Promise<ChatSession> {
    const now = Date.now();

    const session: ChatSession = {
      id: `chat-${now}-${Math.random().toString(36).slice(2, 7)}`,
      title: "Nowy czat",
      createdAt: now,
      updatedAt: now,
      messages: []
    };

    this.data.sessions.push(session);
    this.data.activeSessionId = session.id;

    await this.save();

    return session;
  }

  async addMessage(
    sessionId: string,
    role: ChatMessage["role"],
    content: string
  ): Promise<void> {
    const session = this.data.sessions.find(
      item => item.id === sessionId
    );

    if (!session) return;

    const now = Date.now();

    const message: ChatMessage = {
      id: `msg-${now}-${Math.random().toString(36).slice(2, 7)}`,
      role,
      content,
      timestamp: now
    };

    session.messages.push(message);
    session.updatedAt = now;

    // Automatyczny tytuł na podstawie pierwszej wiadomości
    if (role === "user" && session.messages.length === 1) {
      session.title =
        content.length > 30
          ? content.slice(0, 30) + "..."
          : content;
    }

    await this.save();
  }
}
