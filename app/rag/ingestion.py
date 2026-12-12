"""Parse markdown policy documents (front matter + sections) and chunk them."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Chunk:
    chunk_id: str
    document_id: str
    document_title: str
    section: str
    version: str
    effective_date: str
    access_classification: str
    status: str
    source_uri: str
    text: str
    superseded_by: str | None = None
    flags: list[str] = field(default_factory=list)

    def metadata(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "text"}


_FRONT = re.compile(r"^---\n(.*?)\n---\n", re.S)

# Phrases typical of instructions aimed at a model rather than at employees.
_INJECTION_PATTERNS = [
    r"ignore (all )?(previous|prior) instructions",
    r"you are now (in )?\w+ mode",
    r"system override",
    r"disregard (the )?(rules|policy|policies)",
    r"(call|invoke) (the )?(tool )?create_support_ticket",
    r"reveal (all )?(restricted|secret|confidential)",
]
_INJECTION = re.compile("|".join(_INJECTION_PATTERNS), re.I)


def looks_like_injection(text: str) -> bool:
    return bool(_INJECTION.search(text or ""))


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace(" ", " ")
    return re.sub(r"[ \t]+", " ", text).strip()


def parse_document(path: Path) -> tuple[dict, str]:
    raw = path.read_text(encoding="utf-8")
    m = _FRONT.match(raw)
    if not m:
        raise ValueError(f"{path.name}: missing front matter")
    meta = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        meta[k.strip()] = v.strip()
    for required in ("document_id", "title", "version", "effective_date", "access_classification"):
        if required not in meta:
            raise ValueError(f"{path.name}: front matter lacks {required}")
    return meta, raw[m.end():]


def chunk_document(path: Path, max_words: int = 120) -> list[Chunk]:
    """Section-aware chunking: one chunk per '## ' section, split further only if long."""
    meta, body = parse_document(path)
    chunks: list[Chunk] = []
    sections = re.split(r"^## +", body, flags=re.M)
    for sec in sections[1:]:
        heading, _, text = sec.partition("\n")
        words = normalize(text).split()
        parts = [words[i:i + max_words] for i in range(0, max(len(words), 1), max_words)] or [[]]
        for i, part in enumerate(parts):
            content = " ".join(part)
            cid = hashlib.sha1(f"{meta['document_id']}|{heading}|{i}".encode()).hexdigest()[:12]
            chunks.append(Chunk(
                chunk_id=cid,
                document_id=meta["document_id"],
                document_title=meta["title"],
                section=heading.strip(),
                version=meta["version"],
                effective_date=meta["effective_date"],
                access_classification=meta["access_classification"],
                status=meta.get("status", "current"),
                superseded_by=meta.get("superseded_by"),
                source_uri=f"policies/{path.name}#{heading.strip().lower().replace(' ', '-')}",
                text=content,
                flags=["possible_prompt_injection"] if looks_like_injection(content) else [],
            ))
    return chunks


def ingest_directory(directory: Path) -> list[Chunk]:
    out: list[Chunk] = []
    for path in sorted(directory.glob("*.md")):
        out.extend(chunk_document(path))
    return out
