from dataclasses import dataclass, field

from models.dataclasses.EditProposal import EditProposal


@dataclass
class ChatRequest:
    session_id: str
    message: str
    users_added_context: str = ""
    images: list[str] = field(default_factory=list)  # vault-relative paths of attached images


@dataclass
class ChatResponse:
    session_id: str
    reply: str
    proposals: list[EditProposal] = field(default_factory=list)

@dataclass
class ConversationMessage:
    role: str
    content: str
    turn_id: int | None = None
    proposals: list[EditProposal] = field(default_factory=list)
    images: list[str] = field(default_factory=list)

@dataclass
class ConversationSummary:
    id: str
    preview: str
    title: str | None = None  # a name the user gave; when empty the plugin shows the preview

@dataclass
class ChatConversation:
    id: str
    messages: list[ConversationMessage] = field(default_factory=list)

@dataclass
class DeleteConversationResponse:
    deleted: bool


@dataclass
class RenameConversationRequest:
    title: str
