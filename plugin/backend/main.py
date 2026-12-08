from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI
from controllers.ChatController import create_chat_router
from models.conversation_storage.ConversationStore import ConversationStore
from models.dataclasses.LLLMConfig import LLMConfig
from services.AgentService import AgentService
from services.LLMProvider import LLMProvider
from services.RagService import RagService
from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService
from services.tools.VaultTools import register_vault_tools

load_dotenv()

config = LLMConfig.from_env()
provider = LLMProvider(config)
store = ConversationStore()

registry = ToolRegistry()
vault_service = VaultService()
rag_service = RagService(vault_service)
register_vault_tools(registry, vault_service, rag_service)

agent = AgentService(provider=provider, tools=registry, store=store)


@asynccontextmanager
async def lifespan(app: FastAPI):
    stats = rag_service.sync_vault()
    print(f"RAG sync on startup: {stats}")
    yield


app = FastAPI(title="D&D GM Assistant Backend", lifespan=lifespan)
app.include_router(create_chat_router(agent))


@app.get("/health")
def health():
    return {"status": "ok", "model": config.model}


@app.post("/rag/sync")
def sync_rag():
    return rag_service.sync_vault()