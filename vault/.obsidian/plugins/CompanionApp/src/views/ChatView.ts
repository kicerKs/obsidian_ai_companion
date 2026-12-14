import { ItemView, Keymap, MarkdownRenderer, Notice, WorkspaceLeaf } from "obsidian";
import AIChatPlugin from "../main.js";
import type { ChatMessage, ChatSession } from "../types.js";
import { renderProposals } from "./ProposalCard.js";
import { typewrite, type TypewriterHandle } from "../utils/typewriter.js";

export const VIEW_TYPE_CHAT = "ai-chat-view";

export class ChatView extends ItemView {
  plugin: AIChatPlugin;
  private sidebarEl: HTMLElement | null = null;
  private activeTyping: TypewriterHandle | null = null;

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
      const first = this.plugin.storage.data.sessions[0];
      if (!activeId && first) {
        activeId = first.id;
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
    this.activeTyping?.finish();
    this.activeTyping = null;

    const root = this.contentEl;
    root.empty();
    root.addClass("ai-chat-view");
    this.renderHeader(root);
    const layout = root.createDiv("ai-chat-layout");
    this.sidebarEl = layout.createDiv("ai-chat-sidebar");
    this.fillSidebar();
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
    newChat.addEventListener("click", () => {
      void this.plugin.storage.createSession().then(() => this.render());
    });
  }

  private fillSidebar(): void {
    const sidebar = this.sidebarEl;
    if (!sidebar) return;
    sidebar.empty();
    sidebar.createDiv({ cls: "ai-chat-section-title", text: "ROZMOWY" });
    const sessions = this.plugin.storage.getSessions();
    const activeId = this.plugin.storage.data.activeSessionId;
    sessions.forEach((session) => {
      const item = sidebar.createDiv("ai-chat-session");
      if (session.id === activeId) item.addClass("is-active");
      item.createDiv({ cls: "ai-chat-session-title", text: session.title });
      item.createDiv({ cls: "ai-chat-session-date", text: this.formatDate(session.updatedAt) });
      item.addEventListener("click", () => {
        void this.plugin.storage.setActiveSession(session.id)
          .then(() => this.render())
          .catch((error: unknown) => {
            new Notice(error instanceof Error ? error.message : String(error));
          });
      });
    });
  }

