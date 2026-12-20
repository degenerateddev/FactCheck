"""Source credibility: domain reputation tiers + near-duplicate clustering.

Tiers:
  high    - established fact-checkers, wire services, public broadcasters, official statistics, academia
  low     - state propaganda outlets and documented disinformation networks
  unknown - everything else (judged on content)

The built-in lists are deliberately conservative (only well-documented cases). Extend or override them
in config.yaml under `search.source_overrides: {domain: high|low|unknown}`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from courlan import extract_domain

from ..config import get_config

# Each entry: domain suffix -> short reason shown to the model.
LOW: dict[str, str] = {
    # Russian state media / state-controlled
    "rt.com": "Russian state media (RT)",
    "rtde.me": "RT DE mirror", "rtde.tech": "RT DE mirror", "rtde.site": "RT DE mirror",
    "rtde.live": "RT DE mirror", "rtde.xyz": "RT DE mirror", "rtde.world": "RT DE mirror",
    "rtde.team": "RT DE mirror", "test.rtde.tech": "RT DE mirror",
    "sputniknews.com": "Russian state media (Sputnik)", "sputnikglobe.com": "Russian state media (Sputnik)",
    "sputniknews.ru": "Russian state media (Sputnik)", "snanews.de": "Russian state media (SNA/Sputnik)",
    "sputnik.by": "Russian state media (Sputnik)", "sputnik.kz": "Russian state media (Sputnik)",
    "tass.com": "Russian state news agency (TASS)", "tass.ru": "Russian state news agency (TASS)",
    "ria.ru": "Russian state news agency (RIA)", "rg.ru": "Russian government newspaper",
    "iz.ru": "Kremlin-aligned media (Izvestia)", "1tv.ru": "Russian state TV", "vesti.ru": "Russian state TV",
    "pravda.ru": "pro-Kremlin outlet", "tsargrad.tv": "pro-Kremlin outlet",
    # Documented disinformation networks / outlets (EUvsDisinfo, VIGINUM, US State Dept GEC)
    "news-pravda.com": "Pravda/'Portal Kombat' disinformation network",
    "pravda-en.com": "Pravda/'Portal Kombat' disinformation network",
    "pravda-de.com": "Pravda/'Portal Kombat' disinformation network",
    "pravda-fr.com": "Pravda/'Portal Kombat' disinformation network",
    "pravda-es.com": "Pravda/'Portal Kombat' disinformation network",
    "pravda-pl.com": "Pravda/'Portal Kombat' disinformation network",
    "southfront.org": "documented disinformation outlet (SouthFront)",
    "southfront.press": "documented disinformation outlet (SouthFront)",
    "news-front.info": "documented disinformation outlet (NewsFront)",
    "news-front.su": "documented disinformation outlet (NewsFront)",
    "strategic-culture.org": "Russian intelligence-linked outlet (Strategic Culture)",
    "strategic-culture.su": "Russian intelligence-linked outlet (Strategic Culture)",
    "journal-neo.org": "Russian intelligence-linked outlet (New Eastern Outlook)",
    "journal-neo.su": "Russian intelligence-linked outlet (New Eastern Outlook)",
    "globalresearch.ca": "documented disinformation outlet (Global Research)",
    "katehon.com": "documented disinformation outlet (Katehon)",
    "geopolitika.ru": "documented disinformation outlet",
    "oriental-review.org": "documented disinformation outlet",
    "infobrics.org": "documented disinformation outlet",
    "anti-spiegel.ru": "documented pro-Kremlin disinformation blog",
    "fondsk.ru": "documented disinformation outlet",
    "theduran.com": "pro-Kremlin outlet",
    # Other state propaganda
    "globaltimes.cn": "Chinese state media (Global Times)", "cgtn.com": "Chinese state media (CGTN)",
    "presstv.ir": "Iranian state media (PressTV)", "presstv.com": "Iranian state media (PressTV)",
}

# Pattern-based low tier for networks that rotate domains.
LOW_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"(^|\.)pravda-[a-z]{2}\.com$"), "Pravda/'Portal Kombat' disinformation network"),
    (re.compile(r"(^|\.)rtde\.[a-z]+$"), "RT DE mirror"),
    (re.compile(r"(^|\.)sputnik[a-z-]*\.[a-z.]+$"), "Russian state media (Sputnik)"),
]

HIGH: dict[str, str] = {
    # Fact-checkers (IFCN signatories and similar)
    "correctiv.org": "fact-checker", "faktenfinder.tagesschau.de": "fact-checker",
    "mimikama.org": "fact-checker", "dpa-factchecking.com": "fact-checker",
    "factcheck.afp.com": "fact-checker", "faktencheck.afp.com": "fact-checker",
    "snopes.com": "fact-checker", "politifact.com": "fact-checker", "factcheck.org": "fact-checker",
    "fullfact.org": "fact-checker", "leadstories.com": "fact-checker", "euvsdisinfo.eu": "disinformation research",
    "stopfake.org": "fact-checker", "maldita.es": "fact-checker", "newtral.es": "fact-checker",
    "bellingcat.com": "open-source investigations", "dfrlab.org": "disinformation research",
    "newsguardtech.com": "disinformation research",
    # Wire services / public broadcasters / newspapers of record
    "reuters.com": "wire service", "apnews.com": "wire service", "afp.com": "wire service", "dpa.com": "wire service",
    "tagesschau.de": "public broadcaster", "ard.de": "public broadcaster", "zdf.de": "public broadcaster",
    "zdfheute.de": "public broadcaster", "deutschlandfunk.de": "public broadcaster", "br.de": "public broadcaster",
    "ndr.de": "public broadcaster", "wdr.de": "public broadcaster", "swr.de": "public broadcaster",
    "mdr.de": "public broadcaster", "dw.com": "public broadcaster", "orf.at": "public broadcaster",
    "srf.ch": "public broadcaster", "bbc.com": "public broadcaster", "bbc.co.uk": "public broadcaster",
    "npr.org": "public broadcaster", "pbs.org": "public broadcaster",
    "spiegel.de": "major newspaper", "zeit.de": "major newspaper", "faz.net": "major newspaper",
    "sueddeutsche.de": "major newspaper", "nytimes.com": "major newspaper", "washingtonpost.com": "major newspaper",
    "theguardian.com": "major newspaper", "ft.com": "major newspaper", "economist.com": "major newspaper",
    # Official statistics / international organisations / science
    "destatis.de": "official statistics", "bundesbank.de": "central bank", "ecb.europa.eu": "central bank",
    "eurostat.ec.europa.eu": "official statistics", "europa.eu": "EU institution", "un.org": "UN",
    "who.int": "WHO", "imf.org": "IMF", "worldbank.org": "World Bank", "oecd.org": "OECD",
    "bundesregierung.de": "German government", "bundestag.de": "German parliament",
    "rki.de": "public health institute", "pei.de": "public health institute",
    "nature.com": "peer-reviewed journal", "science.org": "peer-reviewed journal",
    "thelancet.com": "peer-reviewed journal", "nejm.org": "peer-reviewed journal",
    "ncbi.nlm.nih.gov": "biomedical literature", "pubmed.ncbi.nlm.nih.gov": "biomedical literature",
    "wikipedia.org": "encyclopedia (check its sources)",
}

HIGH_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"(^|\.)(gov|gov\.uk|gv\.at|admin\.ch|bund\.de)$"), "official government source"),
    (re.compile(r"(^|\.)(edu|ac\.uk)$"), "academic institution"),
]

TIER_ORDER = {"high": 0, "unknown": 1, "low": 2}


@dataclass
class Rating:
    tier: str  # high | unknown | low
    reason: str = ""
    domain: str = ""


def domain_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


# Platforms where every subdomain is a publication of its own.
# shortcut: common hosts only, add more here when unrelated sites show up merged into one.
SHARED_HOSTS = {"substack.com", "blogspot.com", "wordpress.com", "github.io", "medium.com", "tumblr.com"}


def publication_of(url: str) -> str:
    """The site behind a URL without language/mobile/section subdomains: de.wikipedia.org -> wikipedia.org."""
    host = domain_of(url)
    site = (extract_domain(url) or host).removeprefix("www.")
    return host if site in SHARED_HOSTS else site


def _suffix_lookup(host: str, table: dict[str, str]) -> str | None:
    parts = host.split(".")
    for i in range(len(parts) - 1):
        cand = ".".join(parts[i:])
        if cand in table:
            return table[cand]
    return None


def _user_rules() -> dict[str, dict]:
    try:
        from ..settings_store import user_rules
        return user_rules()
    except Exception:  # DB unavailable (e.g. isolated unit use) -> built-ins only
        return {}


def rate(url: str, kind: str = "web") -> Rating:
    host = domain_of(url)
    # 1. The user's list from the web UI (most specific match wins via suffix walk from the full host).
    rules = _user_rules()
    parts = host.split(".")
    for i in range(len(parts) - 1):
        rule = rules.get(".".join(parts[i:]))
        if rule and rule["tier"] in TIER_ORDER:
            return Rating(rule["tier"], rule["reason"] or "on your source list", host)
    # 2. config.yaml overrides.
    overrides = {k.lower().removeprefix("www."): str(v).lower()
                 for k, v in (get_config()["search"].get("source_overrides") or {}).items()}
    o = _suffix_lookup(host, overrides)
    if o in TIER_ORDER:
        return Rating(o, "configured in config.yaml", host)
    if kind == "factcheck":
        return Rating("high", "published fact-check", host)
    if r := _suffix_lookup(host, LOW):
        return Rating("low", r, host)
    for pat, r in LOW_PATTERNS:
        if pat.search(host):
            return Rating("low", r, host)
    if r := _suffix_lookup(host, HIGH):
        return Rating("high", r, host)
    for pat, r in HIGH_PATTERNS:
        if pat.search(host):
            return Rating("high", r, host)
    return Rating("unknown", "", host)


def builtin_rules() -> list[dict]:
    rows = [{"domain": d, "tier": "low", "reason": r} for d, r in LOW.items()]
    rows += [{"domain": p.pattern, "tier": "low", "reason": r, "pattern": True} for p, r in LOW_PATTERNS]
    rows += [{"domain": d, "tier": "high", "reason": r} for d, r in HIGH.items()]
    rows += [{"domain": p.pattern, "tier": "high", "reason": r, "pattern": True} for p, r in HIGH_PATTERNS]
    return rows


# ---- near-duplicate clustering ---------------------------------------------------------------

_WORD = re.compile(r"\w+", re.UNICODE)


def _shingles(text: str, n: int = 5) -> set[int]:
    words = _WORD.findall(text.lower())
    if len(words) < n:
        return {hash(" ".join(words))} if words else set()
    return {hash(" ".join(words[i:i + n])) for i in range(len(words) - n + 1)}


def cluster_duplicates(texts: list[str], threshold: float = 0.35, min_words: int = 12) -> list[int]:
    """Return a cluster id per text; texts that share a large fraction of 5-word shingles are one story.

    Uses containment (overlap / smaller set) so a short snippet that is part of a longer copy still matches.
    Very short texts (titles only) are never merged.
    """
    sh = [_shingles(t) if len(_WORD.findall(t)) >= min_words else set() for t in texts]
    parent = list(range(len(texts)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = sh[i], sh[j]
            if a and b and len(a & b) / min(len(a), len(b)) >= threshold:
                parent[find(j)] = find(i)
    roots: dict[int, int] = {}
    return [roots.setdefault(find(i), len(roots)) for i in range(len(texts))]
