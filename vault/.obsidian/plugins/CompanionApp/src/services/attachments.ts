import type { App } from "obsidian";

export const MAX_IMAGES_PER_MESSAGE = 4;
export const MAX_IMAGE_BYTES = 15 * 1024 * 1024;

const EXTENSION_BY_MIME: Record<string, string> = {
  "image/png": "png",
  "image/jpeg": "jpg",
  "image/webp": "webp",
  "image/gif": "gif",
};

/** Returns a message for the user when the file can't be attached, otherwise null. */
export function checkImageFile(file: File): string | null {
  if (!(file.type in EXTENSION_BY_MIME)) {
    return `„${file.name || "plik"}” nie jest obsługiwanym obrazem (PNG, JPG, WEBP lub GIF).`;
  }
  if (file.size > MAX_IMAGE_BYTES) {
    return `„${file.name}” jest za duży (maksymalnie ${MAX_IMAGE_BYTES / 1024 / 1024} MB).`;
  }
  return null;
}

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

/** The name Obsidian gives pasted images, e.g. "Pasted image 20261214213005.png". */
function pastedName(extension: string): string {
  const d = new Date();
  const stamp = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
  return `Pasted image ${stamp}.${extension}`;
}

/**
 * Saves an image into the vault, in the attachment folder the user configured in Obsidian, and returns its
 * vault path. The backend gets this path (it never receives the pixels from the plugin), and the saved file
 * is what the statblock tool reads when the user asks to transcribe it.
 */
export async function saveImageToVault(app: App, file: File): Promise<string> {
  const extension = EXTENSION_BY_MIME[file.type] ?? "png";
  const generic = !file.name || /^image\.(png|jpe?g|gif|webp)$/i.test(file.name);
  const name = generic ? pastedName(extension) : file.name;

  const sourcePath = app.workspace.getActiveFile()?.path ?? "";
  const path = await app.fileManager.getAvailablePathForAttachment(name, sourcePath);

  const folder = path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
  if (folder && !app.vault.getAbstractFileByPath(folder)) {
    try {
      await app.vault.createFolder(folder);
    } catch {
      // created in the meantime
    }
  }
  await app.vault.createBinary(path, await file.arrayBuffer());
  return path;
}
