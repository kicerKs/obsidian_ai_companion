from pydantic import BaseModel
from dataclasses import dataclass, field

@dataclass
class ChatRequest(BaseModel):
    session_id: str
    message: str
    users_added_context: str = ""

@dataclass
class ChatResponse(BaseModel):
    session_id: str
    reply: str

@dataclass
class ConversationMessage:
    role: str
    content: str

@dataclass
class ConversationSummary:
    id: str
    preview: str

@dataclass
class ChatConversation:
    id: str
    messages: list[ConversationMessage] = field(default_factory=list)

@dataclass
class DeleteConversationResponse:
    deleted: bool