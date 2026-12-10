from pydantic import BaseModel, Field

# Giới hạn kích thước request để tránh payload quá lớn
MAX_MESSAGE_CHARS = 20_000
MAX_MESSAGES = 500


class ChatMessage(BaseModel):
    role: str = Field(max_length=20)
    content: str = Field(max_length=MAX_MESSAGE_CHARS)


class ChatRequest(BaseModel):
    conversation_id: int
    messages: list[ChatMessage] = Field(max_length=MAX_MESSAGES)
