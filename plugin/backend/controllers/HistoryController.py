from fastapi import APIRouter, HTTPException

from models.conversation_storage.ConversationStore import ConversationStore
from models.dataclasses.ChatConversation import (
    ChatConversation,
    ConversationSummary,
    DeleteConversationResponse,
)


def create_history_router(store: ConversationStore) -> APIRouter:
    router = APIRouter(prefix="/conversations", tags=["chat history"])

    @router.get("", response_model=list[ConversationSummary])
    def list_conversations() -> list[ConversationSummary]:
        return store.list_conversations()

    @router.get("/{conversation_id}", response_model=ChatConversation)
    def get_conversation(conversation_id: str) -> ChatConversation:
        conversation = store.get_conversation(conversation_id)

        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")

        return conversation

    @router.delete(
        "/{conversation_id}",
        response_model=DeleteConversationResponse,
    )
    def delete_conversation(
        conversation_id: str,
    ) -> DeleteConversationResponse:
        deleted = store.delete_conversation(conversation_id)

        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found")

        return DeleteConversationResponse(deleted=True)

    return router