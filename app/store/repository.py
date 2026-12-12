"""Synthetic system-of-record behind the MCP servers.

Stands in for the HR directory, CMDB and ticketing system. It loads the
synthetic JSON files and keeps tickets in memory, with idempotency keys so a
retried or replayed write never creates a duplicate ticket. A PostgreSQL
implementation would expose the same methods.
"""
from __future__ import annotations

import copy
import json
import threading
from dataclasses import dataclass, field

from app.config import settings


@dataclass
class FaultInjector:
    """Lets tests and demos simulate outages and slow tools per server or tool."""
    unavailable: set[str] = field(default_factory=set)        # server names
    delays_s: dict[str, float] = field(default_factory=dict)   # tool name -> delay
    fail_next: dict[str, int] = field(default_factory=dict)    # tool name -> transient failures left
    malicious_output: set[str] = field(default_factory=set)    # tool names returning injected text

    def reset(self) -> None:
        self.unavailable.clear(); self.delays_s.clear(); self.fail_next.clear(); self.malicious_output.clear()


class Repository:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.employees = {e["employee_id"]: e for e in json.loads(settings.employees_file.read_text())}
            self.assets = {a["asset_id"]: a for a in json.loads(settings.assets_file.read_text())}
            self.tickets = {t["ticket_id"]: t for t in json.loads(settings.tickets_file.read_text())}
            self._idempotency: dict[str, str] = {}
            self._next_ticket = 1000

    # -- reads -------------------------------------------------------------
    def employee(self, employee_id: str) -> dict | None:
        e = self.employees.get(employee_id)
        return copy.deepcopy(e) if e else None

    def assets_for(self, employee_id: str) -> list[dict]:
        return [copy.deepcopy(a) for a in self.assets.values() if a["assigned_to"] == employee_id]

    def asset(self, asset_id: str) -> dict | None:
        a = self.assets.get(asset_id)
        return copy.deepcopy(a) if a else None

    def ticket(self, ticket_id: str) -> dict | None:
        t = self.tickets.get(ticket_id)
        return copy.deepcopy(t) if t else None

    def open_tickets(self, employee_id: str) -> list[dict]:
        return [copy.deepcopy(t) for t in self.tickets.values() if t["employee_id"] == employee_id and t["status"] == "open"]

    # -- writes ------------------------------------------------------------
    def create_ticket(self, *, employee_id: str, category: str, summary: str, description: str,
                      priority: str, asset_id: str | None, created_by: str, idempotency_key: str) -> tuple[dict, bool]:
        """Returns (ticket, created). created is False when the key was already used."""
        with self._lock:
            if idempotency_key in self._idempotency:
                return copy.deepcopy(self.tickets[self._idempotency[idempotency_key]]), False
            self._next_ticket += 1
            ticket_id = f"TCK-{self._next_ticket}"
            ticket = {
                "ticket_id": ticket_id, "employee_id": employee_id, "category": category,
                "summary": summary, "description": description, "priority": priority,
                "status": "open", "asset_id": asset_id, "created_by": created_by,
            }
            self.tickets[ticket_id] = ticket
            self._idempotency[idempotency_key] = ticket_id
            return copy.deepcopy(ticket), True


repo = Repository()
faults = FaultInjector()
