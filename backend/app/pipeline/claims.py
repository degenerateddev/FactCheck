from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from ..llm import chat_json, resolve

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
CHUNK_CHARS = 8000

# Topic tags used for filtering in the UI. A claim can carry several (e.g. politics + conspiracy).
TOPICS = ("politics", "science", "economy", "culture_war", "feminism", "conspiracy")
_TOPIC_ALIASES = {
    "political": "politics", "policy": "politics", "law": "politics", "government": "politics",
    "sciences": "science", "scientific": "science", "health": "science", "medicine": "science",
    "medical": "science", "climate": "science",
    "economic": "economy", "economics": "economy", "finance": "economy", "business": "economy",
    "culturewar": "culture_war", "culture": "culture_war", "identity_politics": "culture_war", "woke": "culture_war",
    "feminist": "feminism", "gender": "feminism", "women": "feminism",
    "conspiracy_theory": "conspiracy", "conspiracies": "conspiracy", "conspiracy_theories": "conspiracy",
}
# Fallback for prompts that don't produce topics (e.g. a customised prompt): derive from the claim type.
_CATEGORY_TOPICS = {"politics": "politics", "law": "politics", "science": "science", "health": "science",
                    "economy": "economy"}


def normalize_topics(values) -> list[str]:
    if isinstance(values, str):
        values = re.split(r"[,;/|]", values)
    out: list[str] = []
    for v in values or []:
        key = re.sub(r"[\s\-]+", "_", str(v).strip().lower())
        key = _TOPIC_ALIASES.get(key, key)
        if key in TOPICS and key not in out:
            out.append(key)
    return out


def topics_from_category(category: str) -> list[str]:
    t = _CATEGORY_TOPICS.get((category or "").strip().lower())
    return [t] if t else []


class ExtractedClaim(BaseModel):
    text: str
    speaker: Optional[str] = None
    timestamp: Optional[float] = None
    quote: str = ""
    checkable: bool = True
    category: str = "other"
    topics: list[str] = Field(default_factory=list)

    @field_validator("topics", mode="before")
    @classmethod
    def _norm_topics(cls, v):
        return normalize_topics(v)

    @model_validator(mode="after")
    def _fallback_topics(self):
        if not self.topics:
            self.topics = topics_from_category(self.category)
        return self


class ClaimList(BaseModel):
    claims: list[ExtractedClaim] = Field(default_factory=list)


def format_lines(segments, description: str | None = None) -> list[str]:
    lines = []
    if description and description.strip():
        lines.append(f"[t=0] CAPTION: {description.strip()[:2000]}")
    for s in segments:
        lines.append(f"[t={s.start:.1f}] {s.speaker or 'SPEAKER'}: {s.text}")
    return lines


def chunk_lines(lines: list[str], max_chars: int = CHUNK_CHARS) -> list[str]:
    chunks, cur, size = [], [], 0
    for line in lines:
        if cur and size + len(line) > max_chars:
            chunks.append("\n".join(cur))
            cur, size = cur[-2:], sum(len(x) for x in cur[-2:])  # small overlap for context
        cur.append(line)
        size += len(line) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def dedupe(claims: list[ExtractedClaim]) -> list[ExtractedClaim]:
    seen, out = set(), []
    for c in claims:
        key = _norm(c.text)
        if key and key not in seen:
            seen.add(key)
            out.append(c)
    return out


def extract_claims(segments, model_spec: str, *, title: str | None = None, description: str | None = None,
                   language: str | None = None, on_progress=lambda msg, frac=None: None,
                   cache_file: Path | None = None) -> list[ExtractedClaim]:
    """Extract claims chunk by chunk. With `cache_file`, each finished chunk is saved, so a retry after a
    failure (LLM server down, invalid output) continues at the failed chunk instead of starting over."""
    provider, model = resolve(model_spec)
    from ..settings_store import get_prompt

    system = get_prompt("extract_claims")
    lines = format_lines(segments, description)
    if not lines:
        return []
    cache: dict[str, list] = {}
    if cache_file is not None:
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
    claims: list[ExtractedClaim] = []
    chunks = chunk_lines(lines)
    for i, chunk in enumerate(chunks, 1):
        on_progress(f"Extracting claims, part {i}/{len(chunks)}", (i - 1) / len(chunks))
        user = (
            f"Video title: {title or 'unknown'}\nDetected language: {language or 'unknown'}\n"
            f"Transcript part {i}/{len(chunks)}:\n\n{chunk}"
        )
        key = hashlib.sha256(f"{model_spec}\0{system}\0{user}".encode()).hexdigest()
        if key in cache:
            part = [ExtractedClaim(**c) for c in cache[key]]
        else:
            result = chat_json(provider, model, [{"role": "system", "content": system}, {"role": "user", "content": user}], ClaimList)
            part = result.claims
            if cache_file is not None:
                cache[key] = [c.model_dump() for c in part]
                cache_file.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        claims.extend(part)
    return dedupe(claims)
