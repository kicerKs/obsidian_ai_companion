
import { ItemView, WorkspaceLeaf } from "obsidian";
import AIChatPlugin from "../main.js";
import { ChatSession } from "../types.js";

export const VIEW_TYPE_CHAT = "ai-chat-view";

export class ChatView extends ItemView {
  plugin: AIChatPlugin;

  constructor(leaf: WorkspaceLeaf, plugin: AIChatPlugin) {
    super(leaf);
    this.plugin = plugin;
  }

  getViewType() {
    return VIEW_TYPE_CHAT;
  }

  getDisplayText() {
    return "Czat z asystentem AI";
  }

  getIcon() {
    return "message-circle";
  }

  async onOpen() {
    this.render();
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
      main.createDiv({
        cls: "ai-chat-empty",
        text: "Nie wybrano rozmowy"
      });
      return;
    }

    this.renderChat(main, session);
  }

  // HEADER
  private renderHeader(root: HTMLElement): void {
    const header = root.createDiv("ai-chat-header");

    header.createDiv({
      cls: "ai-chat-header-title",
      text: "Czat z asystentem AI"
    });

    const actions = header.createDiv("ai-chat-header-actions");

    const newChat = actions.createEl("button", {
      text: "+",
      attr: {
        "aria-label": "Nowy czat",
        title: "Nowy czat"
      }
    });

    newChat.addEventListener("click", async () => {
      await this.plugin.storage.createSession();
      this.render();
    });
  }

  // SIDEBAR
  private renderSidebar(root: HTMLElement): void {
    const sidebar = root.createDiv("ai-chat-sidebar");

    const title = sidebar.createDiv("ai-chat-section-title");
    title.setText("CONVERSATIONS");

    const sessions = this.plugin.storage.getSessions();
    const activeId = this.plugin.storage.data.activeSessionId;

    sessions.forEach(session => {
      const item = sidebar.createDiv("ai-chat-session");

      if (session.id === activeId) {
        item.addClass("is-active");
      }

      item.createDiv({
        cls: "ai-chat-session-title",
        text: session.title
      });

      item.createDiv({
        cls: "ai-chat-session-date",
        text: this.formatDate(session.updatedAt)
      });

      item.addEventListener("click", async () => {
        await this.plugin.storage.setActiveSession(session.id);
        this.render();
      });
    });
  }

  // CHAT
  private renderChat(
    root: HTMLElement,
    session: ChatSession
  ): void {
    const chatHeader = root.createDiv("ai-chat-title");
    chatHeader.setText(session.title);

    const messages = root.createDiv("ai-chat-messages");

    if (session.messages.length === 0) {
      messages.createDiv({
        cls: "ai-chat-empty",
        text: "Rozpocznij nową rozmowę"
      });
    }

    session.messages.forEach(message => {
      const wrapper = messages.createDiv(
        `ai-chat-message ${message.role}`
      );

      const bubble = wrapper.createDiv("ai-chat-bubble");

      bubble.setText(message.content);
    });

    // INPUT
    const form = root.createEl("form", {
      cls: "ai-chat-input-area"
    });

    const textarea = form.createEl("textarea", {
      cls: "ai-chat-input",
      attr: {
        placeholder: "Jak mogę Ci pomóc?",
        rows: "2"
      }
    });

    const footer = form.createDiv("ai-chat-input-footer");

    footer.createDiv({
      cls: "ai-chat-input-hint",
      text: "Enter żeby wysłać, Shift + Enter aby przejść do nowej linii"
    });

    const sendButton = footer.createEl("button", {
      cls: "ai-chat-send",
      text: ">",
      attr: {
        type: "submit"
      }
    });

    const sendMessage = async () => {
      const content = textarea.value.trim();

      if (!content) return;

      sendButton.disabled = true;

      await this.plugin.storage.addMessage(
        session.id,
        "user",
        content
      );

      await this.plugin.storage.addMessage(
        session.id,
        "assistant",
        "Odpowiedź asystenta (placeholder)"
      );

      this.render();
    };

    form.addEventListener("submit", async event => {
      event.preventDefault();
      await sendMessage();
    });

    textarea.addEventListener("keydown", event => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        form.requestSubmit();
      }
    });

    // Automatyczne przewijanie na dół
    messages.scrollTop = messages.scrollHeight;

    // Focus na input
    textarea.focus();
  }

  private formatDate(timestamp: number): string {
    return new Date(timestamp).toLocaleDateString();
  }

  async onClose(): Promise<void> {}
}
