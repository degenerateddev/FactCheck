from __future__ import annotations

import httpx
import trafilatura

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
SKIP_EXT = (".pdf", ".mp4", ".mp3", ".zip", ".jpg", ".png")


def fetch_text(url: str, max_chars: int = 3000) -> str:
    """Download a page and extract its main text. Returns '' on any failure."""
    if url.lower().split("?")[0].endswith(SKIP_EXT):
        return ""
    try:
        r = httpx.get(url, headers={"User-Agent": UA}, timeout=12, follow_redirects=True)
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            return ""
        text = trafilatura.extract(r.text, include_comments=False, include_tables=False) or ""
    except Exception:
        return ""
    return text[:max_chars]
