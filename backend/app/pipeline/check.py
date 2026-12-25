"""Claim check: LLM writes search queries -> web search + Google Fact Check API -> fetch pages -> LLM verdict."""
from __future__ import annotations

import logging
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ..config import get_config
from ..llm import chat_json, resolve
from ..search import SearchResult, fetch_text, get_search_provider, search_factchecks
from ..search.credibility import TIER_ORDER, cluster_duplicates, rate
from ..settings_store import DEFAULT_POLICY, get_policy, get_prompt, render_policy
from .linked import linked_sources

log = logging.getLogger(__name__)

VERDICTS = ("true", "mostly_true", "mixed", "mostly_false", "false", "unverifiable")


class Queries(BaseModel):
    queries: list[str] = Field(default_factory=list)


class CitedSource(BaseModel):
    id: int
    quote: str = ""


class AuthorSourceCheck(BaseModel):
    id: int
    supports: str = "unclear"  # yes | partly | no | unclear
    note: str = ""


class Verdict(BaseModel):
    verdict: Literal["true", "mostly_true", "mixed", "mostly_false", "false", "unverifiable"]
    confidence: float = 0.5
    reasoning: str = ""
    sources: list[CitedSource] = Field(default_factory=list)
    author_sources: list[AuthorSourceCheck] = Field(default_factory=list)

    @field_validator("verdict", mode="before")
    @classmethod
    def _norm_verdict(cls, v):
        return str(v).strip().lower().replace(" ", "_").replace("-", "_")

    @field_validator("confidence", mode="before")
    @classmethod
    def _clamp(cls, v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return 0.5
        return max(0.0, min(1.0, v / 100 if v > 1 else v))


def gather_evidence(claim_text: str, queries: list[str], language: str | None, on_progress=lambda m: None,
                    policy: dict | None = None) -> list[SearchResult]:
    cfg = get_config()["search"]
    policy = policy or get_policy()
    max_results = int(cfg.get("max_results", 5))
    evidence: list[SearchResult] = []
    seen: set[str] = set()

    def add(items):
        for it in items:
            key = it.url.split("#")[0].rstrip("/")
            if key not in seen:
                seen.add(key)
                evidence.append(it)

    if cfg.get("factcheck_api_key"):
        on_progress("Searching existing fact-checks")
        for q in [claim_text] + queries[:1]:
            try:
                add(search_factchecks(q, cfg["factcheck_api_key"], max_results=3))
            except Exception as e:
                log.warning("Fact Check API failed: %s", e)

    provider = get_search_provider()
    if provider:
        on_progress(f"Web search ({provider.name})")
        for q in queries:
            try:
                add(provider.search(q, max_results=max_results))
            except Exception as e:
                log.warning("Search '%s' failed: %s", q, e)

    # Rate every source, then order: existing fact-checks, high, unknown, low.
    for e in evidence:
        r = rate(e.url, e.kind)
        e.extra.update(tier=r.tier, tier_reason=r.reason, domain=r.domain)
    evidence.sort(key=lambda e: (e.kind != "factcheck", TIER_ORDER[e.extra["tier"]]))

    on_progress("Reading sources")
    # Spend page fetches on sources worth reading; low-credibility ones keep their snippet only (by default).
    web = [e for e in evidence if e.kind == "web" and (policy["fetch_low_pages"] or e.extra["tier"] != "low")]
    for item in web[: int(cfg.get("fetch_pages", 3))]:
        item.content = fetch_text(item.url, int(cfg.get("page_chars", 3000)))

    evidence = collapse_duplicates(evidence, policy)
    if policy["exclude_low"]:
        evidence = [e for e in evidence if e.extra.get("tier") != "low"]
    return evidence[: int(cfg.get("max_evidence", 12))]


def collapse_duplicates(evidence: list[SearchResult], policy: dict | None = None) -> list[SearchResult]:
    """Merge items that carry the same text (syndicated / copy-pasted stories) into one evidence item.

    Twenty sites repeating one story are one source, not twenty. If a cluster contains a low-credibility
    outlet and its representative is of unknown standing, the representative inherits the low rating
    (verbatim republishing of propaganda is itself a signal).
    """
    policy = policy or DEFAULT_POLICY
    ids = cluster_duplicates([f"{e.title} {e.content or e.snippet}" for e in evidence])
    reps: dict[int, SearchResult] = {}
    for e, cid in zip(evidence, ids):  # evidence is sorted best-first, so the first of a cluster is the rep
        if cid not in reps:
            reps[cid] = e
            e.extra["copies"] = []
            continue
        rep = reps[cid]
        rep.extra["copies"].append({"domain": e.extra["domain"], "tier": e.extra["tier"], "url": e.url})
        if policy["taint_copies_of_low"] and e.extra["tier"] == "low" and rep.extra["tier"] == "unknown":
            rep.extra.update(tier="low", tier_reason=f"republishes text also found on {e.extra['domain']} "
                                                     f"({e.extra['tier_reason']})")
    out = list(reps.values())
    out.sort(key=lambda e: (e.kind != "factcheck", TIER_ORDER[e.extra.get("tier", "unknown")]))
    return out


def format_evidence(evidence: list[SearchResult]) -> str:
    blocks = []
    for i, e in enumerate(evidence, 1):
        tier = e.extra.get("tier", "unknown")
        rating = tier.upper() + (f" - {e.extra['tier_reason']}" if e.extra.get("tier_reason") else "")
        head = (f"[{i}] {'EXISTING FACT-CHECK' if e.kind == 'factcheck' else 'WEB'} | {e.title} | {e.url}\n"
                f"SOURCE RELIABILITY: {rating}")
        if e.kind == "factcheck" and e.rating:
            head += f"\nFACT-CHECK RATING: {e.publisher}: {e.rating}"
        if e.extra.get("label"):
            head += f"\n{e.extra['label']}"
        copies = e.extra.get("copies") or []
        if copies:
            doms = ", ".join(f"{c['domain']} ({c['tier']})" for c in copies[:8])
            head += f"\nSAME TEXT ALSO PUBLISHED BY {len(copies)} OTHER SITE(S): {doms} - counts as ONE source"
        body = e.content or e.snippet
        blocks.append(f"{head}\n{body.strip()}")
    return "\n\n".join(blocks)


def check_claim(claim_text: str, model_spec: str, *, speaker: str | None = None, context: str | None = None,
                said: str | None = None, language: str | None = None, post_text: str | None = None,
                on_progress=lambda m: None) -> dict:
    provider, model = resolve(model_spec)
    today = date.today().isoformat()
    policy = get_policy()

    on_progress("Generating search queries")
    q = chat_json(
        provider, model,
        [
            {"role": "system", "content": get_prompt("search_queries")},
            {"role": "user", "content": f"Today: {today}\nContext: {context or '-'}\n"
                                        f"WHAT WAS SAID IN THE VIDEO:\n{said or '-'}\n\nClaim: {claim_text}"},
        ],
        Queries,
    )
    queries = [x.strip() for x in q.queries if x.strip()][:3] or [claim_text]

    evidence = gather_evidence(claim_text, queries, language, on_progress, policy=policy)
    author, unreadable = linked_sources(claim_text, post_text, model_spec, on_progress) if post_text else ([], [])
    for e in author:  # kept whatever their rating: the user wants to see what the post's own sources say
        r = rate(e.url, e.kind)
        e.extra.update(tier=r.tier, tier_reason=r.reason, domain=r.domain)
    evidence = author + [e for e in evidence if e.url not in {a.url for a in author}]
    if not evidence:
        if get_search_provider() is None:
            why = "No search provider is configured. Configure SearXNG or Tavily in config.yaml."
        else:
            why = ("The search provider returned no results. If you use SearXNG, its upstream engines may be "
                   "rate-limited or CAPTCHA-blocked - check `unresponsive_engines` in its JSON response or its logs.")
        return {
            "verdict": "unverifiable", "confidence": 0.0, "queries": queries, "sources": [],
            "reasoning": f"No evidence could be retrieved. {why}",
        }

    on_progress("Judging claim")
    v = chat_json(
        provider, model,
        [
            {"role": "system", "content": verdict_system_prompt(policy)},
            {
                "role": "user",
                "content": f"Today: {today}\nContext (video): {context or '-'}\nSpeaker: {speaker or '-'}\n\n"
                           f"WHAT WAS SAID IN THE VIDEO:\n{said or '-'}\n\n"
                           f"CLAIM: {claim_text}\n\nEVIDENCE:\n{format_evidence(evidence)}"
                           + (AUTHOR_SOURCES_TASK if author else ""),
            },
        ],
        Verdict,
    )

    # Keep only citations that point to evidence we actually retrieved.
    sources = []
    for s in v.sources:
        if 1 <= s.id <= len(evidence):
            e = evidence[s.id - 1]
            sources.append({"url": e.url, "title": e.title, "quote": s.quote, "kind": e.kind,
                            "publisher": e.publisher, "rating": e.rating, **_cred(e)})
    verdict, confidence, reasoning = v.verdict, v.confidence, v.reasoning
    if not sources and verdict != "unverifiable":
        confidence = min(confidence, 0.3)
        reasoning += "\n\n(Warning: the model cited no retrieved evidence for this verdict.)"
    verdict, confidence, reasoning = apply_credibility_guard(verdict, confidence, reasoning, v.sources, evidence, policy)
    reasoning += author_sources_note(v.author_sources, evidence, unreadable)
    # Also expose retrieved-but-uncited evidence so the user can inspect it.
    cited = {s["url"] for s in sources}
    for e in evidence:
        if e.url not in cited:
            sources.append({"url": e.url, "title": e.title, "quote": "", "kind": e.kind,
                            "publisher": e.publisher, "rating": e.rating, "uncited": True, **_cred(e)})
    # Mark the post's own sources with the model's judgement of whether they back the claim (shown in the UI).
    support = {c.id: c.supports.strip().lower() for c in v.author_sources if c.supports.strip().lower() in _SUPPORT_TEXT}
    author_ids = {e.url: i for i, e in enumerate(evidence, 1) if e.extra.get("author")}
    for s in sources:
        if s["url"] in author_ids:
            s["author_support"] = support.get(author_ids[s["url"]], "unclear")
    return {"verdict": verdict, "confidence": confidence, "reasoning": reasoning, "queries": queries, "sources": sources}


AUTHOR_SOURCES_TASK = """

Items marked LINKED BY THE POST/VIDEO or LISTED IN A SOURCE COLLECTION were supplied by the post or video itself
as its sources. Being linked does not make them right or relevant: read them critically. For EACH such item, add an
entry to "author_sources": {"id": <evidence number>, "supports": "yes" | "partly" | "no" | "unclear", "note": "..."}.
"yes" only if the source itself states what the claim states. Use "partly" or "no" when it says something weaker,
narrower or different (other numbers, dates, places or groups, correlation presented as cause, a study's
limitation left out, an opinion piece, or the topic is not mentioned at all), and say in the note what it really
says. Only items rated "yes" or "partly" may support your verdict, and only as far as their reliability allows.
If the post's own sources do not back the claim, say so in your reasoning."""

_SUPPORT_TEXT = {"yes": "says what is claimed", "partly": "only partly backs the claim",
                 "no": "does NOT say what is claimed", "unclear": "unclear whether it backs the claim"}


def author_sources_note(checks: list[AuthorSourceCheck], evidence: list[SearchResult], unreadable: list[str]) -> str:
    """The model's per-link assessment of the post's own sources, written into the reasoning for the user."""
    by_id = {c.id: c for c in checks}
    lines = []
    for i, e in enumerate(evidence, 1):
        if e.extra.get("author"):
            c = by_id.get(i)
            what = _SUPPORT_TEXT.get(c.supports.strip().lower(), c.supports) if c else "not assessed by the model"
            lines.append(f"- [{i}] {e.url}: {what}" + (f". {c.note.strip()}" if c and c.note.strip() else ""))
    lines += [f"- {u}: could not be read (PDF, paywall, login or blocked), not checked" for u in unreadable]
    return "\n\nSources linked in the post/video:\n" + "\n".join(lines) if lines else ""


def _cred(e: SearchResult) -> dict:
    """Rating plus the text the model saw, so a later defense judge can read the source itself."""
    copies = e.extra.get("copies") or []
    return {"credibility": e.extra.get("tier", "unknown"), "credibility_reason": e.extra.get("tier_reason", ""),
            "copies": len(copies), "text": (e.content or e.snippet or "").strip(),
            "copy_sources": [{"domain": c["domain"], "tier": c["tier"]} for c in copies[:8]]}


def verdict_system_prompt(policy: dict, name: str = "verdict") -> str:
    """The (user-editable) verdict prompt with the (user-editable) source-weighting section filled in."""
    prompt, section = get_prompt(name), render_policy(policy)
    if "{{SOURCE_POLICY}}" in prompt:
        return prompt.replace("{{SOURCE_POLICY}}", section)
    return prompt.rstrip() + "\n\n" + section + "\n"  # placeholder removed in a custom prompt: append


def apply_credibility_guard(verdict: str, confidence: float, reasoning: str, cited: list[CitedSource],
                            evidence: list[SearchResult], policy: dict | None = None) -> tuple[str, float, str]:
    """Hard rules the model cannot talk its way around (configurable in the source policy).

    - true/mostly_true resting only on LOW sources -> unverifiable (downgrade_low_only).
    - fewer independent non-LOW sources than min_independent_sources, and none of them HIGH or a fact-check
      -> confidence capped at insufficient_sources_confidence_cap.
    Duplicate copies were already merged, so every evidence item counts as one independent source.
    """
    policy = policy or DEFAULT_POLICY
    if verdict not in ("true", "mostly_true"):
        return verdict, confidence, reasoning
    items = list({id(e): e for e in (evidence[c.id - 1] for c in cited if 1 <= c.id <= len(evidence))}.values())
    support = [e for e in items if e.extra.get("tier", "unknown") != "low"]
    if items and not support and policy["downgrade_low_only"]:
        return ("unverifiable", min(confidence, 0.3),
                reasoning + "\n\n(Downgraded: the verdict relied only on low-credibility sources such as "
                            "state media or known disinformation outlets. Their repeating a claim is not evidence.)")
    strong = any(e.kind == "factcheck" or e.extra.get("tier") == "high" for e in support)
    need = int(policy["min_independent_sources"])
    cap = float(policy["insufficient_sources_confidence_cap"])
    if support and not strong and len(support) < need and confidence > cap:
        return (verdict, cap,
                reasoning + f"\n\n(Confidence capped: only {len(support)} independent source(s) of unknown "
                            f"reliability support this; {need} required.)")
    return verdict, confidence, reasoning
