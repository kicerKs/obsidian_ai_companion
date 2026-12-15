"""Benchmark local/remote OpenAI-compatible models across reasoning efforts: none, low, high.

Usage (from plugin/backend):
    uv run python benchmark_model.py qwen3.5:9b
    uv run python benchmark_model.py qwen3.5:9b --efforts none low
"""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from dotenv import load_dotenv

from models.conversation_storage.ConversationStore import ConversationStore
from models.conversation_storage.ProposalStore import ProposalStore
from models.dataclasses.LLLMConfig import LLMConfig, _parse_reasoning_effort
from services.AgentService import AgentService
from services.Dnd5eApiService import Dnd5eApiService
from services.LLMProvider import LLMProvider
from services.NoteEditService import NoteEditService
from services.RagService import RagService
from services.StatblockService import StatblockService
from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService
from services.tools.Dnd5eApiTools import register_dnd5e_api_tools
from services.tools.NoteEditTools import register_note_edit_tools
from services.tools.StatblockTools import register_statblock_tools
from services.tools.VaultTools import register_vault_tools

SCENARIOS = [
    ("1. Warmup", "bench-warmup", "Hello! Reply briefly in one sentence to confirm you are ready."),
    ("2. Vault Lookup", "bench-vault", "Sprawdź w moich notatkach z kampanii, co stało się z zaginionym patrolem."),
    ("3a. API Monster", "bench-api-monster", "Wyszukaj dorosłego czerwonego smoka (Adult Red Dragon) podaj mi jego AC, HP oraz współczynnik wyzwania"),
    ("3b. API Follow-up", "bench-api-monster", "Na podstawie tego samego stworzenia, jakie są jego legendarnie działania i ile może wykonać?"),
    ("4. API Spell", "bench-api-spell", "Korzystając z narzędzi API dla systemu D&D 5e, wyszukaj czar „Kula ognia” (Fireball) i podaj jego info"),
    ("5. API Condition", "bench-api-condition", "Wyszukaj warunek 'Złapany' (Grappled) w zasadach D&D 5e i podsumuj jego skutki."),
    ("6. Create Note", "bench-create-note", "Utwórz krótką notatkę, dotyczącą karczmarza o imieniu Barnaby, zawierającą jego krótki opis oraz sekret."),
]


class RecordingLLMProvider(LLMProvider):
    def __init__(self, config: LLMConfig):
        super().__init__(config=config)
        self.calls: list[dict[str, Any]] = []

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, reasoning_effort: str | None = None):
        t0 = time.perf_counter()
        resp = super().complete(messages, tools=tools, reasoning_effort=reasoning_effort)
        dt = time.perf_counter() - t0
        msg = resp.choices[0].message
        dumped = msg.model_dump(exclude_none=True)
        reasoning = dumped.get("reasoning") or dumped.get("reasoning_content")
        if not reasoning and isinstance(msg.content, str):
            m = re.search(r"<think>(.*?)</think>", msg.content, flags=re.DOTALL)
            reasoning = m.group(1).strip() if m else None
        usage = getattr(resp, "usage", None)
        self.calls.append({
            "duration_s": dt,
            "tool_calls": len(msg.tool_calls or []),
            "reasoning": reasoning,
            "tokens": f"{usage.prompt_tokens}/{usage.completion_tokens}/{usage.total_tokens}" if getattr(usage, "total_tokens", None) is not None else None,
        })
        return resp


def _build_registry(vault_path: str | None, use_rag: bool) -> tuple[ToolRegistry, VaultService, RagService | None, dict[str, Any] | None]:
    vault = VaultService(vault_path=vault_path)
    rag = RagService(vault) if use_rag else None
    rag_stats = rag.sync_vault() if rag else None
    registry = ToolRegistry()
    register_statblock_tools(registry, StatblockService(vault, on_note_saved=rag.sync_vault if rag else None))
    register_dnd5e_api_tools(registry, Dnd5eApiService())
    register_vault_tools(registry, vault, rag)
    return registry, vault, rag, rag_stats


