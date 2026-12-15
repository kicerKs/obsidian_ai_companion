import { Notice, TFile, type App } from "obsidian";
import { MAX_IMAGES_PER_MESSAGE, checkImageFile, saveImageToVault } from "../services/attachments.js";

interface PendingImage {
  name: string;
  previewUrl: string;
  /** Object URL created here, to be released when the image is removed. */
  ownsUrl: boolean;
  /** A file picked/pasted/dropped by the user, not saved yet. */
  file?: File;
  /** Where it is saved in the vault (after saving, or when restored after a failed send). */
  path?: string;
}

/**
 * The images waiting to be sent with the next message. They are saved into the vault only when the message
 * is sent, so an image that is removed again leaves nothing behind.
 */
export class AttachmentTray {
  private items: PendingImage[] = [];

  constructor(private app: App, private container: HTMLElement) {
    this.render();
  }

  hasItems(): boolean {
    return this.items.length > 0;
  }

  addFiles(files: Iterable<File>): void {
    const problems: string[] = [];
    for (const file of files) {
      if (this.items.length >= MAX_IMAGES_PER_MESSAGE) {
        problems.push(`Do jednej wiadomości można dołączyć maksymalnie ${MAX_IMAGES_PER_MESSAGE} obrazy.`);
        break;
      }
      const problem = checkImageFile(file);
      if (problem) {
        problems.push(problem);
        continue;
      }
      this.items.push({ name: file.name, file, previewUrl: URL.createObjectURL(file), ownsUrl: true });
    }
    if (problems.length) new Notice(problems.join("\n"));
    this.render();
  }

  /** Images that are already in the vault (a failed message being edited again). */
  addSaved(paths: string[]): void {
    for (const path of paths) {
      if (this.items.length >= MAX_IMAGES_PER_MESSAGE) break;
      const file = this.app.vault.getAbstractFileByPath(path);
      if (!(file instanceof TFile)) continue;
      this.items.push({ name: file.name, path, previewUrl: this.app.vault.getResourcePath(file), ownsUrl: false });
    }
    this.render();
  }

  /** Saves what is not saved yet and returns the vault paths of all images, in order. */
  async persist(): Promise<string[]> {
    const paths: string[] = [];
    for (const item of this.items) {
      if (!item.path && item.file) {
        item.path = await saveImageToVault(this.app, item.file); // remembered, so a retry does not save it twice
      }
      if (item.path) paths.push(item.path);
    }
    return paths;
  }

  clear(): void {
    for (const item of this.items) if (item.ownsUrl) URL.revokeObjectURL(item.previewUrl);
    this.items = [];
    this.render();
  }

  private remove(item: PendingImage): void {
    if (item.ownsUrl) URL.revokeObjectURL(item.previewUrl);
    this.items = this.items.filter((candidate) => candidate !== item);
    this.render();
  }

  private render(): void {
    this.container.empty();
    this.container.classList.toggle("is-empty", this.items.length === 0);
    for (const item of this.items) {
      const tile = this.container.createDiv("ai-chat-attachment");
      tile.createEl("img", { cls: "ai-chat-attachment-img", attr: { src: item.previewUrl, alt: item.name, title: item.name } });
      const button = tile.createEl("button", {
        cls: "ai-chat-attachment-remove",
        text: "×",
        attr: { type: "button", "aria-label": "Usuń obraz", title: "Usuń obraz" },
      });
      button.addEventListener("click", () => this.remove(item));
    }
  }
}
