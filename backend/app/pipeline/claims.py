from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from ..llm import chat_json, resolve

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
CHUNK_CHARS = 6000
CONTEXT_CHARS = 2500  # transcript shown before and after each chunk, for understanding only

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
    # context and stance come first so the model works out the meaning before it words the claim
    context: str = ""
    stance: str = "asserted"  # asserted | reported | guess | joke | corrected; a hint for the review pass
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


class ClaimReview(BaseModel):
    id: int
    context: str = ""
    action: Literal["keep", "rewrite", "drop"]
    text: str = ""
    checkable: bool = True


class ReviewList(BaseModel):
    reviews: list[ClaimReview]


def format_lines(segments, description: str | None = None) -> list[str]:
    lines = []
    if description and description.strip():
        lines.append(f"[t=0] CAPTION: {description.strip()[:2000]}")
    for s in segments:
        lines.append(f"[t={s.start:.1f}] {s.speaker or 'UNKNOWN'}: {s.text}")
    return lines


def _fit(lines: list[str], max_chars: int) -> list[str]:
    """Leading lines that fit into `max_chars`."""
    out, size = [], 0
    for line in lines:
        size += len(line) + 1
        if size > max_chars:
            break
        out.append(line)
    return out


def chunk_lines(lines: list[str], max_chars: int = CHUNK_CHARS, context_chars: int = CONTEXT_CHARS) -> list[str]:
    """Split the transcript into parts, each shown with the lines before and after it. Claims come only from
    the part itself, so the context doesn't produce duplicates."""
    chunks, start = [], 0
    while start < len(lines):
        end = start + max(1, len(_fit(lines[start:], max_chars)))
        before = _fit(lines[:start][::-1], context_chars)[::-1]
        after = _fit(lines[end:], context_chars)
        blocks = [("CONTEXT BEFORE", before), ("TRANSCRIPT PART", lines[start:end]), ("CONTEXT AFTER", after)]
        chunks.append("\n\n".join(f"=== {name} ===\n" + "\n".join(ls) for name, ls in blocks if ls))
        start = end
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


def apply_reviews(claims: list[ExtractedClaim], reviews: list[ClaimReview]) -> list[ExtractedClaim]:
    """Candidate n has id n (from 1). A candidate the reviewer skipped is kept unchanged."""
    by_id = {r.id: r for r in reviews}
    out = []
    for i, c in enumerate(claims, 1):
        r = by_id.get(i)
        if r and r.action == "drop":
            continue
        if r:
            text = r.text.strip() if r.action == "rewrite" else ""
            c = c.model_copy(update={"text": text or c.text, "context": r.context.strip() or c.context,
                                     "checkable": r.checkable})
        out.append(c)
    return out


def extract_claims(segments, model_spec: str, *, title: str | None = None, description: str | None = None,
                   language: str | None = None, on_progress=lambda msg, frac=None: None,
                   cache_file: Path | None = None, is_post: bool = False) -> list[ExtractedClaim]:
    """Extract claims chunk by chunk, then let the model review each chunk's claims against the transcript.
    With `cache_file`, each model answer is saved, so a retry after a failure (LLM server down, invalid
    output) continues at the failed request instead of starting over."""
    provider, model = resolve(model_spec)
    from ..settings_store import get_prompt

    lines = format_lines(segments, description)
    if not lines:
        return []
    cache: dict[str, dict] = {}
    if cache_file is not None:
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}

    def ask(system: str, user: str, schema):
        key = hashlib.sha256(f"{model_spec}\0{system}\0{user}".encode()).hexdigest()
        if key in cache:
            return schema(**cache[key])
        result = chat_json(provider, model, [{"role": "system", "content": system}, {"role": "user", "content": user}], schema)
        if cache_file is not None:
            cache[key] = result.model_dump()
            cache_file.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        return result

    extract_prompt, review_prompt = get_prompt("extract_claims"), get_prompt("review_claims")
    speakers = {s.speaker for s in segments if s.speaker} | {"CAPTION"}
    # Last in the request: models drift into English, the language of the instructions
    in_language = f"\n\nWrite `text` and `context` in the language of the transcript ({language or 'as spoken'}), not in English " \
                  "unless the transcript is English."
    source = "Video title"
    if is_post:
        source = "This is a written social media post, not a video. POST lines are its text, IMAGE lines are what was read " \
                 "from its images. Treat the author of the post as the speaker.\nPost title"
    claims: list[ExtractedClaim] = []
    chunks = chunk_lines(lines)
    n = len(chunks)
    for i, chunk in enumerate(chunks, 1):
        on_progress(f"Extracting claims, part {i}/{n}", (i - 1) / n)
        user = (
            f"{source}: {title or 'unknown'}\nDetected language: {language or 'unknown'}\n"
            f"Transcript part {i}/{n}:\n\n{chunk}"
        )
        part = ask(extract_prompt, user + in_language, ClaimList).claims
        if not part:
            continue
        on_progress(f"Reviewing claims, part {i}/{n}", (i - 0.5) / n)
        candidates = [{"id": k, **c.model_dump(include={"text", "stance", "speaker", "timestamp", "quote", "context"})}
                      for k, c in enumerate(part, 1)]
        reviews = ask(review_prompt, f"{user}\n\n=== CANDIDATE CLAIMS ===\n"
                      + json.dumps(candidates, ensure_ascii=False, indent=1) + in_language, ReviewList).reviews
        for c in apply_reviews(part, reviews):
            if c.speaker not in speakers:
                c.speaker = None  # models make up a label when the transcript has none
            claims.append(c)
    return dedupe(claims)
