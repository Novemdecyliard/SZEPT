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


class PrivateConversationResponse(BaseModel):
    id: int
    user1_id: int
    user2_id: int
    created_at: datetime
