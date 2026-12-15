from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI
from controllers.ChatController import create_chat_router
from controllers.HistoryController import create_history_router
from controllers.ProposalController import create_proposal_router
from models.conversation_storage.ConversationStore import ConversationStore
from models.conversation_storage.ProposalStore import ProposalStore
from models.dataclasses.LLLMConfig import LLMConfig
from services.AgentService import AgentService
from services.ImageAttachmentService import ImageAttachmentService
from services.Dnd5eApiService import Dnd5eApiService
from services.LLMProvider import LLMProvider
from services.NoteEditService import NoteEditService
from services.StatblockService import StatblockService
from services.RagService import RagService
from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService
from services.tools.Dnd5eApiTools import register_dnd5e_api_tools
from services.tools.NoteEditTools import register_note_edit_tools
from services.tools.StatblockTools import register_statblock_tools
from services.tools.VaultTools import register_vault_tools

load_dotenv()

config = LLMConfig.from_env()
provider = LLMProvider(config)
store = ConversationStore()
proposal_store = ProposalStore(store.conn)

registry = ToolRegistry()
vault_service = VaultService()
rag_service = RagService(vault_service)
statblock_service = StatblockService(vault_service, on_note_saved=rag_service.sync_vault)
dnd5e_service = Dnd5eApiService()
register_statblock_tools(registry, statblock_service)
register_dnd5e_api_tools(registry, dnd5e_service)
register_vault_tools(registry, vault_service, rag_service)
note_edit_service = NoteEditService(vault_service, proposal_store, on_note_changed=rag_service.sync_vault)
register_note_edit_tools(registry, note_edit_service)

image_service = ImageAttachmentService(vault_service)
agent = AgentService(
    provider=provider,
    tools=registry,
    store=store,
    images=image_service,
    on_turn_rolled_back=proposal_store.delete_for_turn,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    stats = rag_service.sync_vault()
    print(f"RAG sync on startup: {stats}")
    yield


app = FastAPI(title="D&D GM Assistant Backend", lifespan=lifespan)
app.include_router(create_chat_router(agent, proposal_store, image_service))
app.include_router(create_history_router(store, proposal_store))
app.include_router(create_proposal_router(note_edit_service))


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model": config.model,
        "reasoning_effort": config.reasoning_effort,
    }


@app.post("/rag/sync")
def sync_rag():
    return rag_service.sync_vault()