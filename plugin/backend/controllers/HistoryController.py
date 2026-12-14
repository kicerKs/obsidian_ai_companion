from collections import defaultdict

from fastapi import APIRouter, HTTPException

from models.conversation_storage.ConversationStore import ConversationStore
from models.conversation_storage.ProposalStore import ProposalStore
from models.dataclasses.ChatConversation import (
    ChatConversation,
    ConversationSummary,
    DeleteConversationResponse,
)


def create_history_router(store: ConversationStore, proposals: ProposalStore | None = None) -> APIRouter:
    router = APIRouter(prefix="/conversations", tags=["chat history"])

    @router.get("", response_model=list[ConversationSummary])
    def list_conversations() -> list[ConversationSummary]:
        return store.list_conversations()

    @router.get("/{conversation_id}", response_model=ChatConversation)
    def get_conversation(conversation_id: str) -> ChatConversation:
        conversation = store.get_conversation(conversation_id)

        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")

        if proposals is not None:
            by_turn = defaultdict(list)
            for proposal in proposals.list_for_session(conversation_id):
                by_turn[proposal.turn_id].append(proposal)
            for turn_id, items in by_turn.items():
                # shown under the assistant's last message of the turn
                reply = next(
                    (m for m in reversed(conversation.messages) if m.role == "assistant" and m.turn_id == turn_id),
                    None,
                )
                if reply is not None:
                    reply.proposals = items

        return conversation

    @router.delete(
        "/{conversation_id}",
        response_model=DeleteConversationResponse,
    )
    def delete_conversation(
        conversation_id: str,
    ) -> DeleteConversationResponse:
        deleted = store.delete_conversation(conversation_id)
        if proposals is not None:
            proposals.delete_for_session(conversation_id)

        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found")

        return DeleteConversationResponse(deleted=True)

    return router