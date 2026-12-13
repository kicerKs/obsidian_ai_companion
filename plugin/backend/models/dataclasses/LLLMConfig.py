from dataclasses import dataclass
import os


_REASONING_EFFORT_ALIASES = {
    "off": "none",
    "false": "none",
    "disabled": "none",
}


def _parse_reasoning_effort(raw: str | None) -> str | None:
    if raw is None:
        return None
    normalized = raw.strip().lower()
    if not normalized:
        return None
    return _REASONING_EFFORT_ALIASES.get(normalized, normalized)


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    max_history_messages: int = 14
    reasoning_effort: str | None = None

    @classmethod
    def from_env(cls) -> "LLMConfig":
        return cls(
            base_url=os.environ["LLM_BASE_URL"],
            api_key=os.getenv("LLM_API_KEY") or "ollama",
            model=os.environ["LLM_MODEL"],
            max_history_messages=int(os.getenv("LLM_MAX_HISTORY", "14")),
            reasoning_effort=_parse_reasoning_effort(os.getenv("LLM_REASONING_EFFORT")),
        )