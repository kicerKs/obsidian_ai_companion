import { ItemView, Keymap, MarkdownRenderer, Notice, TFile, WorkspaceLeaf, setIcon } from "obsidian";
import AIChatPlugin from "../main.js";
import type { ChatMessage, ChatSession } from "../types.js";
import { MAX_TITLE_LENGTH } from "../services/ChatStorage.js";
import { AttachmentTray } from "./AttachmentTray.js";
import { ConfirmModal } from "./ConfirmModal.js";
import { renderProposals } from "./ProposalCard.js";
import { typewrite, type TypewriterHandle } from "../utils/typewriter.js";

export const VIEW_TYPE_CHAT = "ai-chat-view";

/** What the buttons under a message that could not be sent do. `elements` are its DOM nodes. */
interface FailureHandlers {
  retry(message: ChatMessage, elements: HTMLElement[]): void;
  cancel(message: ChatMessage, elements: HTMLElement[]): void;
}

export class ChatView extends ItemView {
  plugin: AIChatPlugin;
  private sidebarEl: HTMLElement | null = null;
  private activeTyping: TypewriterHandle | null = null;
  /** The chat that is waiting for the model's answer (it can't be deleted meanwhile). */
  private busySessionId: string | null = null;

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
      const titleEl = item.createDiv({ cls: "ai-chat-session-title", text: session.title, attr: { title: session.title } });
      item.createDiv({ cls: "ai-chat-session-date", text: this.formatDate(session.updatedAt) });
      const rename = item.createEl("button", {
        cls: "ai-chat-session-action ai-chat-session-rename clickable-icon",
        attr: { type: "button", title: "Zmień nazwę rozmowy", "aria-label": "Zmień nazwę rozmowy" },
      });
      setIcon(rename, "pencil");
      rename.addEventListener("click", (event) => {
        event.stopPropagation();
        this.startRename(item, session);
      });
      titleEl.addEventListener("dblclick", (event) => {
        event.stopPropagation();
        this.startRename(item, session);
      });
      const remove = item.createEl("button", {
        cls: "ai-chat-session-action ai-chat-session-delete clickable-icon",
        attr: { type: "button", title: "Usuń rozmowę", "aria-label": "Usuń rozmowę" },
      });
      setIcon(remove, "trash-2");
      remove.addEventListener("click", (event) => {
        event.stopPropagation(); // do not open the chat that is being deleted
        this.confirmDelete(session);
      });
      item.addEventListener("click", () => {
        if (session.id === this.plugin.storage.data.activeSessionId) return; // already open; redrawing would also close a rename field
        void this.plugin.storage.setActiveSession(session.id)
          .then(() => this.render())
          .catch((error: unknown) => {
            new Notice(error instanceof Error ? error.message : String(error));
          });
      });
    });
  }

  /** Replaces the name in the sidebar with a text field. Enter or leaving the field saves, Escape cancels. */
  private startRename(item: HTMLElement, session: ChatSession): void {
    const titleEl = item.querySelector<HTMLElement>(".ai-chat-session-title");
    if (!titleEl || item.querySelector(".ai-chat-session-edit")) return;

    const input = item.createEl("input", {
      cls: "ai-chat-session-edit",
      attr: { type: "text", value: session.title, maxlength: String(MAX_TITLE_LENGTH), "aria-label": "Nazwa rozmowy" },
    });
    titleEl.replaceWith(input);
    input.addEventListener("click", (event) => event.stopPropagation()); // do not open the chat
    input.focus();
    input.select();

    let done = false;
    const finish = async (save: boolean): Promise<void> => {
      if (done) return;
      done = true;
      if (save) {
        try {
          await this.plugin.storage.renameSession(session.id, input.value);
        } catch (error) {
          new Notice(error instanceof Error ? error.message : String(error));
        }
      }
      this.fillSidebar();
      const heading = this.containerEl.querySelector<HTMLElement>(".ai-chat-title");
      if (heading && this.plugin.storage.data.activeSessionId === session.id) heading.setText(session.title);
    };
    input.addEventListener("keydown", (event) => {
      event.stopPropagation();
      if (event.key === "Enter") {
        event.preventDefault();
        void finish(true);
      } else if (event.key === "Escape") {
        event.preventDefault();
        void finish(false);
      }
    });
    input.addEventListener("blur", () => void finish(true));
  }

  private confirmDelete(session: ChatSession): void {
    if (this.busySessionId === session.id) {
      new Notice("Poczekaj na odpowiedź asystenta, zanim usuniesz tę rozmowę.");
      return;
    }
    new ConfirmModal(this.app, {
      title: "Usunąć rozmowę?",
      message: `„${session.title}” zostanie trwale usunięta razem z historią. ` +
        "Obrazy i notatki w sejfie pozostaną bez zmian.",
      confirmText: "Usuń",
      onConfirm: async () => {
        try {
          await this.plugin.storage.deleteSession(session.id);
        } catch (error) {
          new Notice(error instanceof Error ? error.message : String(error));
          return;
        }
        this.render();
      },
    }).open();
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

    // --- input area ---
    const form = root.createEl("form", { cls: "ai-chat-input-area" });
    const tray = new AttachmentTray(this.app, form.createDiv("ai-chat-attachments"));
    const textarea = form.createEl("textarea", {
      cls: "ai-chat-input",
      attr: { placeholder: "Jak mogę Ci pomóc?", rows: "2" },
    });
    const fileInput = form.createEl("input", {
      cls: "ai-chat-file-input",
      attr: { type: "file", accept: "image/png,image/jpeg,image/webp,image/gif", multiple: "", tabindex: "-1" },
    });
    const footer = form.createDiv("ai-chat-input-footer");
    const attachButton = footer.createEl("button", {
      cls: "ai-chat-attach clickable-icon",
      attr: {
        type: "button",
        title: "Dodaj obraz (można też wkleić go lub przeciągnąć tutaj)",
        "aria-label": "Dodaj obraz",
      },
    });
    setIcon(attachButton, "image-plus");
    footer.createDiv({ cls: "ai-chat-input-hint", text: "Enter żeby wysłać, Shift + Enter aby przejść do nowej linii" });
    const sendButton = footer.createEl("button", { cls: "ai-chat-send", text: "Wyślij", attr: { type: "submit" } });

    const setBusy = (busy: boolean) => {
      sendButton.disabled = busy;
      textarea.disabled = busy;
      attachButton.disabled = busy;
      sendButton.setText(busy ? "Wysyłanie…" : "Wyślij");
      if (!busy) textarea.focus();
    };

    // --- adding images: button, paste, drag and drop ---
    attachButton.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => {
      if (fileInput.files) tray.addFiles(Array.from(fileInput.files));
      fileInput.value = "";
    });
    textarea.addEventListener("paste", (event) => {
      const images = Array.from(event.clipboardData?.files ?? []).filter((file) => file.type.startsWith("image/"));
      if (images.length === 0) return; // plain text: normal paste
      event.preventDefault();
      tray.addFiles(images);
    });
    const dragHasFiles = (event: DragEvent) => Array.from(event.dataTransfer?.types ?? []).includes("Files");
    form.addEventListener("dragover", (event) => {
      if (!dragHasFiles(event) || sendButton.disabled) return;
      event.preventDefault();
      form.classList.add("is-dragover");
    });
    form.addEventListener("dragleave", (event) => {
      if (event.relatedTarget instanceof Node && form.contains(event.relatedTarget)) return;
      form.classList.remove("is-dragover");
    });
    form.addEventListener("drop", (event) => {
      if (!dragHasFiles(event)) return;
      event.preventDefault();
      event.stopPropagation(); // Obsidian must not also import the dropped file
      form.classList.remove("is-dragover");
      if (!sendButton.disabled) tray.addFiles(Array.from(event.dataTransfer?.files ?? []));
    });

    // --- sending ---
    /** Sends a message whose images are already saved in the vault, and shows the answer. */
    const deliver = async (content: string, imagePaths: string[]): Promise<void> => {
      // a reply that is still being typed out is completed first
      this.activeTyping?.finish();
      setBusy(true);
      this.busySessionId = session.id;

      const pending: { indicator: HTMLElement | null } = { indicator: null };
      try {
        const reply = await this.plugin.storage.sendMessage(session.id, content, imagePaths, (userMessage) => {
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
      } catch {
        // the message is now marked as failed: drawing the chat again shows it with Retry / Cancel
        if (messagesEl.isConnected) this.render();
      } finally {
        if (this.busySessionId === session.id) this.busySessionId = null;
        if (messagesEl.isConnected) setBusy(false);
      }
    };

    const send = async (): Promise<void> => {
      const content = textarea.value.trim();
      if ((!content && !tray.hasItems()) || sendButton.disabled) return;

      setBusy(true); // saving the images can take a moment
      let imagePaths: string[];
      try {
        imagePaths = await tray.persist();
      } catch (error) {
        new Notice(`Nie udało się zapisać obrazu w sejfie: ${error instanceof Error ? error.message : String(error)}`);
        setBusy(false);
        return;
      }
      textarea.value = "";
      tray.clear();
      await deliver(content, imagePaths);
    };

    // --- a message the backend could not answer ---
    const takeBack = (message: ChatMessage, elements: HTMLElement[]): ChatMessage | undefined => {
      if (sendButton.disabled) return undefined;
      const failed = this.plugin.storage.discardFailed(session.id, message.id);
      if (failed) elements.forEach((element) => element.remove());
      return failed;
    };
    const failure: FailureHandlers = {
      retry: (message, elements) => {
        const failed = takeBack(message, elements);
        if (failed) void deliver(failed.content, failed.images ?? []);
      },
      cancel: (message, elements) => {
        const failed = takeBack(message, elements);
        if (!failed) return;
        // nothing is lost: the text and images go back into the input
        textarea.value = failed.content + (textarea.value ? `\n${textarea.value}` : "");
        tray.addSaved(failed.images ?? []);
        titleEl.setText(session.title);
        this.fillSidebar();
        if (session.messages.length === 0) {
          messagesEl.createDiv({ cls: "ai-chat-empty", text: "Rozpocznij nową rozmowę" });
        }
        textarea.focus();
      },
    };

    // History is rendered without animation. Wrappers are created
    // synchronously, so the order is kept even though markdown renders async.
    void Promise.all(
      session.messages.map((message) => this.renderMessage(messagesEl, message, false, scrollToBottom, failure)),
    ).then(() => scrollToBottom(true));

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
   * User messages are plain text (with thumbnails of attached images); assistant messages are rendered as markdown
   * (the same renderer Obsidian uses for notes, so links, code blocks, tables
   * and other plugins' code blocks work). With `animate` the rendered result
   * is typed out letter by letter.
   */
  private async renderMessage(
    container: HTMLElement,
    message: ChatMessage,
    animate: boolean,
    onProgress: () => void,
    failure?: FailureHandlers,
  ): Promise<void> {
    const wrapper = container.createDiv(`ai-chat-message ${message.role}`);
    const bubble = wrapper.createDiv("ai-chat-bubble");

    if (message.role === "user") {
      if (message.images?.length) this.renderMessageImages(bubble, message.images);
      if (message.content) bubble.createDiv({ cls: "ai-chat-bubble-text", text: message.content });

      if (message.status === "failed") {
        wrapper.addClass("is-failed");
        const notice = container.createDiv("ai-chat-failure");
        notice.createDiv({
          cls: "ai-chat-failure-text",
          text: `Wiadomość nie została wysłana. ${message.error ?? ""}`.trim(),
        });
        const actions = notice.createDiv("ai-chat-failure-actions");
        const retry = actions.createEl("button", { cls: "mod-cta", text: "Spróbuj ponownie" });
        const cancel = actions.createEl("button", { text: "Anuluj" });
        retry.addEventListener("click", () => failure?.retry(message, [wrapper, notice]));
        cancel.addEventListener("click", () => failure?.cancel(message, [wrapper, notice]));
      }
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

  /** Thumbnails of the images attached to a message (they live in the vault; click opens one). */
  private renderMessageImages(bubble: HTMLElement, paths: string[]): void {
    const row = bubble.createDiv("ai-chat-bubble-images");
    for (const path of paths) {
      const file = this.app.vault.getAbstractFileByPath(path);
      if (file instanceof TFile) {
        const image = row.createEl("img", {
          cls: "ai-chat-thumb",
          attr: { src: this.app.vault.getResourcePath(file), alt: file.name, title: file.path },
        });
        image.addEventListener("click", () => void this.app.workspace.openLinkText(path, "", false));
      } else {
        row.createSpan({ cls: "ai-chat-thumb-missing", text: `${path.split("/").pop() ?? path} (nie ma już w sejfie)` });
      }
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
