"""CLI benchmark script for testing local (Ollama) or remote OpenAI-compatible models
against the D&D GM Assistant backend tools and generating a Markdown report.

Usage (from plugin/backend):
    uv run python benchmark_model.py qwen3.5:9b none
    uv run python benchmark_model.py qwen3.5:9b low
    uv run python benchmark_model.py llama3.1:8b
"""

import argparse
from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from dotenv import load_dotenv

from models.conversation_storage.ConversationStore import ConversationStore
from models.dataclasses.LLLMConfig import LLMConfig, _parse_reasoning_effort
from services.AgentService import AgentService
from services.Dnd5eApiService import Dnd5eApiService
from services.LLMProvider import LLMProvider
from services.RagService import RagService
from services.StatblockService import StatblockService
from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService
from services.tools.Dnd5eApiTools import register_dnd5e_api_tools
from services.tools.StatblockTools import register_statblock_tools
from services.tools.VaultTools import register_vault_tools


@dataclass
class LLMCallMetric:
    call_index: int
    duration_s: float
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    reasoning: str | None = None
    tool_calls_count: int = 0


@dataclass
class TurnRecord:
    label: str
    session_id: str
    prompt: str
    reply: str
    duration_s: float
    llm_calls: list[LLMCallMetric] = field(default_factory=list)
    error: str | None = None


class RecordingLLMProvider(LLMProvider):
    """LLMProvider wrapper that records per-request latency, usage, and reasoning."""

    def __init__(self, config: LLMConfig, max_retries: int = 3, timeout: float = 600):
        super().__init__(config=config, max_retries=max_retries, timeout=timeout)
        self.current_turn_calls: list[LLMCallMetric] = []

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        reasoning_effort: str | None = None,
    ):
        start = time.perf_counter()
        response = super().complete(messages, tools=tools, reasoning_effort=reasoning_effort)
        elapsed = time.perf_counter() - start

        msg = response.choices[0].message
        dumped = msg.model_dump(exclude_none=True)
        reasoning = dumped.get("reasoning") or dumped.get("reasoning_content")
        if not reasoning and isinstance(msg.content, str):
            think_match = re.search(r"<think>(.*?)</think>", msg.content, flags=re.DOTALL)
            if think_match:
                reasoning = think_match.group(1).strip()

        usage = getattr(response, "usage", None)
        self.current_turn_calls.append(
            LLMCallMetric(
                call_index=len(self.current_turn_calls) + 1,
                duration_s=elapsed,
                prompt_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
                completion_tokens=getattr(usage, "completion_tokens", None) if usage else None,
                total_tokens=getattr(usage, "total_tokens", None) if usage else None,
                reasoning=reasoning,
                tool_calls_count=len(msg.tool_calls or []),
            )
        )
        return response


def _load_session_messages(store: ConversationStore, session_id: str) -> list[dict[str, Any]]:
    rows = store.conn.execute(
        "SELECT payload FROM messages WHERE session_id = ? ORDER BY id ASC",
        (session_id,),
    ).fetchall()
    return [json.loads(r[0]) for r in rows]


