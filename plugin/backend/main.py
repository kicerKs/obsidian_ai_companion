from dotenv import load_dotenv
from fastapi import FastAPI
from controllers.ChatController import create_chat_router
from models.conversation_storage.ConversationStore import ConversationStore
from models.dataclasses.LLLMConfig import LLMConfig
from services.AgentService import AgentService
from services.LLMProvider import LLMProvider
from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService
from services.tools.VaultTools import register_vault_tools

load_dotenv()

config = LLMConfig.from_env()
provider = LLMProvider(config)
store = ConversationStore()

registry = ToolRegistry()
vault_service = VaultService()
register_vault_tools(registry, vault_service)

agent = AgentService(provider=provider, tools=registry, store=store)

app = FastAPI(title="D&D GM Assistant Backend")
app.include_router(create_chat_router(agent))

@app.get("/health")
def health():
    return {"status": "ok", "model": config.model}