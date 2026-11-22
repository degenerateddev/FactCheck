from __future__ import annotations

import httpx

from .base import SearchResult

API = "https://factchecktools.googleapis.com/v1alpha1/claims:search"


def search_factchecks(query: str, api_key: str, *, language: str | None = None, max_results: int = 5) -> list[SearchResult]:
    """Google Fact Check Tools API: existing ClaimReview fact-checks (Correctiv, AFP, PolitiFact, ...)."""
    if not api_key:
        return []
    params = {"query": query[:500], "key": api_key, "pageSize": max_results}
    if language:
        params["languageCode"] = language
    r = httpx.get(API, params=params, timeout=20)
    r.raise_for_status()
    out: list[SearchResult] = []
    for claim in r.json().get("claims", []):
        for review in claim.get("claimReview", [])[:1]:
            if not review.get("url"):
                continue
            out.append(
                SearchResult(
                    url=review["url"],
                    title=review.get("title") or claim.get("text", ""),
                    snippet=f"Claim reviewed: \"{claim.get('text', '')}\" (claimant: {claim.get('claimant', 'unknown')}). "
                    f"Rating by {review.get('publisher', {}).get('name', '?')}: {review.get('textualRating', '?')}",
                    kind="factcheck",
                    publisher=review.get("publisher", {}).get("name", ""),
                    rating=review.get("textualRating", ""),
                    extra={"reviewDate": review.get("reviewDate")},
                )
            )
    return out[:max_results]
