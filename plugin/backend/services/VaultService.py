import os
import re
from pathlib import Path

IGNORED_DIRS = {".obsidian", "z_Assets", "z_Templates"}
IGNORED_SEARCH_TERMS = {"md"}  # a file extension is not a search word (the model likes to search for ".md")
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


class VaultService:
    def __init__(self, vault_path: str | None = None):
        default_vault = Path(__file__).resolve().parents[3] / "vault"
        self.vault_root = Path(vault_path or os.getenv("VAULT_PATH", default_vault)).resolve()

    def is_within_vault(self, path: Path) -> bool:
        resolved = path.resolve()
        return self.vault_root in [resolved, *resolved.parents]

    def resolve_file(self, relative_path: str) -> Path | None:
        cleaned = relative_path.strip().lstrip("/\\")
        if not cleaned:
            return None
        target = (self.vault_root / cleaned).resolve()
        if self.vault_root not in target.parents or not target.is_file():
            return None
        return target

    def list_images(self, query: str | None = None, folder: str | None = None, limit: int = 30) -> list[str]:
        base = (self.vault_root / folder.strip().lstrip("/\\")).resolve() if folder else self.vault_root
        if not base.exists() or not self.is_within_vault(base):
            return []

        terms = [t for t in re.findall(r"\w+", query.lower()) if t] if query else []
        matches: list[str] = []

        for path in base.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            rel_parts = path.relative_to(self.vault_root).parts
            if ".obsidian" in rel_parts:
                continue
            rel_posix = path.relative_to(self.vault_root).as_posix()
            if terms and not all(term in rel_posix.lower() for term in terms):
                continue
            matches.append(rel_posix)

        matches.sort()
        return matches[:limit]

    def format_image_list(self, query: str | None = None, folder: str | None = None, limit: int = 30) -> str:
        images = self.list_images(query=query, folder=folder, limit=limit)
        if not images:
            scope = f" in folder '{folder}'" if folder else ""
            q_info = f" matching '{query}'" if query else ""
            return f"No image files found{q_info}{scope}."
        return "\n".join(images)

    def _iter_markdown_files(self, folder: str | None = None):
        base = (self.vault_root / folder).resolve() if folder else self.vault_root
        if not base.exists() or self.vault_root not in [base, *base.parents]:
            return []

        files = []
        for path in base.rglob("*.md"):
            if any(part in IGNORED_DIRS for part in path.relative_to(self.vault_root).parts):
                continue
            files.append(path)
        return files

    def search(self, query: str, folder: str | None = None, limit: int = 5) -> str:
        terms = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 1 and t not in IGNORED_SEARCH_TERMS]
        if not terms:
            return (
                "Please provide a query with real words (wildcards like '*' or '.md' do not work). "
                "To see which notes exist in a folder, use list_vault_notes."
            )

        scored_chunks: list[tuple[int, str, str]] = []

        for file_path in self._iter_markdown_files(folder):
            rel_path = file_path.relative_to(self.vault_root).as_posix()
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            sections = re.split(r"(?m)(?=^#{1,3}\s)", text)

            for section in sections:
                content = section.strip()
                if not content:
                    continue
                lower_content = content.lower()
                lower_title = rel_path.lower()

                score = sum(lower_content.count(t) for t in terms) + sum(
                    3 for t in terms if t in lower_title
                )
                if score > 0:
                    scored_chunks.append((score, rel_path, content[:700]))

        if not scored_chunks:
            return f"No notes matched '{query}'."

        scored_chunks.sort(key=lambda x: x[0], reverse=True)
        results = [
            f"--- [{path}] (score: {score}) ---\n{snippet}"
            for score, path, snippet in scored_chunks[:limit]
        ]
        return "\n\n".join(results)

    def list_notes(self, folder: str | None = None, limit: int = 200) -> str:
        """Lists note paths (and the sub-folders) under a folder, so the model can browse instead of guessing queries."""
        clean = folder.strip().strip("/\\") if folder else ""
        base = (self.vault_root / clean).resolve() if clean else self.vault_root
        if not base.is_dir() or not self.is_within_vault(base):
            return f"Folder '{folder}' not found in vault. Call list_vault_notes without a folder to see the top level."

        notes = sorted(p.relative_to(self.vault_root).as_posix() for p in self._iter_markdown_files(clean or None))
        subfolders = sorted(
            {
                p.relative_to(self.vault_root).as_posix()
                for p in base.iterdir()
                if p.is_dir() and p.name not in IGNORED_DIRS and not p.name.startswith(".")
            }
        )
        lines = [f"Folder: {clean or '(vault root)'}"]
        if subfolders:
            lines.append("Sub-folders:\n" + "\n".join(f"  {name}/" for name in subfolders))
        if not notes:
            lines.append("No notes found.")
        else:
            shown = notes[:limit]
            lines.append(f"Notes ({len(notes)} total, including sub-folders):\n" + "\n".join(f"  {n}" for n in shown))
            if len(notes) > limit:
                lines.append(f"[... {len(notes) - limit} more; list a sub-folder to narrow down]")
        return "\n".join(lines)

    def read_note(self, relative_path: str, offset: int = 0, max_chars: int = 12000) -> str:
        target = (self.vault_root / relative_path).resolve()
        if self.vault_root not in target.parents or not target.is_file():
            return f"Note '{relative_path}' not found in vault."
        text = target.read_text(encoding="utf-8", errors="ignore")
        start = max(0, int(offset or 0))
        end = start + max_chars
        if end >= len(text):
            return text[start:]
        return (
            f"{text[start:end]}\n\n[... truncated: showing characters {start}-{end} of {len(text)}. "
            f"Call read_vault_note again with offset={end} to continue.]"
        )
