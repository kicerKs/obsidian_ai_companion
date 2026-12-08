from dotenv import load_dotenv
from fastapi import FastAPI
from controllers.ChatController import create_chat_router
from models.conversation_storage.ConversationStore import ConversationStore
from models.dataclasses.LLLMConfig import LLMConfig
from services.AgentService import AgentService
from services.Dnd5eApiService import Dnd5eApiService
from services.LLMProvider import LLMProvider
from services.StatblockService import StatblockService
from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService
from services.tools.Dnd5eApiTools import register_dnd5e_api_tools
from services.tools.StatblockTools import register_statblock_tools
from services.tools.VaultTools import register_vault_tools

load_dotenv()

config = LLMConfig.from_env()
provider = LLMProvider(config)
store = ConversationStore()

registry = ToolRegistry()
vault_service = VaultService()
statblock_service = StatblockService(vault_service)
dnd5e_service = Dnd5eApiService()
register_vault_tools(registry, vault_service)
register_statblock_tools(registry, statblock_service)
register_dnd5e_api_tools(registry, dnd5e_service)

agent = AgentService(provider=provider, tools=registry, store=store)

app = FastAPI(title="D&D GM Assistant Backend")
app.include_router(create_chat_router(agent))

@app.get("/health")
def health():
    return {"status": "ok", "model": config.model}