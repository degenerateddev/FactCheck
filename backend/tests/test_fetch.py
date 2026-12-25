import io

import httpx
import respx
from pypdf import PdfWriter
from pypdf.annotations import Link

from app.search.fetch import fetch_page

SHEET = "https://docs.google.com/spreadsheets/d/abc123/edit#gid=7"
DOC = "https://docs.google.com/document/d/doc9/edit?usp=sharing"


@respx.mock
def test_google_sheet_is_read_as_csv_export():
    respx.get("https://docs.google.com/spreadsheets/d/abc123/export?format=csv&gid=7").respond(
        200, text="Claim,Source\nX,https://who.int/report.\n", headers={"content-type": "text/csv"})
    text, links = fetch_page(SHEET)
    assert "Claim,Source" in text and links == [("", "https://who.int/report")]


@respx.mock
def test_google_doc_links_are_unwrapped():
    page = ('<html><body><p>Our sources for this video are listed below in full.</p>'
            '<a href="https://www.google.com/url?q=https://rki.de/s.html&amp;sa=D">RKI study</a></body></html>')
    respx.get("https://docs.google.com/document/d/doc9/export?format=html").respond(
        200, text=page, headers={"content-type": "text/html"})
    assert fetch_page(DOC)[1] == [("RKI study", "https://rki.de/s.html")]


@respx.mock
def test_pdf_link_annotations_are_found():
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.add_annotation(0, Link(rect=(10, 10, 50, 50), url="https://journal.org/paper"))
    buf = io.BytesIO()
    w.write(buf)
    respx.get("https://site.org/refs.pdf").respond(200, content=buf.getvalue(), headers={"content-type": "application/pdf"})
    assert fetch_page("https://site.org/refs.pdf")[1] == [("", "https://journal.org/paper")]


@respx.mock
def test_failure_returns_nothing():
    respx.get("https://site.org/x").mock(side_effect=httpx.ConnectError("down"))
    assert fetch_page("https://site.org/x") == ("", [])
