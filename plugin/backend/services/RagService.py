import hashlib
import json
import re
from pathlib import Path
import chromadb
from sentence_transformers import SentenceTransformer

from services.VaultService import VaultService


class RagService:
    def __init__(
        self,
        vault: VaultService,
        persist_dir: str | Path | None = None,
        model_name: str = "intfloat/multilingual-e5-small",
    ):
        self.vault = vault
        self.index_dir = Path(persist_dir or (vault.vault_root.parent / ".rag_index")).resolve()
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.index_dir / "manifest.json"

        self.embedder = SentenceTransformer(model_name)
        self.client = chromadb.PersistentClient(path=str(self.index_dir / "chroma"))
        self.collection = self.client.get_or_create_collection(
            name="vault_notes",
            metadata={"hnsw:space": "cosine"},
        )

    def _load_manifest(self) -> dict[str, str]:
        if self.manifest_path.exists():
            return json.loads(self.manifest_path.read_text(encoding="utf-8"))
        return {}

    def _save_manifest(self, manifest: dict[str, str]) -> None:
        self.manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    @staticmethod
    def _file_hash(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def _chunk_markdown(rel_path: str, text: str, max_chars: int = 1200) -> list[dict]:
        sections = re.split(r"(?m)(?=^#{1,3}\s)", text)
        chunks = []
        for idx, section in enumerate(sections):
            content = section.strip()
            if not content:
                continue
            # Prosty podział długich sekcji z zachowaniem kontekstu pliku
            for sub_idx in range(0, len(content), max_chars):
                part = content[sub_idx : sub_idx + max_chars]
                chunks.append({
                    "id": f"{rel_path}::s{idx}_p{sub_idx}",
                    "text": f"[{rel_path}]\n{part}",
                    "metadata": {"path": rel_path},
                })
        return chunks

    def index_file(self, file_path: Path) -> int:
        rel_path = file_path.relative_to(self.vault.vault_root).as_posix()
        self.collection.delete(where={"path": rel_path})

        text = file_path.read_text(encoding="utf-8", errors="ignore")
        chunks = self._chunk_markdown(rel_path, text)
        if not chunks:
            return 0

        # Prefiks "passage: " jest zalecany dla modeli z rodziny E5
        texts = [f"passage: {c['text']}" for c in chunks]
        embeddings = self.embedder.encode(texts, normalize_embeddings=True).tolist()

        self.collection.add(
            ids=[c["id"] for c in chunks],
            embeddings=embeddings,
            documents=[c["text"] for c in chunks],
            metadatas=[c["metadata"] for c in chunks],
        )
        return len(chunks)

    def sync_vault(self) -> dict[str, int]:
        manifest = self._load_manifest()
        current_files = {
            p.relative_to(self.vault.vault_root).as_posix(): p
            for p in self.vault._iter_markdown_files()
        }

        removed = set(manifest.keys()) - set(current_files.keys())
        for rel_path in removed:
            self.collection.delete(where={"path": rel_path})
            manifest.pop(rel_path, None)

        updated_files = 0
        indexed_chunks = 0
        for rel_path, path in current_files.items():
            h = self._file_hash(path)
            if manifest.get(rel_path) != h:
                indexed_chunks += self.index_file(path)
                manifest[rel_path] = h
                updated_files += 1

        self._save_manifest(manifest)
        return {"updated_files": updated_files, "removed_files": len(removed), "chunks": indexed_chunks}

    def semantic_search(self, query: str, folder: str | None = None, limit: int = 5) -> list[tuple[str, str]]:
        count = self.collection.count()
        if count == 0:
            return []

        # Prefiks "query: " dla modeli E5
        q_emb = self.embedder.encode([f"query: {query}"], normalize_embeddings=True).tolist()
        clean_folder = folder.strip("/") if folder else None
        # the folder filter is applied below, so with a filter we must look at many more candidates,
        # otherwise the best hits of the whole vault are all outside the folder and nothing is returned
        wanted = max(limit * 2, 100) if clean_folder else limit * 2
        results = self.collection.query(query_embeddings=q_emb, n_results=min(wanted, count))

        hits: list[tuple[str, str]] = []
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]

        for doc, meta in zip(docs, metas):
            path = meta["path"]
            if clean_folder and not (path == clean_folder or path.startswith(f"{clean_folder}/")):
                continue
            hits.append((path, doc))
            if len(hits) >= limit:
                break
        return hits