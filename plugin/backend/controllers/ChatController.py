from fastapi import APIRouter
from models.conversation_storage.ProposalStore import ProposalStore
from models.dataclasses.ChatConversation import ChatRequest, ChatResponse
from services.AgentService import AgentService

def create_chat_router(agent: AgentService, proposals: ProposalStore | None = None) -> APIRouter:
    router = APIRouter(prefix="/chat", tags=["chat"])

    @router.post("", response_model=ChatResponse)
    def post_message(req: ChatRequest) -> ChatResponse:
        reply = agent.run_turn(req.session_id, req.message, req.users_added_context)
        created = proposals.list_for_latest_turn(req.session_id) if proposals else []
        return ChatResponse(session_id=req.session_id, reply=reply, proposals=created)

    return router
