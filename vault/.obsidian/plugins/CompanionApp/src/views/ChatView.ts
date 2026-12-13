import { ItemView, Notice, WorkspaceLeaf } from "obsidian";
import AIChatPlugin from "../main.js";
import type { ChatSession } from "../types.js";

export const VIEW_TYPE_CHAT = "ai-chat-view";

export class ChatView extends ItemView {
  plugin: AIChatPlugin;

  constructor(leaf: WorkspaceLeaf, plugin: AIChatPlugin) {
    super(leaf);
    this.plugin = plugin;
  }

  getViewType() { return VIEW_TYPE_CHAT; }
  getDisplayText() { return "Czat z asystentem AI"; }
  getIcon() { return "message-circle"; }

  async onOpen(): Promise<void> {
    await this.refreshFromBackend();
  }

  private async refreshFromBackend(): Promise<void> {
    try {
      await this.plugin.storage.refresh();
      let activeId = this.plugin.storage.data.activeSessionId;
      if (!activeId && this.plugin.storage.data.sessions.length > 0) {
        activeId = this.plugin.storage.data.sessions[0].id;
        this.plugin.storage.data.activeSessionId = activeId;
        this.plugin.settings.activeSessionId = activeId;
        await this.plugin.saveSettings();
      }
      if (activeId && this.plugin.storage.data.sessions.some((s) => s.id === activeId)) {
        await this.plugin.storage.loadSession(activeId);
      }
      this.render();
    } catch (error) {
      this.render();
      new Notice(error instanceof Error ? error.message : String(error));
    }
  }

  private render(): void {
    const root = this.contentEl;
    root.empty();
    root.addClass("ai-chat-view");
    this.renderHeader(root);
    const layout = root.createDiv("ai-chat-layout");
    this.renderSidebar(layout);
    const main = layout.createDiv("ai-chat-main");
    const session = this.plugin.storage.getActiveSession();
    if (!session) {
      main.createDiv({ cls: "ai-chat-empty", text: "Brak rozmów. Utwórz nowy czat lub sprawdź połączenie z backendem." });
      return;
    }
    this.renderChat(main, session);
  }

  private renderHeader(root: HTMLElement): void {
    const header = root.createDiv("ai-chat-header");
    header.createDiv({ cls: "ai-chat-header-title", text: "Czat z asystentem AI" });
    const actions = header.createDiv("ai-chat-header-actions");
    const refresh = actions.createEl("button", { text: "↻", attr: { title: "Odśwież rozmowy", "aria-label": "Odśwież rozmowy" } });
    refresh.addEventListener("click", () => void this.refreshFromBackend());
    const newChat = actions.createEl("button", { text: "+", attr: { "aria-label": "Nowy czat", title: "Nowy czat" } });
    newChat.addEventListener("click", async () => {
      await this.plugin.storage.createSession();
      this.render();
    });
  }

  private renderSidebar(root: HTMLElement): void {
    const sidebar = root.createDiv("ai-chat-sidebar");
    sidebar.createDiv({ cls: "ai-chat-section-title", text: "ROZMOWY" });
    const sessions = this.plugin.storage.getSessions();
    const activeId = this.plugin.storage.data.activeSessionId;
    sessions.forEach((session) => {
      const item = sidebar.createDiv("ai-chat-session");
      if (session.id === activeId) item.addClass("is-active");
      item.createDiv({ cls: "ai-chat-session-title", text: session.title });
      item.createDiv({ cls: "ai-chat-session-date", text: this.formatDate(session.updatedAt) });
      item.addEventListener("click", async () => {
        try {
          await this.plugin.storage.setActiveSession(session.id);
          this.render();
        } catch (error) {
          new Notice(error instanceof Error ? error.message : String(error));
        }
      });
    });
  }

  private renderChat(root: HTMLElement, session: ChatSession): void {
    root.createDiv({ cls: "ai-chat-title", text: session.title });
    const messages = root.createDiv("ai-chat-messages");
    if (session.messages.length === 0) {
      messages.createDiv({ cls: "ai-chat-empty", text: "Rozpocznij nową rozmowę" });
    }
    session.messages.forEach((message) => {
      const wrapper = messages.createDiv(`ai-chat-message ${message.role}`);
      wrapper.createDiv("ai-chat-bubble").setText(message.content);
    });

    const form = root.createEl("form", { cls: "ai-chat-input-area" });
    const textarea = form.createEl("textarea", {
      cls: "ai-chat-input",
      attr: { placeholder: "Jak mogę Ci pomóc?", rows: "2" },
    });
    const footer = form.createDiv("ai-chat-input-footer");
    footer.createDiv({ cls: "ai-chat-input-hint", text: "Enter żeby wysłać, Shift + Enter aby przejść do nowej linii" });
    const sendButton = footer.createEl("button", { cls: "ai-chat-send", text: "Wyślij", attr: { type: "submit" } });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const content = textarea.value.trim();
      if (!content || sendButton.disabled) return;
      sendButton.disabled = true;
      textarea.disabled = true;
      sendButton.setText("Wysyłanie…");
      try {
        await this.plugin.storage.sendMessage(session.id, content);
        this.render();
      } catch (error) {
        new Notice(error instanceof Error ? error.message : String(error));
        this.render();
      }
    });

    textarea.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    messages.scrollTop = messages.scrollHeight;
    textarea.focus();
  }

  private formatDate(timestamp: number): string {
    return new Date(timestamp).toLocaleDateString();
  }

  async onClose(): Promise<void> {}
}
