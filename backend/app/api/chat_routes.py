"""POST /chat/query — the single conversational entry point."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.auth.dependencies import OptionalUser
from app.auth.rate_limit import rate_limit
from app.chat.orchestrator import ChatResponse, handle_query

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    session_id: str | None = None


class Citation(BaseModel):
    document_id: int
    title: str
    document_type: str
    issue_date: str
    page_number: int | None = None
    page_end: int | None = None
    paragraph_number: int | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    excerpt: str | None = None


class ChatResponseModel(BaseModel):
    route_type: str
    answer: str
    citations: list[Citation]
    refused: bool
    status: str = "answered"


@router.post("/query", response_model=ChatResponseModel, dependencies=[Depends(rate_limit("chat"))])
def chat_query(payload: ChatRequest, user: OptionalUser) -> ChatResponse:
    """Answer a question. Auth optional for public questions; required for
    private/hybrid. Refusals are deterministic and audited."""
    return handle_query(payload.query, user, session_id=payload.session_id or "default")
