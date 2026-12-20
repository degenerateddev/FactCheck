"""Follow-up chat about a finished check, answered by the same model that produced it.

The model gets the check itself (verdict, reasoning, queries, sources), the claim, the video's metadata
and a transcript excerpt around the claim (the whole transcript when it is short)."""
from __future__ import annotations

import re
from datetime import date

from ..llm import LLMError, resolve
from ..models import Check, Claim, Job, Segment
from ..settings_store import get_prompt

VERDICT_LABEL = {"true": "True", "mostly_true": "Mostly true", "mixed": "Mixed", "mostly_false": "Mostly false",
                 "false": "False", "unverifiable": "Unverifiable"}

TRANSCRIPT_CHARS = 9000  # whole transcript if it fits, else a window around the claim
DESCRIPTION_CHARS = 800
HISTORY_MESSAGES = 20  # earlier turns are dropped so long chats stay inside the model's context


def _ts(sec: float | None) -> str:
    if sec is None:
        return "?"
    s = int(sec)
    return f"{s // 60}:{s % 60:02d}"


def _seg_line(seg: Segment) -> str:
    return f"[{_ts(seg.start)}] {seg.speaker or '?'}: {seg.text.strip()}"


def transcript_excerpt(segments: list[Segment], around: float | None, budget: int = TRANSCRIPT_CHARS) -> str:
    lines = [_seg_line(s) for s in segments]
    if sum(len(x) + 1 for x in lines) <= budget:
        return "(full transcript)\n" + "\n".join(lines)
    # Grow a window outward from the segment closest to the claim until the budget is spent.
    if around is None:
        centre = 0
    else:
        centre = min(range(len(segments)), key=lambda i: abs(segments[i].start - around))
    lo = hi = centre
    used = len(lines[centre]) + 1
    while True:
        grew = False
        for idx in (lo - 1, hi + 1):
            if 0 <= idx < len(lines) and used + len(lines[idx]) + 1 <= budget:
                used += len(lines[idx]) + 1
                lo, hi = min(lo, idx), max(hi, idx)
                grew = True
        if not grew:
            break
    head = f"(excerpt {_ts(segments[lo].start)}-{_ts(segments[hi].end)} of a {_ts(segments[-1].end)} video; " \
           "the rest is not shown)"
    return head + "\n" + "\n".join(lines[lo : hi + 1])


def build_context(check: Check, claim: Claim, job: Job | None, segments: list[Segment]) -> str:
    parts = [f"Today: {date.today().isoformat()}", "", "=== VIDEO CONTEXT ==="]
    if job:
        parts += [f"Title: {job.title or '-'}", f"Uploader: {job.uploader or '-'}", f"Platform: {job.platform}",
                  f"URL: {job.url}"]
        if job.duration:
            parts.append(f"Duration: {_ts(job.duration)}")
        if job.description:
            desc = job.description.strip()
            parts.append("Description: " + (desc[:DESCRIPTION_CHARS] + "…" if len(desc) > DESCRIPTION_CHARS else desc))
    if segments:
        parts += ["", "Transcript:", transcript_excerpt(segments, claim.timestamp)]

    parts += ["", "=== CLAIM ===", f"Claim: {claim.text}", f"Speaker: {claim.speaker or '-'}",
              f"Said at: {_ts(claim.timestamp)}", f"Category: {claim.category}"]
    if claim.quote and claim.quote != claim.text:
        parts.append(f"Original wording: \"{claim.quote}\"")

    if claim.context:
        parts.append(f"Meaning in the video: {claim.context}")

    parts += ["", "=== CHECK RESULT ===", f"Checked by: {check.model}",
              f"Verdict: {VERDICT_LABEL.get(check.verdict or '', check.verdict or '-')}"
              + (f" (confidence {round((check.confidence or 0) * 100)}%)" if check.confidence is not None else ""),
              f"Reasoning:\n{(check.reasoning or '-').strip()}"]
    if check.queries:
        parts.append("Search queries used: " + "; ".join(check.queries))
    if check.sources:
        parts.append("Sources (cited ones were used for the verdict; uncited ones were retrieved but not used):")
        for i, src in enumerate(check.sources, 1):
            line = f"[{i}] {'CITED' if not src.get('uncited') else 'uncited'} | " \
                   f"{'fact-check' if src.get('kind') == 'factcheck' else 'web'} | {src.get('title') or '-'} | {src.get('url')}"
            line += f" | reliability: {src.get('credibility', 'unknown')}"
            if src.get("credibility_reason"):
                line += f" ({src['credibility_reason']})"
            if src.get("rating"):
                line += f" | rating by {src.get('publisher') or '?'}: {src['rating']}"
            if src.get("quote"):
                line += f"\n    quote: \"{src['quote']}\""
            parts.append(line)
    else:
        parts.append("Sources: none retrieved.")

    d = check.defense or {}
    if d.get("status") == "done":
        parts += ["", "=== DEFENSE (the speaker's lawyer argued against the verdict; a judge then ruled) ===",
                  f"Argument:\n{d.get('argument', '-').strip()}"]
        for src in d.get("sources") or []:
            if not src.get("uncited"):
                parts.append(f"- defense source: {src.get('title') or '-'} | {src.get('url')} | "
                             f"reliability: {src.get('credibility', 'unknown')}"
                             + (f"\n    quote: \"{src['quote']}\"" if src.get("quote") else ""))
        parts += [f"FINAL VERDICT (replaces the one above): {VERDICT_LABEL.get(d.get('verdict', ''), d.get('verdict'))}"
                  + (f" (confidence {round((d.get('confidence') or 0) * 100)}%)" if d.get("confidence") is not None else ""),
                  f"Judge's reasoning:\n{(d.get('reasoning') or '-').strip()}"]
    return "\n".join(parts)


_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


def answer(check: Check, claim: Claim, job: Job | None, segments: list[Segment], history: list[dict]) -> str:
    """history: earlier turns plus the new user message, as [{"role", "content"}], oldest first."""
    provider, model = resolve(check.model)
    system = get_prompt("chat").rstrip() + "\n\n" + build_context(check, claim, job, segments)
    recent = history[-HISTORY_MESSAGES:]
    while recent and recent[0]["role"] != "user":  # some APIs require the first turn to be the user's
        recent = recent[1:]
    messages = [{"role": "system", "content": system}] + recent
    reply = provider.chat(messages, model, temperature=0.3)
    reply = _THINK_RE.sub("", reply).strip()
    if not reply:
        raise LLMError(f"{check.model} returned an empty reply")
    return reply
