import logging
import time
from typing import Any
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    OpenAI,
    RateLimitError,
    omit,
)
from models.dataclasses.LLLMConfig import LLMConfig

logger = logging.getLogger("uvicorn.error")


class LLMProvider:
    def __init__(self, config: LLMConfig, max_retries: int = 3, timeout: float = 600, http_client=None):
        self.config = config
        self.max_retries = max_retries
        self.client = OpenAI(
            base_url=config.base_url,
            api_key=config.api_key,
            timeout=timeout,
            max_retries=0,  # Handle retries explicitly so we can log each attempt
            http_client=http_client,
        )

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        reasoning_effort: str | None = None,
    ):
        last_error: Exception | None = None
        effort = reasoning_effort if reasoning_effort is not None else self.config.reasoning_effort

        for attempt in range(1, self.max_retries + 1):
            try:
                logger.info(
                    f"[LLMProvider] Sending request -> model={self.config.model} "
                    f"(messages={len(messages)}, reasoning_effort={effort or 'default'}, "
                    f"attempt={attempt}/{self.max_retries})"
                )
                start = time.perf_counter()
                response = self.client.chat.completions.create(
                    model=self.config.model,
                    messages=messages,
                    tools=tools if tools else omit,
                    tool_choice="auto" if tools else omit,
                    reasoning_effort=effort if effort is not None else omit,
                )
                elapsed = time.perf_counter() - start
                logger.info(f"[LLMProvider] Response received in {elapsed:.2f}s")
                return response

            except (APITimeoutError, APIConnectionError, RateLimitError) as e:
                last_error = e
                logger.warning(f"[LLMProvider] Transient error on attempt {attempt}: {e}")
            except APIStatusError as e:
                # Only retry server-side 5xx errors; fail fast on 400/401/404
                if e.status_code < 500:
                    logger.error(f"[LLMProvider] Non-retryable API error ({e.status_code}): {e.message} | body={getattr(e, 'body', None)}")
                    raise
                last_error = e
                logger.warning(f"[LLMProvider] Server error {e.status_code} on attempt {attempt}")

            if attempt < self.max_retries:
                backoff = 2 ** (attempt - 1)  # 1s, 2s...
                logger.info(f"[LLMProvider] Retrying in {backoff}s...")
                time.sleep(backoff)

        raise RuntimeError(f"LLM request failed after {self.max_retries} attempts: {last_error}")