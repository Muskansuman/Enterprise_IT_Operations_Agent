from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=3, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=64)


class AgentResponse(BaseModel):
    request_id: str
    workflow_id: str
    status: str
    intent: str | None
    answer: str
    evidence: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    requires_approval: bool
    approval_id: str | None = None
    errors: list[dict[str, str]] = []


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approved", "rejected"]
    comment: str | None = Field(default=None, max_length=500)


class DevTokenRequest(BaseModel):
    employee_id: str = Field(pattern=r"^E\d{4}$")
