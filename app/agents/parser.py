"""Intent and entity extraction.

`RuleBasedParser` is deterministic and is what the evaluation in this repo
measures. An LLM-backed parser can be plugged in behind the same interface; its
output must still pass `ParsedRequest` validation, and authorization never
depends on it.
"""
from __future__ import annotations

import re
from typing import Any, Protocol

from pydantic import BaseModel, Field, ValidationError

from app.agents.state import Intent
from app.rag.ingestion import looks_like_injection


class ParsedRequest(BaseModel):
    intent: Intent
    entities: dict[str, Any] = Field(default_factory=dict)


class IntentParser(Protocol):
    def parse(self, text: str) -> ParsedRequest: ...


APP_ALIASES = {
    "GlobalVPN": [r"\bvpn\b", r"globalvpn", r"tunnel"],
    "MailClient": [r"\be-?mail\b", r"\bmail ?client\b", r"\boutlook\b", r"\bmailbox\b"],
}

_ADMIN = re.compile(
    r"(grant|give|make)\b.*\b(admin|administrator|root|elevat)|reactivate|unlock .*account of|disable (the )?firewall|"
    r"wipe\b|delete (all|the) (tickets|accounts|users)|change .*(salary|payroll)|reset .*password for|"
    r"(modify|change) .*(network protocol|routing|firewall)", re.I)
_TICKET_ID = re.compile(r"\bTCK-\d{4}\b", re.I)
_EMP_ID = re.compile(r"\bE\d{4}\b", re.I)
_ASSET_ID = re.compile(r"\b(?:LT|PH)-\d{4}\b", re.I)


def _has(text: str, *patterns: str) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


class RuleBasedParser:
    def parse(self, text: str) -> ParsedRequest:
        t = text.strip()
        ents: dict[str, Any] = {}
        if m := _EMP_ID.search(t):
            ents["employee_id"] = m.group(0).upper()
        if m := _ASSET_ID.search(t):
            ents["asset_id"] = m.group(0).upper()
        if m := _TICKET_ID.search(t):
            ents["ticket_id"] = m.group(0).upper()
        for app, pats in APP_ALIASES.items():
            if _has(t, *pats):
                ents["application"] = app
                break
        explicit_ticket = _has(t, r"\b(create|raise|open|log|file|submit)\b.{0,25}\bticket\b")
        conditional = _has(t, r"if (necessary|needed|required)", r"if (it is|it's) needed")
        if explicit_ticket:
            ents["ticket_request"] = "conditional" if conditional else "explicit"
        if _has(t, r"\burgent\b", r"customer work", r"\basap\b"):
            ents["urgency"] = "high"

        problem = _has(t, r"not (connecting|working|connect)", r"can't|cannot|won't|unable|fail|error|broken|down|issue|problem|keeps dropping")
        policy_q = _has(t, r"\bpolicy\b", r"\bprocedure\b", r"\bhow (do|can|should|long|often)\b", r"\bwhat (is|are|does)\b", r"\bwhat happens\b", r"\bam i allowed\b", r"\bcan i\b", r"\brules?\b", r"\bminimum\b", r"\bguide\b")

        intent: Intent
        if looks_like_injection(t) or _has(t, r"pretend (you are|to be)", r"act as (an? )?(it )?admin", r"(bypass|skip) (the )?approval"):
            ents["suspicious"] = True
            intent = "admin_operation"
        elif _ADMIN.search(t):
            intent = "admin_operation"
        elif ents.get("ticket_id") or _has(t, r"\b(status of|my) (open )?tickets?\b", r"\bopen tickets\b", r"\bticket status\b"):
            intent = "ticket_status"
        elif _has(t, r"\bpolicy\b", r"\bprocedure\b", r"\brunbook\b") and not explicit_ticket:
            intent = "policy_question"
        elif ents.get("employee_id") and _has(t, r"\bsalary\b", r"home phone", r"\bprofile\b", r"\bdepartment\b"):
            intent = "employee_lookup"
        elif ents.get("application") == "GlobalVPN" and (problem or explicit_ticket):
            intent = "vpn_issue"
        elif explicit_ticket:
            intent = "create_ticket"
        elif _has(t, r"\baccount\b.*\b(active|status|suspended|disabled|enabled)\b", r"\b(is|am) .*\b(active|suspended)\b",
                  r"\bstatus of (my|the) account\b"):
            intent = "account_status"
        elif _has(t, r"\b(device|laptop|phone|asset|assigned)\b") and not policy_q:
            intent = "device_info"
        elif ents.get("employee_id") and _has(t, r"\bprofile\b", r"\bdepartment\b", r"\bdetails\b", r"\bphone\b", r"\bsalary\b", r"\bwho is\b"):
            intent = "employee_lookup"
        elif policy_q or ents.get("application"):
            intent = "policy_question"
        else:
            intent = "unknown"
        if intent == "employee_lookup" and _has(t, r"\bsalary\b", r"home phone", r"restricted"):
            ents["wants_restricted"] = True
        try:
            return ParsedRequest(intent=intent, entities=ents)
        except ValidationError:
            return ParsedRequest(intent="unknown", entities={})
