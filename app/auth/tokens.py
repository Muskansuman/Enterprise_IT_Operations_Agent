"""Token issuing (dev only) and validation (all modes).

Validation checks signature, issuer, audience and expiry. In dev mode a local
RSA key pair plays the role of Keycloak so the full flow runs without Docker;
in oidc mode the public key comes from the issuer's JWKS endpoint.
"""
from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.config import settings


class AuthenticationError(Exception):
    """Raised when a token is missing, malformed, expired or not trusted."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Principal:
    subject: str            # employee_id
    roles: tuple[str, ...]
    scopes: tuple[str, ...]
    token_id: str

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes

    def has_role(self, role: str) -> bool:
        return role in self.roles


@lru_cache(maxsize=1)
def _dev_keypair() -> tuple[bytes, bytes]:
    """Dev-only RSA key, persisted so separate processes (API, stdio MCP servers) share it."""
    path = Path(settings.dev_key_path)
    if path.exists():
        private_pem = path.read_bytes()
        key = serialization.load_pem_private_key(private_pem, password=None)
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(private_pem)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return private_pem, public_pem


class DevIdentityProvider:
    """Issues RS256 tokens shaped like Keycloak access tokens. Development and tests only."""

    def __init__(self, issuer: str | None = None):
        self.issuer = issuer or settings.oidc_issuer

    def issue(
        self,
        subject: str,
        roles: list[str],
        scopes: list[str],
        audience: str | None = None,
        ttl_s: int = 300,
        private_key: bytes | None = None,
        issuer: str | None = None,
    ) -> str:
        now = int(time.time())
        claims = {
            "iss": issuer or self.issuer,
            "sub": subject,
            "aud": audience or settings.oidc_audience,
            "iat": now,
            "exp": now + ttl_s,
            "jti": str(uuid.uuid4()),
            "realm_access": {"roles": roles},
            "scope": " ".join(scopes),
        }
        return jwt.encode(claims, private_key or _dev_keypair()[0], algorithm="RS256", headers={"kid": "dev-key"})


class TokenValidator:
    def __init__(self, audience: str):
        self.audience = audience
        self._jwks_client = None
        if settings.auth_mode == "oidc":
            self._jwks_client = jwt.PyJWKClient(settings.oidc_jwks_url)

    def _key_for(self, token: str):
        if self._jwks_client is not None:
            return self._jwks_client.get_signing_key_from_jwt(token).key
        return _dev_keypair()[1]

    def validate(self, token: str | None) -> Principal:
        if not token:
            raise AuthenticationError("AUTH_MISSING", "No bearer token supplied")
        if token.lower().startswith("bearer "):
            token = token[7:]
        try:
            claims = jwt.decode(
                token,
                self._key_for(token),
                algorithms=["RS256"],
                audience=self.audience,
                issuer=settings.oidc_issuer,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthenticationError("AUTH_EXPIRED", "Token has expired") from exc
        except jwt.InvalidAudienceError as exc:
            raise AuthenticationError("AUTH_BAD_AUDIENCE", "Token audience is not accepted") from exc
        except jwt.InvalidIssuerError as exc:
            raise AuthenticationError("AUTH_BAD_ISSUER", "Token issuer is not trusted") from exc
        except jwt.InvalidSignatureError as exc:
            raise AuthenticationError("AUTH_BAD_SIGNATURE", "Token signature is invalid") from exc
        except jwt.PyJWTError as exc:
            raise AuthenticationError("AUTH_INVALID", "Token is invalid") from exc
        roles = tuple(claims.get("realm_access", {}).get("roles", []))
        scopes = tuple(s for s in claims.get("scope", "").split() if s)
        return Principal(subject=claims["sub"], roles=roles, scopes=scopes, token_id=claims.get("jti", ""))


dev_idp = DevIdentityProvider()


def exchange_for_mcp_token(principal: Principal) -> str:
    """Delegated, short-lived token for the MCP audience (OAuth 2.0 token exchange, RFC 8693).

    Dev mode signs it locally. In oidc mode this would call Keycloak's token
    exchange endpoint; that integration is not implemented in this prototype.
    """
    if settings.auth_mode != "dev":
        raise NotImplementedError("Configure Keycloak token exchange for oidc mode")
    return dev_idp.issue(principal.subject, list(principal.roles), list(principal.scopes),
                         audience=settings.mcp_audience, ttl_s=300)