  private renderChat(root: HTMLElement, session: ChatSession): void {
    const titleEl = root.createDiv({ cls: "ai-chat-title", text: session.title });
    const messagesEl = root.createDiv("ai-chat-messages");
    if (session.messages.length === 0) {
      messagesEl.createDiv({ cls: "ai-chat-empty", text: "Rozpocznij nową rozmowę" });
    }

    // --- scrolling: follow new content, unless the user scrolled up ---
    let stickToBottom = true;
    const isNearBottom = () => messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight < 80;
    messagesEl.addEventListener("scroll", () => { stickToBottom = isNearBottom(); });
    const scrollToBottom = (force = false) => {
      if (!force && !stickToBottom) return;
      messagesEl.scrollTop = messagesEl.scrollHeight;
      stickToBottom = true;
    };

    // --- links to notes inside bot replies ---
    messagesEl.addEventListener("click", (event) => {
      const link = (event.target as HTMLElement | null)?.closest("a.internal-link");
      if (!link) return;
      event.preventDefault();
      const href = link.getAttribute("data-href") ?? link.getAttribute("href");
      if (href) void this.app.workspace.openLinkText(href, "", Keymap.isModEvent(event));
    });

    // History is rendered without animation. Wrappers are created
    // synchronously, so the order is kept even though markdown renders async.
    void Promise.all(
      session.messages.map((message) => this.renderMessage(messagesEl, message, false, scrollToBottom)),
    ).then(() => scrollToBottom(true));

    const form = root.createEl("form", { cls: "ai-chat-input-area" });
    const textarea = form.createEl("textarea", {
      cls: "ai-chat-input",
      attr: { placeholder: "Jak mogę Ci pomóc?", rows: "2" },
    });
    const footer = form.createDiv("ai-chat-input-footer");
    footer.createDiv({ cls: "ai-chat-input-hint", text: "Enter żeby wysłać, Shift + Enter aby przejść do nowej linii" });
    const sendButton = footer.createEl("button", { cls: "ai-chat-send", text: "Wyślij", attr: { type: "submit" } });

    const setBusy = (busy: boolean) => {
      sendButton.disabled = busy;
      textarea.disabled = busy;
      sendButton.setText(busy ? "Wysyłanie…" : "Wyślij");
      if (!busy) textarea.focus();
    };

    const send = async (): Promise<void> => {
      const content = textarea.value.trim();
      if (!content || sendButton.disabled) return;

      // a reply that is still being typed out is completed first
      this.activeTyping?.finish();
      textarea.value = "";
      setBusy(true);

      const pending: { indicator: HTMLElement | null } = { indicator: null };
      try {
        const reply = await this.plugin.storage.sendMessage(session.id, content, (userMessage) => {
          // user message shows up at once, with the loading indicator below it
          void this.renderMessage(messagesEl, userMessage, false, scrollToBottom);
          messagesEl.querySelector(".ai-chat-empty")?.remove();
          pending.indicator = this.showTypingIndicator(messagesEl);
          scrollToBottom(true);
        });
        pending.indicator?.remove();

        // the user may have switched to another chat while waiting
        if (!messagesEl.isConnected) return;
        this.fillSidebar();
        titleEl.setText(session.title);
        void this.renderMessage(messagesEl, reply, !prefersReducedMotion(), scrollToBottom);
      } catch (error) {
        new Notice(error instanceof Error ? error.message : String(error));
        if (messagesEl.isConnected) this.render();
        return;
      } finally {
        if (messagesEl.isConnected) setBusy(false);
      }
    };

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      void send();
    });

    textarea.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    textarea.focus();
  }

  /**
   * User messages are plain text; assistant messages are rendered as markdown
   * (the same renderer Obsidian uses for notes, so links, code blocks, tables
   * and other plugins' code blocks work). With `animate` the rendered result
   * is typed out letter by letter.
   */
  private async renderMessage(
    container: HTMLElement,
    message: ChatMessage,
    animate: boolean,
    onProgress: () => void,
  ): Promise<void> {
    const wrapper = container.createDiv(`ai-chat-message ${message.role}`);
    const bubble = wrapper.createDiv("ai-chat-bubble");

    if (message.role === "user") {
      bubble.setText(message.content);
      return;
    }

    bubble.addClass("is-markdown");
    const body = bubble.createDiv("ai-chat-markdown markdown-rendered");
    const text = message.content.trim() ? message.content : "*Asystent nie zwrócił odpowiedzi.*";
    try {
      await MarkdownRenderer.render(this.app, text, body, "", this);
    } catch {
      body.empty();
      body.setText(message.content); // never lose a reply because of a rendering error
      return;
    }

    // proposed note changes appear under the text, once it is fully shown
    const showProposals = (): void => {
      if (!message.proposals?.length) return;
      renderProposals(bubble, message.proposals, { app: this.app, api: this.plugin.api });
      onProgress();
    };

    if (animate && body.isConnected) {
      this.activeTyping = typewrite(body, {
        onProgress,
        onDone: () => {
          this.activeTyping = null;
          showProposals();
        },
      });
    } else {
      showProposals();
    }
  }

  private showTypingIndicator(container: HTMLElement): HTMLElement {
    const wrapper = container.createDiv("ai-chat-message assistant ai-chat-typing");
    const bubble = wrapper.createDiv({
      cls: "ai-chat-bubble",
      attr: { role: "status", "aria-label": "Asystent przygotowuje odpowiedź" },
    });
    const dots = bubble.createDiv("ai-chat-dots");
    for (let i = 0; i < 3; i++) dots.createSpan("ai-chat-dot");
    return wrapper;
  }

  private formatDate(timestamp: number): string {
    return new Date(timestamp).toLocaleDateString();
  }

  onClose(): Promise<void> {
    this.activeTyping?.finish();
    return Promise.resolve();
  }
}

function prefersReducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
