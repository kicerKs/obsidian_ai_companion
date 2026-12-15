import json
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from controllers.ChatController import create_chat_router
from models.dataclasses.ChatConversation import ChatRequest, ChatResponse
from models.dataclasses.LLLMConfig import LLMConfig
from services.LLMProvider import LLMProvider


def _mock_chat_completion_response(content: str = "Hello!") -> dict:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "gemma4:12b",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": content,
                },
                "finish_reason": "stop",
            }
        ],
    }


class LLMConfigTests(unittest.TestCase):
    def test_from_env_parses_reasoning_effort_and_aliases(self) -> None:
        base_env = {
            "LLM_BASE_URL": "http://localhost:11434/v1",
            "LLM_MODEL": "gemma4:12b",
        }

        with patch.dict(os.environ, base_env, clear=True):
            cfg = LLMConfig.from_env()
            self.assertEqual(cfg.api_key, "ollama")
            self.assertIsNone(cfg.reasoning_effort)

        for raw, expected in [
            ("", None),
            ("   ", None),
            ("none", "none"),
            ("OFF", "none"),
            ("false", "none"),
            ("Disabled", "none"),
            ("Low", "low"),
            ("high", "high"),
        ]:
            with patch.dict(
                os.environ,
                {**base_env, "LLM_API_KEY": "test-key", "LLM_REASONING_EFFORT": raw},
                clear=True,
            ):
                cfg = LLMConfig.from_env()
                self.assertEqual(cfg.api_key, "test-key")
                self.assertEqual(cfg.reasoning_effort, expected)


class LLMProviderTests(unittest.TestCase):
    def test_default_http_client_initialization(self) -> None:
        cfg = LLMConfig(
            base_url="http://localhost:11434/v1",
            api_key="ollama",
            model="gemma4:12b",
        )
        provider = LLMProvider(cfg)
        self.assertEqual(provider.config.model, "gemma4:12b")

    def test_omits_reasoning_effort_and_tools_when_unset(self) -> None:
        captured_bodies: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured_bodies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json=_mock_chat_completion_response())

        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            cfg = LLMConfig(
                base_url="http://localhost:11434/v1",
                api_key="ollama",
                model="gemma4:12b",
                reasoning_effort=None,
            )
            provider = LLMProvider(cfg, http_client=http_client)
            resp = provider.complete([{"role": "user", "content": "Hi"}])

        self.assertEqual(resp.choices[0].message.content, "Hello!")
        self.assertEqual(len(captured_bodies), 1)
        self.assertNotIn("reasoning_effort", captured_bodies[0])
        self.assertNotIn("tools", captured_bodies[0])
        self.assertNotIn("tool_choice", captured_bodies[0])

    def test_sends_reasoning_effort_none_when_configured(self) -> None:
        captured_bodies: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured_bodies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json=_mock_chat_completion_response())

        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            cfg = LLMConfig(
                base_url="http://localhost:11434/v1",
                api_key="ollama",
                model="gemma4:12b",
                reasoning_effort="none",
            )
            provider = LLMProvider(cfg, http_client=http_client)
            provider.complete([{"role": "user", "content": "Hi"}])
            provider.complete([{"role": "user", "content": "Hi"}], reasoning_effort="low")

        self.assertEqual(captured_bodies[0]["reasoning_effort"], "none")
        self.assertEqual(captured_bodies[1]["reasoning_effort"], "low")


class ChatControllerTests(unittest.TestCase):
    def test_post_chat_validates_and_serializes_dataclasses(self) -> None:
        class FakeAgent:
            def run_turn(self, session_id: str, message: str, users_added_context: str = "", images=None) -> str:
                return f"echo:{session_id}:{message}:{users_added_context}"

        app = FastAPI()
        app.include_router(create_chat_router(FakeAgent()))  # type: ignore[arg-type]

        with TestClient(app) as client:
            res = client.post("/chat", json={"session_id": "s1", "message": "hello"})

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"session_id": "s1", "reply": "echo:s1:hello:", "proposals": []})

        req = ChatRequest(session_id="s1", message="hi")
        resp = ChatResponse(session_id=req.session_id, reply="ok")
        self.assertEqual(resp.reply, "ok")


if __name__ == "__main__":
    unittest.main()
