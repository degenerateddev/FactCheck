"""User-editable settings: LLM prompts, source-weighting policy and the user's source reliability list.

Defaults live in code / app/prompts/*.md; the DB only stores what the user changed, so "reset" = delete the row
and improved defaults in new releases reach everyone who didn't customise them.
"""
from __future__ import annotations

import threading
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy.dialects.sqlite import insert
from sqlmodel import select

from .db import session
from .models import Setting, SourceRule, UsedSource, now

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

PROMPTS = {
    "verdict": "Verdict (judging a claim against the evidence)",
    "search_queries": "Search queries (what to search for)",
    "extract_claims": "Claim extraction (finding checkable claims in a transcript)",
    "review_claims": "Claim review (does each claim match what the speaker meant?)",
    "chat": "Chat (follow-up questions about a check)",
    "defense_queries": "Defense search (what the speaker's lawyer searches for)",
    "defense": "Defense (the lawyer argues for the speaker)",
    "defense_verdict": "Final ruling (check vs. defense)",
}

TIERS = ("high", "unknown", "low")

DEFAULT_POLICY: dict = {
    # How each tier is described to the verdict model. This is the "weighting" in plain language.
    "tier_guidance": {
        "high": "Fact-checkers, wire services, public broadcasters, official statistics, peer-reviewed science. "
                "Strong evidence; a HIGH primary source (official data, the original document, a court ruling) "
                "can settle a claim on its own.",
        "unknown": "Judge by content: does it cite primary sources, name people, documents, data? "
                   "Supporting evidence, but not enough on its own.",
        "low": "State propaganda outlets or documented disinformation networks. Evidence only of what that outlet "
               "or government SAYS, never of what is TRUE. Never rate a claim true or mostly_true because LOW "
               "sources assert it.",
    },
    "factcheck_guidance": "An EXISTING FACT-CHECK that rates the claim (or a very close variant) outweighs ordinary "
                          "web results. If a reputable fact-check rates it false/misleading, explain why you would "
                          "disagree before doing so.",
    # For true/mostly_true: this many independent non-LOW sources, unless one HIGH source / fact-check confirms it.
    "min_independent_sources": 2,
    # Confidence cap when a true/mostly_true verdict has fewer independent non-LOW sources than required.
    "insufficient_sources_confidence_cap": 0.6,
    # Hard rule: true/mostly_true resting only on LOW sources -> unverifiable.
    "downgrade_low_only": True,
    # Remove LOW sources from the evidence entirely (otherwise they are shown, labelled, so the model can say
    # who is spreading a claim).
    "exclude_low": False,
    # Spend full-page fetches on LOW sources too (otherwise they keep only their search snippet).
    "fetch_low_pages": False,
    # A site of unknown standing that republishes a LOW source's text verbatim inherits the LOW rating.
    "taint_copies_of_low": True,
}

_lock = threading.Lock()
_rules_cache: dict[str, dict] | None = None


# ---------- generic key/value ----------
def _get(key: str):
    with session() as s:
        row = s.get(Setting, key)
        return None if row is None else row.value


def _put(key: str, value) -> None:
    with session() as s:
        row = s.get(Setting, key)
        if row is None:
            s.add(Setting(key=key, value=value))
        else:
            row.value, row.updated_at = value, now()
            s.add(row)
        s.commit()


def _delete(key: str) -> None:
    with session() as s:
        row = s.get(Setting, key)
        if row is not None:
            s.delete(row)
            s.commit()


# ---------- prompts ----------
def default_prompt(name: str) -> str:
    if name not in PROMPTS:
        raise KeyError(name)
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def get_prompt(name: str) -> str:
    custom = _get(f"prompt.{name}")
    return custom if isinstance(custom, str) and custom.strip() else default_prompt(name)


def set_prompt(name: str, text: str) -> None:
    default_prompt(name)  # validates name
    if text.strip() == default_prompt(name).strip():
        _delete(f"prompt.{name}")
    else:
        _put(f"prompt.{name}", text)


def reset_prompt(name: str) -> None:
    _delete(f"prompt.{name}")


def list_prompts() -> list[dict]:
    out = []
    for name, label in PROMPTS.items():
        custom = _get(f"prompt.{name}")
        out.append({"name": name, "label": label, "value": get_prompt(name), "default": default_prompt(name),
                    "customized": isinstance(custom, str) and bool(custom.strip())})
    return out


# ---------- source policy ----------
def get_policy() -> dict:
    policy = deepcopy(DEFAULT_POLICY)
    custom = _get("source_policy") or {}
    for k, v in custom.items():
        if k == "tier_guidance" and isinstance(v, dict):
            policy["tier_guidance"].update({t: str(x) for t, x in v.items() if t in TIERS and str(x).strip()})
        elif k in policy:
            policy[k] = v
    return policy


