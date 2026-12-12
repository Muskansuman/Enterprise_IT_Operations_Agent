from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies.auth import current_principal, service
from app.api.schemas import AgentRequest, AgentResponse, ApprovalDecision
from app.agents.service import AgentService, ApprovalError
from app.auth.tokens import Principal

router = APIRouter(prefix="/api/v1")

_STATUS = {"NOT_FOUND": 404, "CONFLICT": 409, "FORBIDDEN": 403}


@router.post("/agent/requests", response_model=AgentResponse)
async def submit(body: AgentRequest, principal: Principal = Depends(current_principal),
                 agent: AgentService = Depends(service)):
    return await agent.submit(body.message, principal)


@router.post("/approvals/{approval_id}/decision", response_model=AgentResponse)
async def decide(approval_id: str, body: ApprovalDecision, principal: Principal = Depends(current_principal),
                 agent: AgentService = Depends(service)):
    try:
        return await agent.decide(approval_id, principal, body.decision, body.comment)
    except ApprovalError as exc:
        raise HTTPException(_STATUS.get(exc.code, 400), detail={"code": exc.code, "message": str(exc)}) from None


@router.get("/workflows/{workflow_id}")
async def workflow_status(workflow_id: str, principal: Principal = Depends(current_principal),
                          agent: AgentService = Depends(service)):
    wf = await agent.get_workflow(workflow_id)
    if wf is None:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Unknown workflow"})
    snap = await agent.graph.aget_state({"configurable": {"thread_id": workflow_id}})
    owner = snap.values.get("user_id")
    if principal.subject != owner and not ({"it_support", "it_admin", "auditor"} & set(principal.roles)):
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Unknown workflow"})
    return wf