def _format_report(
    *,
    model: str,
    reasoning_effort: str | None,
    base_url: str,
    rag_sync_stats: dict[str, Any] | None,
    turns: list[TurnRecord],
    store: ConversationStore,
    total_elapsed_s: float,
) -> str:
    lines: list[str] = [
        f"# Model Benchmark Report: `{model}`",
        "",
        f"- **Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Model:** `{model}`",
        f"- **Reasoning Effort:** `{reasoning_effort or 'default (omitted)'}`",
        f"- **Base URL:** `{base_url}`",
        f"- **Total Benchmark Time:** {total_elapsed_s:.2f}s",
    ]
    if rag_sync_stats is not None:
        lines.append(f"- **RAG Sync Stats:** `{json.dumps(rag_sync_stats)}`")

    lines.extend(
        [
            "",
            "## Summary",
            "",
            "| Step | Session | Turn Time | LLM Calls | Tool Calls | Status |",
            "| --- | --- | ---: | ---: | ---: | --- |",
        ]
    )

    for turn in turns:
        total_tool_calls = sum(c.tool_calls_count for c in turn.llm_calls)
        status = "ERROR" if turn.error else "OK"
        lines.append(
            f"| {turn.label} | `{turn.session_id}` | {turn.duration_s:.2f}s | "
            f"{len(turn.llm_calls)} | {total_tool_calls} | {status} |"
        )

    lines.extend(["", "## Conversations & Details", ""])

    seen_sessions: set[str] = set()
    for turn in turns:
        lines.append(f"### {turn.label} (`{turn.session_id}`)")
        lines.append("")
        lines.append(f"- **Turn Duration:** {turn.duration_s:.2f}s")
        if turn.error:
            lines.append(f"- **Error:** `{turn.error}`")

        if turn.llm_calls:
            lines.append("- **LLM Request Timings:**")
            for call in turn.llm_calls:
                tokens_info = (
                    f", tokens={call.prompt_tokens}/{call.completion_tokens}/{call.total_tokens}"
                    if call.total_tokens is not None
                    else ""
                )
                lines.append(
                    f"  - Call #{call.call_index}: **{call.duration_s:.2f}s** "
                    f"(tool_calls={call.tool_calls_count}{tokens_info})"
                )
                if call.reasoning:
                    lines.append("")
                    lines.append("  <details>")
                    lines.append(f"  <summary>Reasoning (Call #{call.call_index})</summary>")
                    lines.append("")
                    lines.append("  ```text")
                    lines.extend(f"  {rline}" for rline in call.reasoning.splitlines())
                    lines.append("  ```")
                    lines.append("  </details>")

        # Print the full session conversation once per session (after its last turn, or inline)
        is_last_turn_for_session = turn is [t for t in turns if t.session_id == turn.session_id][-1]
        if is_last_turn_for_session and turn.session_id not in seen_sessions:
            seen_sessions.add(turn.session_id)
            messages = _load_session_messages(store, turn.session_id)
            lines.extend(["", f"#### Full Session Transcript (`{turn.session_id}`)", ""])
            for msg in messages:
                role = msg.get("role", "unknown")
                if role == "user":
                    lines.append(f"**User:** {msg.get('content', '')}")
                    lines.append("")
                elif role == "assistant":
                    reasoning = msg.get("reasoning") or msg.get("reasoning_content")
                    if reasoning:
                        lines.append("**Assistant Reasoning:**")
                        lines.append("```text")
                        lines.append(str(reasoning))
                        lines.append("```")
                    if msg.get("tool_calls"):
                        lines.append("**Assistant Tool Calls:**")
                        for tc in msg["tool_calls"]:
                            fn = tc.get("function", {})
                            lines.append(
                                f"- `{fn.get('name')}` (`{tc.get('id')}`): "
                                f"`{fn.get('arguments')}`"
                            )
                        lines.append("")
                    if msg.get("content"):
                        lines.append(f"**Assistant:** {msg['content']}")
                        lines.append("")
                elif role == "tool":
                    lines.append(f"**Tool Result (`{msg.get('tool_call_id')}`):**")
                    lines.append("```text")
                    lines.append(str(msg.get("content", "")))
                    lines.append("```")
                    lines.append("")

        lines.append("---")
        lines.append("")

    return "\n".join(lines)


