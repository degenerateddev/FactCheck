from __future__ import annotations

import html
import io
import re
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
import trafilatura

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
SKIP_EXT = (".mp4", ".mp3", ".zip", ".jpg", ".png")
MAX_PDF_BYTES = 25_000_000
MAX_PDF_PAGES = 60
_A_RE = re.compile(r"<a\s[^>]*?href=[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
URL_RE = re.compile(r"https?://[^\s<>()\[\]{}\"'|]+")
# Link wrappers that hide the real target in a query parameter: (host, path) -> parameter
_REDIRECTS = {("l.facebook.com", "/l.php"): "u", ("lm.facebook.com", "/l.php"): "u",
              ("www.youtube.com", "/redirect"): "q", ("youtube.com", "/redirect"): "q",
              ("www.google.com", "/url"): "q", ("google.com", "/url"): "q"}
_GDOC_RE = re.compile(r"https://docs\.google\.com/(document|spreadsheets)/d/([\w-]+)")
_GDRIVE_RE = re.compile(r"https://drive\.google\.com/file/d/([\w-]+)")


def unwrap(url: str) -> str:
    """The real target of a redirect link (Facebook, YouTube, Google Docs links), else the url itself."""
    p = urlparse(url)
    param = _REDIRECTS.get((p.netloc, p.path))
    return (parse_qs(p.query).get(param) or [url])[0] if param else url


def _download_url(url: str) -> str:
    """Public Google Docs/Sheets/Drive files as a readable export instead of the JavaScript viewer."""
    if m := _GDOC_RE.match(url):
        if m[1] == "document":  # HTML keeps the document's hyperlinks
            return f"https://docs.google.com/document/d/{m[2]}/export?format=html"
        gid = re.search(r"[#&?]gid=(\d+)", url)
        # shortcut: one tab (the linked one, else the first) as CSV, cell hyperlinks lost; read all tabs if collections span several
        return f"https://docs.google.com/spreadsheets/d/{m[2]}/export?format=csv" + (f"&gid={gid[1]}" if gid else "")
    if m := _GDRIVE_RE.match(url):
        return f"https://drive.google.com/uc?export=download&id={m[1]}"
    return url


def _pdf(data: bytes) -> tuple[str, list[str]]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = reader.pages[:MAX_PDF_PAGES]
    text = "\n".join(p.extract_text() or "" for p in pages)
    links = []
    for page in pages:
        for annot in page.get("/Annots") or []:
            try:
                links.append(str(annot.get_object()["/A"]["/URI"]))
            except Exception:
                continue  # not a web link
    return text, links + URL_RE.findall(text)


def fetch_page(url: str, max_chars: int = 3000) -> tuple[str, list[tuple[str, str]]]:
    """Main text of a page, PDF, Google Doc or Sheet plus its links to other sites as (anchor text, url).
    ('', []) on any failure."""
    if url.lower().split("?")[0].endswith(SKIP_EXT):
        return "", []
    try:
        r = httpx.get(_download_url(url), headers={"User-Agent": UA}, timeout=20, follow_redirects=True)
        ctype = r.headers.get("content-type", "")
        if r.status_code != 200:
            return "", []
        if "pdf" in ctype or r.content[:5] == b"%PDF-":
            if len(r.content) > MAX_PDF_BYTES:
                return "", []
            text, found = _pdf(r.content)
            pairs = [("", u) for u in found]
        elif "csv" in ctype or "text/plain" in ctype:
            text, pairs = r.text, [("", u) for u in URL_RE.findall(r.text)]
        elif "html" in ctype:
            text = trafilatura.extract(r.text, include_comments=False, include_tables=False) or ""
            pairs = [(" ".join(html.unescape(_TAG_RE.sub("", label)).split())[:120], urljoin(str(r.url), html.unescape(href)))
                     for href, label in _A_RE.findall(r.text)]
        else:
            return "", []
    except Exception:
        return "", []
    host = urlparse(str(r.url)).netloc
    links: dict[str, str] = {}
    for label, link in pairs:
        link = unwrap(link.rstrip(".,;:!?…"))
        if link.startswith("http") and urlparse(link).netloc != host:
            links.setdefault(link, label)
    return text[:max_chars], [(label, link) for link, label in links.items()]


def fetch_text(url: str, max_chars: int = 3000) -> str:
    """Download a page or PDF and extract its main text. Returns '' on any failure."""
    return fetch_page(url, max_chars)[0]
