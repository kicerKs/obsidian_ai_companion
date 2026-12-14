import base64
import io
import logging

from PIL import Image, UnidentifiedImageError

from services.VaultService import VaultService

logger = logging.getLogger("uvicorn.error")

ALLOWED_EXTENSIONS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
MAX_IMAGES_PER_MESSAGE = 4
MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_SIDE = 2000  # longer side in pixels; statblock text stays readable, token cost stays sane
PASSTHROUGH_BYTES = 4 * 1024 * 1024
_FORMAT_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


class ImageAttachmentError(ValueError):
    """Shown to the user, so the messages are in Polish."""


class ImageAttachmentService:
    """Images attached to chat messages. The plugin saves them in the vault; the backend gets vault paths,
    checks them, and turns them into data URLs for the model."""

    def __init__(self, vault: VaultService):
        self.vault = vault

    def validate(self, paths: list[str]) -> list[str]:
        """Returns normalized vault-relative paths, or raises ImageAttachmentError. Nothing is saved yet."""
        if len(paths) > MAX_IMAGES_PER_MESSAGE:
            raise ImageAttachmentError(f"Do jednej wiadomości można dołączyć maksymalnie {MAX_IMAGES_PER_MESSAGE} obrazy.")

        normalized: list[str] = []
        for raw in paths:
            target = self.vault.resolve_file(raw) if isinstance(raw, str) else None
            if target is None:
                raise ImageAttachmentError(f"Nie znaleziono obrazu w sejfie: {raw}")
            rel = target.relative_to(self.vault.vault_root).as_posix()
            if any(part.startswith(".") for part in rel.split("/")):
                raise ImageAttachmentError(f"Ten plik nie może zostać załączony: {rel}")
            if target.suffix.lower() not in ALLOWED_EXTENSIONS:
                raise ImageAttachmentError(f"Nieobsługiwany format obrazu ({target.suffix or 'brak rozszerzenia'}): {rel}")
            if target.stat().st_size > MAX_FILE_BYTES:
                raise ImageAttachmentError(f"Obraz jest za duży (max {MAX_FILE_BYTES // 1024 // 1024} MB): {rel}")
            try:
                with Image.open(target) as image:
                    image.verify()
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
                raise ImageAttachmentError(f"Plik nie jest poprawnym obrazem: {rel}") from exc
            if rel not in normalized:
                normalized.append(rel)
        return normalized

    def to_data_url(self, rel_path: str) -> str | None:
        """A data URL for the model, or None when the file is gone or unreadable (e.g. deleted later)."""
        target = self.vault.resolve_file(rel_path)
        if target is None:
            return None
        try:
            mime, data = self._encode(target.read_bytes())
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            logger.warning(f"[ImageAttachmentService] Cannot read '{rel_path}': {exc}")
            return None
        return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"

    @staticmethod
    def _encode(raw: bytes) -> tuple[str, bytes]:
        with Image.open(io.BytesIO(raw)) as image:
            fmt = (image.format or "").upper()
            if max(image.size) <= MAX_SIDE and len(raw) <= PASSTHROUGH_BYTES and fmt in _FORMAT_MIME:
                return _FORMAT_MIME[fmt], raw  # small enough: the original bytes, untouched

            image.load()
            image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            if fmt in ("PNG", "GIF") or "A" in image.getbands() or image.mode == "P":
                image.convert("RGBA" if "A" in image.getbands() or image.mode == "P" else "RGB").save(out, "PNG")
                return "image/png", out.getvalue()
            image.convert("RGB").save(out, "JPEG", quality=90)
            return "image/jpeg", out.getvalue()