def build_test_scenarios() -> list[tuple[str, str, str]]:
    """Returns (label, session_id, prompt) scenarios."""
    return [
        (
            "1. Warmup",
            "bench-warmup",
            "Hello! Reply briefly in one sentence to confirm you are ready.",
        ),
        (
            "2. Vault Lookup (Lost Patrol)",
            "bench-vault",
            "Sprawdź w moich notatkach z kampanii, co stało się z zaginionym patrolem "
            "(kto brał udział i jakie było zagrożenie).",
        ),
        (
            "3. API Lookup (Spell)",
            "bench-api-spell",
            "Using your D&D 5e API tools, look up the Fireball spell and list its level, "
            "casting time, range, and damage.",
        ),
        (
            "4a. API Lookup (Monster)",
            "bench-api-monster",
            "Look up an Adult Red Dragon using your D&D 5e monster tool and give me its "
            "AC, HP, and Challenge Rating.",
        ),
        (
            "4b. API Follow-up (Same Creature)",
            "bench-api-monster",
            "Based on that same creature, what are its legendary actions and how many can it take?",
        ),
        (
            "5. API Lookup (Condition/Rule)",
            "bench-api-condition",
            "Look up the 'Grappled' condition in the D&D 5e rules and summarize its effects.",
        ),
    ]


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(
        description="Run a standardized D&D backend benchmark against a local or remote LLM."
    )
    parser.add_argument("model", help="Model name (e.g. qwen3.5:9b)")
    parser.add_argument(
        "reasoning_effort",
        nargs="?",
        default=None,
        help="Optional reasoning effort (e.g. none, off, low, medium, high, default)",
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("LLM_BASE_URL", "http://localhost:11434/v1"),
        help="OpenAI-compatible base URL (defaults to LLM_BASE_URL or http://localhost:11434/v1)",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("LLM_API_KEY") or "ollama",
        help="API key (defaults to LLM_API_KEY or 'ollama')",
    )
    parser.add_argument(
        "--max-history",
        type=int,
        default=int(os.getenv("LLM_MAX_HISTORY", "20")),
        help="Max history messages per session window",
    )
    parser.add_argument(
        "--vault-path",
        default=os.getenv("VAULT_PATH"),
        help="Path to Obsidian vault (defaults to VAULT_PATH or repo vault/)",
    )
    parser.add_argument(
        "--no-rag",
        action="store_true",
        help="Skip semantic RAG indexing and use keyword vault search only",
    )
    parser.add_argument(
        "--output",
        "-o",
        default=None,
        help="Output Markdown report path (defaults to reports/report_<model>_<effort>_<timestamp>.md)",
    )
    args = parser.parse_args()

    effort = (
        None
        if args.reasoning_effort and args.reasoning_effort.strip().lower() == "default"
        else _parse_reasoning_effort(args.reasoning_effort)
    )

    config = LLMConfig(
        base_url=args.base_url,
        api_key=args.api_key,
        model=args.model,
        max_history_messages=args.max_history,
        reasoning_effort=effort,
    )

    provider = RecordingLLMProvider(config)
    store = ConversationStore(db_path=":memory:")
    registry = ToolRegistry()

    vault_service = VaultService(vault_path=args.vault_path)
    rag_service: RagService | None = None
    rag_stats: dict[str, Any] | None = None
    if not args.no_rag:
        print("Syncing RAG index...")
        rag_service = RagService(vault_service)
        rag_stats = rag_service.sync_vault()
        print(f"RAG sync complete: {rag_stats}")

    statblock_service = StatblockService(
        vault_service,
        on_note_saved=rag_service.sync_vault if rag_service else None,
    )
    dnd5e_service = Dnd5eApiService()
    register_statblock_tools(registry, statblock_service)
    register_dnd5e_api_tools(registry, dnd5e_service)
    register_vault_tools(registry, vault_service, rag_service)

    agent = AgentService(provider=provider, tools=registry, store=store)

    turns: list[TurnRecord] = []
    bench_start = time.perf_counter()

    for label, session_id, prompt in build_test_scenarios():
        print(f"\n=== {label} (session={session_id}) ===")
        provider.current_turn_calls = []
        turn_start = time.perf_counter()
        reply = ""
        error: str | None = None
        try:
            reply = agent.run_turn(session_id, prompt)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            print(f"[ERROR] {error}")
        turn_elapsed = time.perf_counter() - turn_start

        print(f"Done in {turn_elapsed:.2f}s | LLM calls={len(provider.current_turn_calls)}")
        if reply:
            preview = reply.replace("\n", " ")[:140]
            print(f"Reply: {preview}{'...' if len(reply) > 140 else ''}")

        turns.append(
            TurnRecord(
                label=label,
                session_id=session_id,
                prompt=prompt,
                reply=reply,
                duration_s=turn_elapsed,
                llm_calls=list(provider.current_turn_calls),
                error=error,
            )
        )

    total_elapsed = time.perf_counter() - bench_start
    report_md = _format_report(
        model=config.model,
        reasoning_effort=config.reasoning_effort,
        base_url=config.base_url,
        rag_sync_stats=rag_stats,
        turns=turns,
        store=store,
        total_elapsed_s=total_elapsed,
    )

    if args.output:
        output_path = Path(args.output)
    else:
        safe_model = re.sub(r"[^a-zA-Z0-9._-]+", "_", config.model)
        safe_effort = config.reasoning_effort or "default"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = Path("reports") / f"report_{safe_model}_{safe_effort}_{stamp}.md"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report_md, encoding="utf-8")
    print(f"\nReport written to: {output_path.resolve()}")


if __name__ == "__main__":
    main()
