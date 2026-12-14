import logging

from fastapi import APIRouter, HTTPException
from models.conversation_storage.ProposalStore import ProposalStore
from models.dataclasses.ChatConversation import ChatRequest, ChatResponse
from services.AgentService import AgentService
from services.ImageAttachmentService import ImageAttachmentError, ImageAttachmentService

logger = logging.getLogger("uvicorn.error")


def create_chat_router(
    agent: AgentService,
    proposals: ProposalStore | None = None,
    attachments: ImageAttachmentService | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/chat", tags=["chat"])

    @router.post("", response_model=ChatResponse)
    def post_message(req: ChatRequest) -> ChatResponse:
        images: list[str] = []
        if req.images:
            if attachments is None:
                raise HTTPException(status_code=400, detail="Załączanie obrazów nie jest włączone w backendzie.")
            try:
                images = attachments.validate(req.images)
            except ImageAttachmentError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        if not req.message.strip() and not images:
            raise HTTPException(status_code=400, detail="Wiadomość jest pusta.")

        try:
            reply = agent.run_turn(req.session_id, req.message, req.users_added_context, images)
        except Exception as exc:
            # the agent has already removed everything stored for this turn
            logger.warning(f"[ChatController] Turn failed: {type(exc).__name__}: {exc}")
            reason = str(exc).strip().replace("\n", " ")[:300] or type(exc).__name__
            raise HTTPException(status_code=502, detail=f"Nie udało się uzyskać odpowiedzi od modelu. {reason}")

        created = proposals.list_for_latest_turn(req.session_id) if proposals else []
        return ChatResponse(session_id=req.session_id, reply=reply, proposals=created)

    return router
