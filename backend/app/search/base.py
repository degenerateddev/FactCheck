from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class SearchResult:
    url: str
    title: str = ""
    snippet: str = ""
    content: str = ""  # full extracted page text (filled by fetch step)
    kind: str = "web"  # web | factcheck
    publisher: str = ""
    rating: str = ""  # for existing fact-checks (textualRating)
    extra: dict = field(default_factory=dict)


class SearchProvider(ABC):
    name = "base"

    @abstractmethod
    def search(self, query: str, *, max_results: int = 5, language: str | None = None) -> list[SearchResult]: ...
