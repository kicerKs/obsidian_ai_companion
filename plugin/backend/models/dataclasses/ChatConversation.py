from dataclasses import dataclass, field


@dataclass
class ChatRequest:
    session_id: str
    message: str
    users_added_context: str = ""


@dataclass
class ChatResponse:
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