def validate_policy(p: dict) -> dict:
    """Coerce/validate a policy coming from the UI; raises ValueError on bad input."""
    out = deepcopy(DEFAULT_POLICY)
    for k, v in p.items():
        if k not in out:
            continue
        if k == "tier_guidance":
            if not isinstance(v, dict):
                raise ValueError("tier_guidance must be an object")
            out[k].update({t: str(x) for t, x in v.items() if t in TIERS and str(x).strip()})
        elif isinstance(DEFAULT_POLICY[k], bool):
            out[k] = bool(v)
        elif k == "min_independent_sources":
            out[k] = int(v)
            if not 1 <= out[k] <= 5:
                raise ValueError("min_independent_sources must be 1-5")
        elif k == "insufficient_sources_confidence_cap":
            out[k] = float(v)
            if not 0.0 <= out[k] <= 1.0:
                raise ValueError("insufficient_sources_confidence_cap must be 0-1")
        else:
            out[k] = str(v)
    return out


def set_policy(p: dict) -> dict:
    policy = validate_policy(p)
    _put("source_policy", policy)
    return policy


def reset_policy() -> None:
    _delete("source_policy")


def render_policy(policy: dict) -> str:
    """The source-weighting section injected into the verdict prompt at {{SOURCE_POLICY}}."""
    g = policy["tier_guidance"]
    n = int(policy["min_independent_sources"])
    lines = [
        "Weighing sources - every evidence item carries a SOURCE RELIABILITY label:",
        f"- HIGH: {g['high']}",
        f"- UNKNOWN: {g['unknown']}",
        f"- LOW: {g['low']}",
        f"- {policy['factcheck_guidance']}",
        f"- For \"true\"/\"mostly_true\", require confirmation from at least {n} independent, non-LOW source"
        f"{'s' if n != 1 else ''}, or one HIGH primary source (official data, the original document, a court "
        "ruling, a fact-check).",
    ]
    return "\n".join(lines)


# ---------- user source list ----------
def normalize_domain(value: str) -> str:
    v = value.strip().lower()
    if "://" in v:
        v = urlparse(v).hostname or ""
    v = v.split("/")[0].split(":")[0].strip(".")
    if v.startswith("www."):
        v = v[4:]
    if not v or "." not in v or " " in v:
        raise ValueError(f"Not a domain: {value!r}")
    return v


def user_rules() -> dict[str, dict]:
    """{domain: {"tier", "reason"}} - cached; invalidated on every write."""
    global _rules_cache
    with _lock:
        if _rules_cache is None:
            with session() as s:
                _rules_cache = {r.domain: {"tier": r.tier, "reason": r.reason} for r in s.exec(select(SourceRule))}
        return _rules_cache


def _invalidate():
    global _rules_cache
    with _lock:
        _rules_cache = None


def list_user_rules() -> list[dict]:
    with session() as s:
        rows = s.exec(select(SourceRule).order_by(SourceRule.created_at.desc())).all()
        return [{"domain": r.domain, "tier": r.tier, "reason": r.reason, "created_at": r.created_at} for r in rows]


def upsert_rule(domain: str, tier: str, reason: str = "") -> dict:
    if tier not in TIERS:
        raise ValueError(f"tier must be one of {TIERS}")
    d = normalize_domain(domain)
    with session() as s:
        row = s.get(SourceRule, d) or SourceRule(domain=d, tier=tier)
        row.tier, row.reason = tier, reason.strip()[:200]
        s.add(row)
        s.commit()
    _invalidate()
    return {"domain": d, "tier": tier, "reason": reason.strip()[:200]}


def delete_rule(domain: str) -> bool:
    d = normalize_domain(domain)
    with session() as s:
        row = s.get(SourceRule, d)
        if row is None:
            return False
        s.delete(row)
        s.commit()
    _invalidate()
    return True


# ---------- sources used in checks ----------
def record_used_sources(sources: list[dict]) -> None:
    """Add the sites behind one check's sources to the project-wide list, each counted once per check."""
    from .search.credibility import publication_of

    sites = {publication_of(x["url"]): x["kind"] for x in sources}
    with session() as s:
        for domain, kind in sites.items():
            if "." in domain:  # an upsert, because checks can finish at the same time
                s.exec(insert(UsedSource).values(domain=domain, kind=kind, checks=1).on_conflict_do_update(
                    index_elements=["domain"], set_={"kind": kind, "checks": UsedSource.checks + 1}))
        s.commit()


def list_used_sources() -> list[dict]:
    """Most used first, with the rating the next check would give each site."""
    from .search.credibility import rate

    with session() as s:
        rows = s.exec(select(UsedSource).order_by(UsedSource.checks.desc(), UsedSource.domain)).all()
    out = []
    for r in rows:
        rating = rate(f"https://{r.domain}", r.kind)
        out.append({"domain": r.domain, "checks": r.checks, "tier": rating.tier, "reason": rating.reason})
    return out
