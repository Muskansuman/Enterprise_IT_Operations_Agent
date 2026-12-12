from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.tokens import AuthenticationError, Principal, TokenValidator
from app.config import settings

_bearer = HTTPBearer(auto_error=False)
_validator = TokenValidator(audience=settings.oidc_audience)


def current_principal(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
    try:
        return _validator.validate(creds.credentials if creds else None)
    except AuthenticationError as exc:
        # Fail closed. The message never echoes the token.
        raise HTTPException(status_code=401, detail={"code": exc.code, "message": str(exc)},
                            headers={"WWW-Authenticate": "Bearer"}) from None


def service(request: Request):
    return request.app.state.agent