def _render_report(model: str, base_url: str, rag_stats: dict[str, Any] | None, runs: list[dict[str, Any]], total_s: float) -> str:
    efforts = ", ".join(r["effort"] for r in runs)
    out = [
        f"# Model Benchmark Report: `{model}`",
        "",
        f"- **Generated:** {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"- **Model:** `{model}` | **Efforts:** `{efforts}` | **Base URL:** `{base_url}`",
        f"- **Total Time:** {total_s:.2f}s" + (f" | **RAG Sync:** `{json.dumps(rag_stats)}`" if rag_stats else ""),
        "",
        "## Summary",
        "",
        "| Reasoning | Step | Session | Turn Time | LLM Calls | Tool Calls | Status |",
        "| --- | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for r in runs:
        for t in r["turns"]:
            tc = sum(c["tool_calls"] for c in t["calls"])
            out.append(f"| `{r['effort']}` | {t['label']} | `{t['session']}` | {t['duration_s']:.2f}s | {len(t['calls'])} | {tc} | {'ERROR' if t['error'] else 'OK'} |")

    for r in runs:
        out.extend(["", f"## Reasoning Effort: `{r['effort']}` ({r['duration_s']:.2f}s)", ""])
        seen: set[str] = set()
        last_for_session = {t["session"]: i for i, t in enumerate(r["turns"])}
        for i, t in enumerate(r["turns"]):
            out.extend([f"### {t['label']} (`{t['session']}`)", f"- **Turn Duration:** {t['duration_s']:.2f}s"])
            if t["error"]:
                out.append(f"- **Error:** `{t['error']}`")
            for idx, c in enumerate(t["calls"], 1):
                tok = f", tokens={c['tokens']}" if c["tokens"] else ""
                out.append(f"  - Call #{idx}: **{c['duration_s']:.2f}s** (tool_calls={c['tool_calls']}{tok})")
                if c["reasoning"]:
                    out.extend(["", "  <details><summary>Reasoning</summary>", "", "  ```text", *(f"  {ln}" for ln in c["reasoning"].splitlines()), "  ```", "  </details>"])

            if last_for_session[t["session"]] == i and t["session"] not in seen:
                seen.add(t["session"])
                rows = r["store"].conn.execute("SELECT payload FROM messages WHERE session_id = ? ORDER BY id ASC", (t["session"],)).fetchall()
                out.extend(["", f"#### Transcript (`{t['session']}`)", ""])
                for (raw,) in rows:
                    msg = json.loads(raw)
                    role = msg.get("role")
                    if role == "user":
                        out.extend([f"**User:** {msg.get('content', '')}", ""])
                    elif role == "assistant":
                        if msg.get("reasoning") or msg.get("reasoning_content"):
                            out.extend(["**Assistant Reasoning:**", "```text", str(msg.get("reasoning") or msg.get("reasoning_content")), "```"])
                        if msg.get("tool_calls"):
                            out.append("**Assistant Tool Calls:**")
                            out.extend(f"- `{tc['function']['name']}` (`{tc['id']}`): `{tc['function']['arguments']}`" for tc in msg["tool_calls"])
                            out.append("")
                        if msg.get("content"):
                            out.extend([f"**Assistant:** {msg['content']}", ""])
                    elif role == "tool":
                        out.extend([f"**Tool Result (`{msg.get('tool_call_id')}`):**", "```text", str(msg.get("content", "")), "```", ""])
            out.extend(["---", ""])
    return "\n".join(out)


def main() -> None:
    load_dotenv()
    ap = argparse.ArgumentParser(description="Benchmark a model at reasoning efforts: none, low, high.")
    ap.add_argument("model", help="Model name (e.g. qwen3.5:9b)")
    ap.add_argument("--efforts", nargs="+", default=["none", "low", "high"], help="Reasoning efforts (default: none low high)")
    ap.add_argument("--base-url", default=os.getenv("LLM_BASE_URL", "http://localhost:11434/v1"))
    ap.add_argument("--api-key", default=os.getenv("LLM_API_KEY") or "ollama")
    ap.add_argument("--max-history", type=int, default=int(os.getenv("LLM_MAX_HISTORY", "20")))
    ap.add_argument("--vault-path", default=os.getenv("VAULT_PATH"))
    ap.add_argument("--no-rag", action="store_true")
    ap.add_argument("-o", "--output", default=None)
    args = ap.parse_args()

    registry, vault, rag, rag_stats = _build_registry(args.vault_path, not args.no_rag)
    runs: list[dict[str, Any]] = []
    bench_t0 = time.perf_counter()

    for raw_effort in args.efforts:
        effort = _parse_reasoning_effort(raw_effort) or raw_effort
        print(f"\n=== Testing {args.model} | reasoning_effort={effort} ===")
        cfg = LLMConfig(base_url=args.base_url, api_key=args.api_key, model=args.model, max_history_messages=args.max_history, reasoning_effort=effort)
        provider = RecordingLLMProvider(cfg)
        store = ConversationStore(db_path=":memory:")
        # Register note-edit tools per in-memory store so proposed notes stay isolated
        run_registry = ToolRegistry()
        run_registry._schemas = list(registry._schemas)
        run_registry._handlers = dict(registry._handlers)
        register_note_edit_tools(run_registry, NoteEditService(vault, ProposalStore(store.conn), on_note_changed=rag.sync_vault if rag else None))
        agent = AgentService(provider=provider, tools=run_registry, store=store)

        turns, eff_t0 = [], time.perf_counter()
        for label, sid, prompt in SCENARIOS:
            print(f"[{effort}] {label} ({sid})...")
            provider.calls = []
            t0, err = time.perf_counter(), None
            try:
                agent.run_turn(sid, prompt)
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
                print(f"  ERROR: {err}")
            dt = time.perf_counter() - t0
            print(f"  done in {dt:.2f}s (llm_calls={len(provider.calls)})")
            turns.append({"label": label, "session": sid, "duration_s": dt, "calls": list(provider.calls), "error": err})
        runs.append({"effort": effort, "turns": turns, "store": store, "duration_s": time.perf_counter() - eff_t0})

    report = _render_report(args.model, args.base_url, rag_stats, runs, time.perf_counter() - bench_t0)
    safe_model = re.sub(r"[^a-zA-Z0-9._-]+", "_", args.model)
    out_path = Path(args.output) if args.output else Path("reports") / f"report_{safe_model}_{datetime.now():%Y%m%d_%H%M%S}.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(f"\nReport written to: {out_path.resolve()}")


if __name__ == "__main__":
    main()
