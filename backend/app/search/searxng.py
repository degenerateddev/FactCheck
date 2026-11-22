from __future__ import annotations

import httpx

from .base import SearchProvider, SearchResult


class SearxngSearch(SearchProvider):
    """Self-hosted SearXNG metasearch (docker compose up searxng). Free, no API key, no limits."""

    name = "searxng"

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def search(self, query, *, max_results=5, language=None):
        params = {"q": query, "format": "json", "safesearch": 0}
        if language:
            params["language"] = language
        r = httpx.get(f"{self.base_url}/search", params=params, timeout=20)
        r.raise_for_status()
        return [
            SearchResult(url=x["url"], title=x.get("title", ""), snippet=x.get("content", ""))
            for x in r.json().get("results", [])[:max_results]
            if x.get("url")
        ]
