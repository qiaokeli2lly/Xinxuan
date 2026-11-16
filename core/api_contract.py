"""API 契约模型。只作文档与前端类型参考，不参与运行逻辑。"""
from pydantic import BaseModel


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


class ChatResponse(BaseModel):
    reply: str
    session_id: str


class SummaryItem(BaseModel):
    message_id: str
    session_id: str
    content: str
    create_time: str
    refs: str  # JSON 字符串（列表查询不展开）


class SummaryDetail(BaseModel):
    message_id: str
    session_id: str
    content: str
    create_time: str
    refs: dict
    source_messages: list
    summary_memories: list


class InvalidateResponse(BaseModel):
    invalidated_count: int


class MemoryWriteRequest(BaseModel):
    content: str
    session_id: str | None = None
    source: str = "user_explicit"
    conflict_type: str | None = None
    conflict_reason: str = ""


class MemoryWriteResponse(BaseModel):
    written: bool
    memory_id: str | None = None
    conflicts: list = []
    hint: str | None = None
    resolved: list | None = None
    type: str | None = None


class DeleteRequest(BaseModel):
    confirm: bool = False
    reason: str = ""


class DeleteResponse(BaseModel):
    deleted: bool
    audit_id: str


class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None
    code: str
