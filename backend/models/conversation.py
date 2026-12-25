from pydantic import BaseModel, Field


class ConversationResponse(BaseModel):
    """Response shape consumed by the React API service."""

    session_id: str
    round_id: str
    topic: str
    context: str
    prompt: str
    # Populated only by an explicitly enabled local-development inspector.
    development_transcript: str | None = None
    development_debug: dict | None = None
    public_test_debug: dict | None = None


class SkipQuestionRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=100)
    round_id: str = Field(min_length=1, max_length=100)
    request_id: str | None = Field(default=None, max_length=150)


class EndSessionRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=100)
    request_id: str | None = Field(default=None, max_length=150)
