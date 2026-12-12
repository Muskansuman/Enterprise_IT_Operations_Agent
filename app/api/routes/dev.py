"""Development-only token endpoint standing in for a Keycloak login. Mounted only when AUTH_MODE=dev."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.api.schemas import DevTokenRequest
from app.auth.rbac import scopes_for_roles
from app.auth.tokens import dev_idp
from app.store.repository import repo

router = APIRouter(prefix="/dev")


@router.post("/token")
async def token(body: DevTokenRequest):
    emp = repo.employee(body.employee_id)
    if emp is None or emp["status"] != "active":
        raise HTTPException(403, detail={"code": "AUTH_DENIED", "message": "Unknown or inactive user"})
    roles = emp["roles"]
    return {"access_token": dev_idp.issue(emp["employee_id"], roles, scopes_for_roles(roles)),
            "token_type": "Bearer", "expires_in": 300, "roles": roles}
