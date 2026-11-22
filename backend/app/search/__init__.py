from __future__ import annotations

from ..config import get_config
from .base import SearchProvider, SearchResult
from .factcheck_api import search_factchecks
from .fetch import fetch_text
from .searxng import SearxngSearch
from .tavily import TavilySearch

__all__ = ["SearchProvider", "SearchResult", "fetch_text", "get_search_provider", "search_factchecks"]


def get_search_provider() -> SearchProvider | None:
    cfg = get_config()["search"]
    name = (cfg.get("provider") or "none").lower()
    if name == "searxng":
        return SearxngSearch(cfg["searxng_url"])
    if name == "tavily" and cfg.get("tavily_api_key"):
        return TavilySearch(cfg["tavily_api_key"])
    return None
