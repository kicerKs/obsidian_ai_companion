from typing import Any, Callable

from models.conversation_storage.ConversationStore import ConversationStore
from services.ImageAttachmentService import ImageAttachmentService
from services.LLMProvider import LLMProvider
from services.ToolRegistry import ToolRegistry
from services.TurnContext import turn_scope
import logging

logger = logging.getLogger("uvicorn.error")
MAX_TOOL_STEPS = 12
MAX_IMAGES_IN_CONTEXT = 4  # the newest images are shown to the model; older ones are only mentioned by path


class EmptyModelResponse(RuntimeError):
    """The model answered with neither text nor tool calls."""


class AgentService:
    def __init__(
        self,
        provider: LLMProvider,
        tools: ToolRegistry,
        store: ConversationStore,
        images: ImageAttachmentService | None = None,
        on_turn_rolled_back: Callable[[str, int], None] | None = None,
    ):
        self.provider = provider
        self.tools = tools
        self.store = store
        self.images = images
        self.on_turn_rolled_back = on_turn_rolled_back

    def run_turn(
        self,
        session_id: str,
        user_message: str,
        user_added_context: str = "",
        images: list[str] | None = None,
    ) -> str:
        """Answers one user message. A turn is all-or-nothing: if the model fails (or returns nothing),
        everything stored for the turn is removed again, so a failed message leaves no trace and the
        same message can simply be sent again."""
        images = images or []
        logger.info(f"[AgentService] New turn | session={session_id} | msg={user_message[:60]!r} | images={len(images)}")
        system_prompt = (
            "You are a D&D Game Master assistant. Use tools to check campaign notes "
            "or D&D rules before inventing established lore, and to locate or transcribe "
            "statblock images from the vault into bestiary entries.\n"
            "The user can attach images to a message: you see them directly, and each one is also saved "
            "in the vault at the path listed at the end of the message. If an attached image is a statblock "
            "and the user wants it in the bestiary, call transcribe_statblock_image with that path.\n"
            "You cannot change the vault directly. To create or edit a note use propose_create_note, "
            "propose_append_to_note or propose_replace_in_note: they only create a proposal that the user "
            "reviews and approves in the chat. When editing, read the note first (use read_vault_note with "
            "`offset` for long notes). After proposing, say that you PROPOSED the change and that it needs "
            "the user's approval; never claim that a note was created or modified.\n"
            f"Additional context provided by the user:\n{user_added_context[:800]}"
        )
        payload: dict[str, Any] = {"role": "user", "content": user_message}
        if images:
            payload["images"] = images
        turn_id = self.store.append(session_id, payload)

        try:
            with turn_scope(session_id, turn_id):
                return self._run_loop(session_id, system_prompt)
        except BaseException:
            self._roll_back(session_id, turn_id)
            raise

    def _roll_back(self, session_id: str, turn_id: int) -> None:
        removed = self.store.delete_from(session_id, turn_id)
        if self.on_turn_rolled_back is not None:
            self.on_turn_rolled_back(session_id, turn_id)
        logger.warning(f"[AgentService] Turn failed, rolled back {removed} stored message(s) | session={session_id}")

    def _run_loop(self, session_id: str, system_prompt: str) -> str:
        image_cache: dict[str, str | None] = {}  # each image is read and shrunk once per turn, not once per step
        seen_calls: set[tuple[str, str]] = set()
        for _ in range(MAX_TOOL_STEPS):
            history = self.store.get_window(session_id, self.provider.config.max_history_messages)
            messages = [{"role": "system", "content": system_prompt}, *self._for_model(history, image_cache)]

            response = self.provider.complete(messages, self.tools.schemas)
            msg = response.choices[0].message
            dumped = msg.model_dump(exclude_none=True)
            if dumped.get("tool_calls") == []:
                dumped.pop("tool_calls")

            if not msg.tool_calls:
                if not (msg.content or "").strip():
                    raise EmptyModelResponse("Model zwrócił pustą odpowiedź.")
                self.store.append(session_id, dumped)
                return msg.content

            self.store.append(session_id, dumped)
            for call in msg.tool_calls:
                logger.info(f"[AgentService] Tool call -> {call.function.name}({call.function.arguments})")
                key = (call.function.name, call.function.arguments)
                if key in seen_calls:
                    output = (
                        "You already made exactly this call in this turn and the result would be the same. "
                        "Use a different query or tool, or answer with what you have."
                    )
                else:
                    seen_calls.add(key)
                    output = self.tools.execute(call.function.name, call.function.arguments)
                self.store.append(
                    session_id,
                    {"role": "tool", "tool_call_id": call.id, "content": output},
                )

        return self._answer_without_tools(session_id, system_prompt, image_cache)

    def _answer_without_tools(self, session_id: str, system_prompt: str, image_cache: dict[str, str | None]) -> str:
        """The tool budget is used up: ask the model for the best answer it can give from what it found so far,
        instead of throwing the work away. The reply is stored like any other."""
        logger.warning(f"[AgentService] Tool step limit reached, asking for a final answer | session={session_id}")
        history = self.store.get_window(session_id, self.provider.config.max_history_messages)
        closing = (
            f"{system_prompt}\n\nYou have used up the tool budget for this message and can no longer call tools. "
            "Answer now using only what you have already found. Say plainly what is complete and what you "
            "could not check or find, and suggest what the user could ask next to fill the gaps."
        )
        messages = [{"role": "system", "content": closing}, *self._for_model(history, image_cache)]
        response = self.provider.complete(messages, None)
        text = (response.choices[0].message.content or "").strip()
        if not text:
            raise EmptyModelResponse("Model zwrócił pustą odpowiedź.")
        self.store.append(session_id, {"role": "assistant", "content": text})
        return text

    def _for_model(self, history: list[dict[str, Any]], cache: dict[str, str | None]) -> list[dict[str, Any]]:
        """Stored messages -> what the API gets. Attached images become vision parts (newest first, up to a
        limit) and every message with attachments lists their vault paths so tools can use them."""
        budget = MAX_IMAGES_IN_CONTEXT
        prepared = list(history)
        for index in range(len(prepared) - 1, -1, -1):
            message = prepared[index]
            paths = message.get("images")
            if message.get("role") != "user" or not paths:
                continue

            parts: list[dict[str, Any]] = []
            for path in paths:
                if budget <= 0 or self.images is None:
                    break
                if path not in cache:
                    cache[path] = self.images.to_data_url(path)
                if cache[path] is not None:
                    parts.append({"type": "image_url", "image_url": {"url": cache[path]}})
                    budget -= 1

            note = f"[Attached images (vault paths): {', '.join(paths)}]"
            if len(parts) < len(paths):
                note += " (some of these images are no longer shown to you)"
            text = f"{message.get('content', '')}\n\n{note}".strip()
            prepared[index] = {
                "role": "user",
                "content": [{"type": "text", "text": text}, *parts] if parts else text,
            }
        return prepared
