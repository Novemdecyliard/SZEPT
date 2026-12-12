from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PrivateMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class PrivateMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: int
    sender_id: int
    sender_name: str
    content: str
    created_at: datetime


class ConversationUser(BaseModel):
    id: int
    nickname: str
    display_name: str
    avatar_path: str | None


class ConversationSummary(BaseModel):
    id: int
    user: ConversationUser
    user_active: bool
    can_send: bool
    created_at: datetime
    last_message: PrivateMessageResponse


class ConversationStatusResponse(BaseModel):
    user: ConversationUser
    conversation_id: int | None
    can_send: bool
