import { Modal, type App } from "obsidian";

export interface ConfirmOptions {
  title: string;
  message: string;
  confirmText: string;
  onConfirm: () => void | Promise<void>;
}

/** A small "are you sure?" dialog for destructive actions. */
export class ConfirmModal extends Modal {
  constructor(app: App, private options: ConfirmOptions) {
    super(app);
  }

  onOpen(): void {
    const { contentEl } = this;
    contentEl.empty();
    contentEl.createEl("h3", { text: this.options.title });
    contentEl.createEl("p", { text: this.options.message });

    const buttons = contentEl.createDiv("ai-chat-confirm-buttons");
    const cancel = buttons.createEl("button", { text: "Anuluj" });
    const confirm = buttons.createEl("button", { cls: "mod-warning", text: this.options.confirmText });
    cancel.addEventListener("click", () => this.close());
    confirm.addEventListener("click", () => {
      this.close();
      void this.options.onConfirm();
    });
    cancel.focus();
  }

  onClose(): void {
    this.contentEl.empty();
  }
}
