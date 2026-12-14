from models.conversation_storage.ConversationStore import ConversationStore
from services.LLMProvider import LLMProvider
from services.ToolRegistry import ToolRegistry
from services.TurnContext import turn_scope
import logging

logger = logging.getLogger("uvicorn.error")
MAX_TOOL_STEPS = 8


class AgentService:
    def __init__(self, provider: LLMProvider, tools: ToolRegistry, store: ConversationStore):
        self.provider = provider
        self.tools = tools
        self.store = store

    def run_turn(self, session_id: str, user_message: str, user_added_context: str = "") -> str:
        logger.info(f"[AgentService] New turn | session={session_id} | msg={user_message[:60]!r}")
        system_prompt = (
            "You are a D&D Game Master assistant. Use tools to check campaign notes "
            "or D&D rules before inventing established lore, and to locate or transcribe "
            "statblock images from the vault into bestiary entries.\n"
            "You cannot change the vault directly. To create or edit a note use propose_create_note, "
            "propose_append_to_note or propose_replace_in_note: they only create a proposal that the user "
            "reviews and approves in the chat. When editing, read the note first (use read_vault_note with "
            "`offset` for long notes). After proposing, say that you PROPOSED the change and that it needs "
            "the user's approval; never claim that a note was created or modified.\n"
            f"Additional context provided by the user:\n{user_added_context[:800]}"
        )
        turn_id = self.store.append(session_id, {"role": "user", "content": user_message})

        with turn_scope(session_id, turn_id):
            return self._run_loop(session_id, system_prompt)

    def _run_loop(self, session_id: str, system_prompt: str) -> str:
        for _ in range(MAX_TOOL_STEPS):
            history = self.store.get_window(session_id, self.provider.config.max_history_messages)
            messages = [{"role": "system", "content": system_prompt}, *history]

            response = self.provider.complete(messages, self.tools.schemas)
            msg = response.choices[0].message
            dumped = msg.model_dump(exclude_none=True)
            if dumped.get("tool_calls") == []:
                dumped.pop("tool_calls")
            self.store.append(session_id, dumped)

            if not msg.tool_calls:
                return msg.content or ""

            for call in msg.tool_calls:
                logger.info(f"[AgentService] Tool call -> {call.function.name}({call.function.arguments})")
                output = self.tools.execute(call.function.name, call.function.arguments)
                self.store.append(
                    session_id,
                    {"role": "tool", "tool_call_id": call.id, "content": output},
                )

        return "Stopped: exceeded maximum tool-calling steps."