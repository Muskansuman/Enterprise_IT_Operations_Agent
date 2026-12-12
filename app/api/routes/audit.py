from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies.auth import current_principal, service
from app.auth.tokens import Principal

router = APIRouter(prefix="/api/v1")


@router.get("/audit")
async def audit_events(request_id: str | None = None, principal: Principal = Depends(current_principal),
                       agent=Depends(service)):
    if not principal.has_scope("audit:read"):
        raise HTTPException(403, detail={"code": "AUTHZ_DENIED", "message": "Auditor role required"})
    return {"events": agent.rt.audit.events(request_id)}
