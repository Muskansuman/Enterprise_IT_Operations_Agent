"""Application settings, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    # Identity. In "dev" mode a local signing key stands in for Keycloak; in
    # "oidc" mode tokens are validated against the issuer's JWKS endpoint.
    auth_mode: str = field(default_factory=lambda: _env("AUTH_MODE", "dev"))
    oidc_issuer: str = field(default_factory=lambda: _env("OIDC_ISSUER", "http://localhost:8080/realms/itops"))
    oidc_audience: str = field(default_factory=lambda: _env("OIDC_AUDIENCE", "itops-agent"))
    oidc_jwks_url: str = field(default_factory=lambda: _env("OIDC_JWKS_URL", "http://localhost:8080/realms/itops/protocol/openid-connect/certs"))
    # Service-to-service audience used when the agent calls MCP servers.
    mcp_audience: str = field(default_factory=lambda: _env("MCP_AUDIENCE", "itops-mcp"))

    # MCP client behaviour
    tool_timeout_s: float = float(_env("TOOL_TIMEOUT_S", "2.0"))
    tool_max_attempts: int = int(_env("TOOL_MAX_ATTEMPTS", "3"))
    tool_backoff_s: float = float(_env("TOOL_BACKOFF_S", "0.05"))

    # Approval: write actions that need a human decision
    approval_required_actions: tuple[str, ...] = ("create_support_ticket",)

    checkpoint_db: str = field(default_factory=lambda: _env("CHECKPOINT_DB", str(ROOT / ".runtime" / "checkpoints.sqlite")))
    dev_key_path: str = field(default_factory=lambda: _env("DEV_KEY_PATH", str(ROOT / ".runtime" / "dev-signing-key.pem")))
    audit_log_path: str = field(default_factory=lambda: _env("AUDIT_LOG_PATH", str(ROOT / ".runtime" / "audit.jsonl")))

    policy_dir: Path = DATA_DIR / "synthetic_policies"
    employees_file: Path = DATA_DIR / "synthetic_employees" / "employees.json"
    assets_file: Path = DATA_DIR / "synthetic_assets" / "assets.json"
    tickets_file: Path = DATA_DIR / "synthetic_assets" / "tickets.json"


settings = Settings()
