import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Callable

from PIL import Image, UnidentifiedImageError

from ir.infer import read_statblock
from services.VaultService import VaultService

DEFAULT_OUTPUT_FOLDER = "3. Bestiariusz"
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class StatblockService:
    """Transcribes D&D statblock images from the vault into Markdown notes."""

    def __init__(
        self,
        vault: VaultService,
        output_folder: str | None = None,
        on_note_saved: Callable[[], Any] | None = None,
    ):
        self.vault = vault
        configured = output_folder or os.getenv("STATBLOCK_OUTPUT_FOLDER", DEFAULT_OUTPUT_FOLDER)
        self.output_folder = configured.strip().strip("/\\") or DEFAULT_OUTPUT_FOLDER
        self.on_note_saved = on_note_saved
        self._model_lock = threading.Lock()

    def _get_output_dir(self) -> Path:
        output_dir = (self.vault.vault_root / self.output_folder).resolve()
        if not self.vault.is_within_vault(output_dir):
            raise ValueError(f"Configured output folder '{self.output_folder}' escapes the vault root.")
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    @staticmethod
    def _clean_vault_path(raw_path: str) -> str:
        cleaned = raw_path.strip()
        if cleaned.startswith("[[") and cleaned.endswith("]]"):
            cleaned = cleaned[2:-2].split("|", 1)[0].strip()
        return cleaned.lstrip("/\\")

    def _resolve_image_path(self, image_path: str) -> Path:
        cleaned = self._clean_vault_path(image_path)
        if not cleaned:
            raise ValueError("image_path cannot be empty.")

        direct = self.vault.resolve_file(cleaned)
        if direct is not None:
            return direct

        if "/" not in cleaned and "\\" not in cleaned:
            all_images = self.vault.list_images(limit=500)
            exact_name_matches = [p for p in all_images if Path(p).name.lower() == cleaned.lower()]
            if len(exact_name_matches) == 1:
                resolved = self.vault.resolve_file(exact_name_matches[0])
                if resolved is not None:
                    return resolved
            if len(exact_name_matches) > 1:
                raise ValueError(
                    f"Multiple images named '{cleaned}' found in vault: {', '.join(exact_name_matches)}. "
                    "Please specify the full relative path."
                )

        suggestions = self.vault.list_images(query=Path(cleaned).stem, limit=10)
        hint = f" Similar images in vault: {', '.join(suggestions)}" if suggestions else ""
        raise FileNotFoundError(f"Image '{cleaned}' not found in vault.{hint}")

    @staticmethod
    def _sanitize_filename(name: str | None, fallback: str) -> str:
        raw = (name or "").strip()
        cleaned = INVALID_FILENAME_CHARS.sub("", raw)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
        return (cleaned[:80].strip(" .")) or fallback

    @staticmethod
    def _unique_note_path(output_dir: Path, stem: str) -> Path:
        candidate = output_dir / f"{stem}.md"
        if not candidate.exists():
            return candidate
        counter = 2
        while True:
            candidate = output_dir / f"{stem}_{counter}.md"
            if not candidate.exists():
                return candidate
            counter += 1

    def transcribe_image(
        self,
        image_path: str,
        monster_name: str | None = None,
        min_h: int | None = None,
    ) -> str:
        if min_h is not None and min_h < 1:
            raise ValueError("min_h must be a positive integer.")

        resolved_image = self._resolve_image_path(image_path)
        try:
            with Image.open(resolved_image) as img:
                img.load()
                with self._model_lock:
                    result = read_statblock(
                        img,
                        min_h=min_h,
                        image_name=resolved_image.name,
                        name=monster_name,
                    )
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError(f"File '{resolved_image.name}' is not a valid readable image: {exc}") from exc

        output_dir = self._get_output_dir()
        note_stem = self._sanitize_filename(result["data"].get("name"), resolved_image.stem)
        target_note = self._unique_note_path(output_dir, note_stem)
        target_note.write_text(result["statblock"] + "\n", encoding="utf-8")

        if self.on_note_saved is not None:
            self.on_note_saved()

        payload = {
            "saved_note_path": target_note.relative_to(self.vault.vault_root).as_posix(),
            "output_folder": self.output_folder,
            "source_image_path": resolved_image.relative_to(self.vault.vault_root).as_posix(),
            "statblock": result["statblock"],
            "data": result["data"],
            "ocr_lines": result["lines"],
            "missing_abilities": result["missing_abilities"],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)
