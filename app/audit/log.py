"""Append-only audit log with redaction.

Every authorization decision, approval and tool result is recorded. Values
that look like credentials are redacted before they are written, so the log
and evaluation artifacts never hold tokens.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from app.config import settings

_SECRET_KEYS = re.compile(r"(token|secret|password|authorization|api[_-]?key|cookie)", re.I)
_JWT_LIKE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
_BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]+")


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if _SECRET_KEYS.search(str(k)) else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return _BEARER.sub("Bearer [REDACTED]", _JWT_LIKE.sub("[REDACTED_JWT]", value))
    return value


class AuditLog:
    def __init__(self, path: str | None = None):
        self.path = Path(path or settings.audit_log_path)
        self._events: list[dict] = []
        self._lock = threading.Lock()

    def record(self, event_type: str, *, request_id: str, actor: str | None, **details: Any) -> dict:
        event = {
            "event_id": str(uuid.uuid4()),
            "ts": time.time(),
            "event_type": event_type,
            "request_id": request_id,
            "actor": actor,
            "details": redact(details),
        }
        with self._lock:
            self._events.append(event)
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a") as fh:
                    fh.write(json.dumps(event) + "\n")
            except OSError:
                pass  # the in-memory copy is still kept; a real deployment would alert here
        return event

    def events(self, request_id: str | None = None) -> list[dict]:
        with self._lock:
            return [e for e in self._events if request_id is None or e["request_id"] == request_id]

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


audit_log = AuditLog()
