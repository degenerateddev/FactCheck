from __future__ import annotations

import httpx

from .base import SearchProvider, SearchResult


class TavilySearch(SearchProvider):
    """Tavily search API (free tier: ~1,000 credits/month). Returns LLM-friendly snippets."""

    name = "tavily"

    def __init__(self, api_key: str):
        self.api_key = api_key

    def search(self, query, *, max_results=5, language=None):
        r = httpx.post(
            "https://api.tavily.com/search",
            json={"query": query, "max_results": max_results, "search_depth": "basic"},
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=30,
        )
        r.raise_for_status()
        return [
            SearchResult(url=x["url"], title=x.get("title", ""), snippet=x.get("content", ""))
            for x in r.json().get("results", [])
            if x.get("url")
        ]
