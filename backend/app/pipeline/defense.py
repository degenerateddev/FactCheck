"""The speaker's "lawyer": started by hand for a false/mixed check. It searches for evidence that supports a
reasonable reading of the claim and argues for it. A neutral judge then weighs the original check against
the defense and gives the final verdict, under the same source rules as a normal check."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from ..llm import chat_json, resolve
from ..search import SearchResult
from ..search.credibility import rate
from ..settings_store import get_policy, get_prompt
from .chat import VERDICT_LABEL
from .check import (CitedSource, Queries, Verdict, _cred, apply_credibility_guard, format_evidence,
                    gather_evidence, verdict_system_prompt)

DEFENSIBLE = ("false", "mostly_false", "mixed")


class DefenseArgument(BaseModel):
    argument: str = ""
    sources: list[CitedSource] = Field(default_factory=list)


def _original_evidence(sources: list[dict]) -> list[SearchResult]:
    """Everything the original check retrieved, with the text its verdict model saw, re-rated against the
    current source lists. Checks made before the text was saved only have their cited quotes."""
    out = []
    for s in sources:
        text, cited = s.get("text") or "", not s.get("uncited")
        if not cited and not text:
            continue  # nothing to read
        r = rate(s["url"], s.get("kind", "web"))
        tier, reason = r.tier, r.reason
        if s.get("credibility") == "low" and str(s.get("credibility_reason", "")).startswith("republishes"):
            tier, reason = "low", s["credibility_reason"]  # inherited from a propaganda copy at check time
        label = (f'CITED BY THE FACT-CHECK: "{s.get("quote") or "-"}"' if cited
                 else "Retrieved by the fact-check, but not cited by it")
        out.append(SearchResult(url=s["url"], title=s.get("title", ""), snippet=s.get("quote", ""), content=text,
                                kind=s.get("kind", "web"), publisher=s.get("publisher") or "", rating=s.get("rating") or "",
                                extra={"tier": tier, "tier_reason": reason, "label": label,
                                       "copies": s.get("copy_sources") or []}))
    return out


def defend(verdict: str, reasoning: str, sources: list[dict], claim_text: str, model_spec: str, *,
           speaker: str | None = None, context: str | None = None, said: str | None = None,
           language: str | None = None, on_progress=lambda m: None) -> dict:
    """verdict/reasoning/sources: the original check's result."""
    provider, model = resolve(model_spec)
    policy = get_policy()
    case = (f"Today: {date.today().isoformat()}\nContext (video): {context or '-'}\nSpeaker: {speaker or '-'}\n\n"
            f"WHAT WAS SAID IN THE VIDEO:\n{said or '-'}\n\nCLAIM: {claim_text}\n\n"
            f"ORIGINAL FACT-CHECK: {VERDICT_LABEL.get(verdict, verdict)}\n{reasoning.strip()}")

    on_progress("Lawyer: planning searches")
    q = chat_json(provider, model, [{"role": "system", "content": get_prompt("defense_queries")},
                                    {"role": "user", "content": case}], Queries)
    queries = [x.strip() for x in q.queries if x.strip()][:3] or [claim_text]

    original = _original_evidence(sources)
    known = {e.url for e in original}
    found = [e for e in gather_evidence(claim_text, queries, language, on_progress, policy=policy) if e.url not in known]
    evidence = original + found  # numbered together: [1..len(original)] are the fact-check's own sources

    on_progress("Lawyer: arguing the case")
    arg = chat_json(provider, model, [
        {"role": "system", "content": get_prompt("defense")},
        {"role": "user", "content": f"{case}\n\nEVIDENCE (items 1-{len(original)} were used by the fact-check):\n"
                                    f"{format_evidence(evidence) or '-'}"},
    ], DefenseArgument)
    argument = arg.argument.strip() or "(The lawyer gave no argument.)"

    on_progress("Judge: final ruling")
    v = chat_json(provider, model, [
        {"role": "system", "content": verdict_system_prompt(policy, "defense_verdict")},
        {"role": "user", "content": f"{case}\n\nDEFENSE:\n{argument}\n\n"
                                    f"EVIDENCE (items 1-{len(original)} were retrieved by the fact-check, the rest were "
                                    f"found by the defense):\n{format_evidence(evidence) or '-'}"},
    ], Verdict)
    final, confidence, why = apply_credibility_guard(v.verdict, v.confidence, v.reasoning, v.sources, evidence, policy)
    if not any(1 <= s.id <= len(evidence) for s in v.sources) and final != "unverifiable":
        confidence = min(confidence, 0.3)
        why += "\n\n(Warning: the judge cited no evidence for this verdict.)"

    # The defense's own sources, cited ones (by lawyer or judge) first
    cited_ids = {s.id for s in arg.sources + v.sources}
    quotes = {s.id: s.quote for s in arg.sources if s.quote}
    out = []
    for i, e in enumerate(found, len(original) + 1):
        out.append({"url": e.url, "title": e.title, "quote": quotes.get(i, ""), "kind": e.kind, "publisher": e.publisher,
                    "rating": e.rating, **({} if i in cited_ids else {"uncited": True}), **_cred(e)})
    out.sort(key=lambda s: bool(s.get("uncited")))
    return {"argument": argument, "queries": queries, "sources": out, "verdict": final, "confidence": confidence,
            "reasoning": why}
