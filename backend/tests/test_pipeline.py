import json

import pytest

from app.pipeline import check as check_mod
from app.pipeline.check import Verdict, check_claim
from app.pipeline.claims import chunk_lines, extract_claims, format_lines
from app.pipeline.transcribe import TranscriptSegment
from app.search import SearchResult


def test_verdict_normalization():
    v = Verdict.model_validate({"verdict": "Mostly False", "confidence": 80, "reasoning": "x"})
    assert v.verdict == "mostly_false" and v.confidence == 0.8


def test_chunk_lines_shows_context_but_assigns_each_line_once():
    lines = [f"line {i} " + "x" * 100 for i in range(100)]
    chunks = chunk_lines(lines, max_chars=2000, context_chars=500)
    parts = [c.split("=== TRANSCRIPT PART ===\n")[1].split("\n\n=== CONTEXT AFTER")[0] for c in chunks]
    assert "\n".join(parts).split("\n") == lines
    assert all(len(c) < 3200 for c in chunks)
    assert "CONTEXT BEFORE" not in chunks[0] and "CONTEXT AFTER" not in chunks[-1]
    assert parts[0].split("\n")[-1] in chunks[1] and parts[1].split("\n")[0] in chunks[0]
    assert len(chunk_lines(["y" * 9000], max_chars=2000)) == 1  # an oversized line still gets a chunk


def test_review_rewrites_and_drops_claims(fake_llm):
    replies, calls = fake_llm
    replies.append(json.dumps({"claims": [
        {"text": "20 Prozent arbeiten.", "stance": "guess", "speaker": "SPEAKER_07"},
        {"text": "Es sind 9,5.", "context": "alt", "speaker": "A"},
        {"text": "Unreviewed", "speaker": "A"}]}))
    replies.append(json.dumps({"reviews": [
        {"id": 1, "action": "drop"},
        {"id": 2, "action": "rewrite", "text": "In Deutschland arbeiten 9,5 % der 70- bis 74-Jährigen.", "context": "neu"},
        {"id": 99, "action": "drop"}]}))
    claims = extract_claims([TranscriptSegment(0, 1, "20 Prozent. 9,5.", "A")], "fake/model")
    assert [(c.text, c.context, c.speaker) for c in claims] == [
        ("In Deutschland arbeiten 9,5 % der 70- bis 74-Jährigen.", "neu", "A"), ("Unreviewed", "", "A")]
    assert "20 Prozent. 9,5." in calls[1][1]["content"] and '"stance": "guess"' in calls[1][1]["content"]


def test_invented_speaker_labels_are_removed(fake_llm):
    replies, _ = fake_llm
    segs = [TranscriptSegment(0, 1, "Hallo")]
    assert format_lines(segs) == ["[t=0.0] UNKNOWN: Hallo"]
    replies += [json.dumps({"claims": [{"text": "X", "speaker": "SPEAKER_00"}]}), json.dumps({"reviews": []})]
    assert extract_claims(segs, "fake/model")[0].speaker is None


def test_check_sees_what_was_said(fake_llm, monkeypatch):
    replies, calls = fake_llm
    replies += [json.dumps({"queries": ["q"]}), json.dumps({"verdict": "false"})]
    monkeypatch.setattr(check_mod, "gather_evidence", lambda *a, **k: [SearchResult(url="https://a.b", title="t")])
    check_claim("X", "fake/model", said="Meaning: irony")
    assert all("Meaning: irony" in c[1]["content"] for c in calls)


def test_extract_claims_dedupes(fake_llm):
    replies, calls = fake_llm
    replies.append(json.dumps({"claims": [
        {"text": "Die Inflation lag 2023 bei 5,9 %.", "speaker": "SPEAKER_00", "timestamp": 3.0,
         "quote": "Inflation 5,9 Prozent", "checkable": True, "category": "statistic"},
        {"text": "die inflation lag 2023 bei 5,9 %", "speaker": "SPEAKER_00", "timestamp": 9.0,
         "quote": "...", "checkable": True, "category": "statistic"},
        {"text": "Das ist eine Schande.", "speaker": "SPEAKER_01", "checkable": False, "category": "other"},
    ]}))
    replies.append(json.dumps({"reviews": []}))
    segs = [TranscriptSegment(3.0, 6.0, "Die Inflation lag 2023 bei 5,9 Prozent.", "SPEAKER_00")]
    claims = extract_claims(segs, "fake/model", title="Test", description="Caption text")
    assert len(claims) == 2
    assert claims[1].checkable is False
    user_msg = calls[0][1]["content"]
    assert "CAPTION: Caption text" in user_msg and "[t=3.0] SPEAKER_00:" in user_msg


def test_check_claim_maps_citations(fake_llm, monkeypatch):
    replies, _ = fake_llm
    replies.append(json.dumps({"queries": ["inflation 2023 deutschland", "germany inflation 2023"]}))
    replies.append(json.dumps({"verdict": "true", "confidence": 0.9, "reasoning": "Laut [1] korrekt.",
                               "sources": [{"id": 1, "quote": "5,9 %"}, {"id": 99, "quote": "bogus"}]}))
    evidence = [SearchResult(url="https://destatis.de/x", title="Destatis", snippet="Inflation 2023: 5,9 %"),
                SearchResult(url="https://other.example/y", title="Other", snippet="...")]
    monkeypatch.setattr(check_mod, "gather_evidence", lambda *a, **k: evidence)
    res = check_claim("Die Inflation lag 2023 bei 5,9 %.", "fake/model")
    assert res["verdict"] == "true"
    cited = [s for s in res["sources"] if not s.get("uncited")]
    assert [s["url"] for s in cited] == ["https://destatis.de/x"]  # id 99 dropped
    assert any(s.get("uncited") for s in res["sources"])
    assert res["queries"] == ["inflation 2023 deutschland", "germany inflation 2023"]


def test_check_claim_without_evidence_is_unverifiable(fake_llm, monkeypatch):
    replies, calls = fake_llm
    replies.append(json.dumps({"queries": ["q"]}))
    monkeypatch.setattr(check_mod, "gather_evidence", lambda *a, **k: [])
    res = check_claim("Something", "fake/model")
    assert res["verdict"] == "unverifiable" and len(calls) == 1


def test_uncited_verdict_lowers_confidence(fake_llm, monkeypatch):
    replies, _ = fake_llm
    replies.append(json.dumps({"queries": ["q"]}))
    replies.append(json.dumps({"verdict": "false", "confidence": 0.95, "reasoning": "nope", "sources": []}))
    monkeypatch.setattr(check_mod, "gather_evidence", lambda *a, **k: [SearchResult(url="https://a.b", title="t")])
    res = check_claim("X", "fake/model")
    assert res["confidence"] <= 0.3


def test_diarization_warning_messages():
    from app.pipeline.transcribe import diarization_warning

    gated = diarization_warning(Exception("403 Client Error. Cannot access gated repo"), None)
    assert "accepted the terms" in gated and "huggingface.co/pyannote/speaker-diarization-community-1" in gated
    assert "token" in diarization_warning(Exception("401 Invalid credentials"), "x/y")
    assert diarization_warning(RuntimeError("boom"), "x/y").startswith("No speaker labels")


def test_claim_topics_normalized_and_fallback():
    from app.pipeline.claims import ExtractedClaim

    c = ExtractedClaim(text="x", topics=["Political", "culture war", "Conspiracy-Theory", "bogus", "politics"])
    assert c.topics == ["politics", "culture_war", "conspiracy"]
    assert ExtractedClaim(text="x", topics="economics, feminist").topics == ["economy", "feminism"]
    # no topics from the model -> derived from the claim type
    assert ExtractedClaim(text="x", category="health").topics == ["science"]
    assert ExtractedClaim(text="x", category="quote").topics == []


def _defend(fake_llm, monkeypatch, found, judge):
    from app.pipeline import defense as defense_mod

    replies, calls = fake_llm
    replies += [json.dumps({"queries": ["q"]}),
                json.dumps({"argument": "Gemeint war das Jahresmittel [2].", "sources": [{"id": 2, "quote": "Mittel 5,9"}]}),
                json.dumps(judge)]
    monkeypatch.setattr(defense_mod, "gather_evidence", lambda *a, **k: found)
    original = [{"url": "https://destatis.de/dez", "title": "Dezember", "quote": "Dezember 3,7 %", "kind": "web",
                 "credibility": "high", "text": "Seitentext: im Dezember 3,7 %, im Jahresmittel 5,9 %",
                 "copy_sources": [{"domain": "copy.example", "tier": "unknown"}]},
                {"url": "https://other.example", "title": "o", "quote": "", "kind": "web", "uncited": True}]
    res = defense_mod.defend("false", "Im Dezember waren es 3,7 % [1].", original, "Inflation lag bei 5,9 %",
                             "fake/model", said="Meaning: 2023")
    return res, calls


def test_defense_combines_evidence_and_rules(fake_llm, monkeypatch):
    found = [SearchResult(url="https://destatis.de/dez", title="dup of original"),  # already known: skipped
             SearchResult(url="https://destatis.de/jahr", title="Jahr", snippet="Jahresmittel 5,9 %",
                          extra={"tier": "high", "tier_reason": "official"}),
             SearchResult(url="https://blog.example", title="Blog", extra={"tier": "unknown"})]
    res, calls = _defend(fake_llm, monkeypatch, found, {
        "verdict": "mostly_true", "confidence": 0.8, "reasoning": "[1] misst Dezember, [2] das Jahr.",
        "sources": [{"id": 1}, {"id": 2}]})
    assert res["verdict"] == "mostly_true" and res["argument"].startswith("Gemeint")
    assert [(s["url"], s.get("uncited", False), s["quote"]) for s in res["sources"]] == [
        ("https://destatis.de/jahr", False, "Mittel 5,9"), ("https://blog.example", True, "")]
    judge_msg = calls[2][1]["content"]
    assert "[1] WEB | Dezember" in judge_msg and "[2] WEB | Jahr" in judge_msg and "https://other.example" not in judge_msg
    assert 'CITED BY THE FACT-CHECK: "Dezember 3,7 %"' in judge_msg and "im Jahresmittel 5,9 %" in judge_msg
    assert "ALSO PUBLISHED BY 1 OTHER SITE(S): copy.example" in judge_msg
    assert "Gemeint war das Jahresmittel" in judge_msg and "ORIGINAL FACT-CHECK: False" in judge_msg
    assert all("Meaning: 2023" in c[1]["content"] for c in calls)


def test_defense_cannot_win_on_propaganda(fake_llm, monkeypatch):
    found = [SearchResult(url="https://rt.com/x", title="RT", extra={"tier": "low", "tier_reason": "state media"})]
    res, _ = _defend(fake_llm, monkeypatch, found, {"verdict": "true", "confidence": 0.9, "reasoning": "[2]",
                                                    "sources": [{"id": 2}]})
    assert res["verdict"] == "unverifiable"


def test_check_saves_source_text_for_the_judge(fake_llm, monkeypatch):
    replies, _ = fake_llm
    replies += [json.dumps({"queries": ["q"]}), json.dumps({"verdict": "false", "sources": [{"id": 1}]})]
    ev = [SearchResult(url="https://a.b", title="t", snippet="snip", content="full page"),
          SearchResult(url="https://c.d", title="u", snippet="only snippet")]
    monkeypatch.setattr(check_mod, "gather_evidence", lambda *a, **k: ev)
    assert [s["text"] for s in check_claim("X", "fake/model")["sources"]] == ["full page", "only snippet"]


def test_judge_reads_uncited_original_sources_and_current_ratings(fake_llm, monkeypatch):
    from app import settings_store

    settings_store.upsert_rule("flagged.example", "low", "flagged later")
    try:
        original = [{"url": "https://flagged.example/a", "title": "A", "quote": "q", "kind": "web", "credibility": "unknown",
                     "text": "text A"},
                    {"url": "https://missed.example/b", "title": "B", "quote": "", "kind": "web", "uncited": True,
                     "text": "overlooked text"}]
        from app.pipeline.defense import _original_evidence
        from app.pipeline.check import format_evidence
        out = format_evidence(_original_evidence(original))
    finally:
        settings_store.delete_rule("flagged.example")
    assert "SOURCE RELIABILITY: LOW" in out.split("[2]")[0]  # re-rated with the current list
    assert "not cited by it" in out and "overlooked text" in out


def test_find_links_unwraps_redirects_and_trims():
    from app.pipeline.linked import find_links
    text = ("Quellen: https://rki.de/studie.html, (https://example.org/a) "
            "https://l.facebook.com/l.php?u=https%3A%2F%2Fwho.int%2Fx&h=1 https://rki.de/studie.html")
    assert find_links(None, text) == ["https://rki.de/studie.html", "https://example.org/a", "https://who.int/x"]


def test_linked_sources_follow_collections_and_are_assessed(fake_llm, monkeypatch):
    from app.pipeline import linked
    pages = {
        "https://linktr.ee/x": ("My sources", [("Study on X", "https://journal.org/x"), ("Shop", "https://shop.com")]),
        "https://journal.org/x": ("The study found no effect of X.", []),
        "https://dead.example": ("", []),
    }
    fetched = []
    monkeypatch.setattr(linked, "fetch_page", lambda url, n: fetched.append(url) or pages[url])
    linked._page.cache_clear()
    linked.source_links.cache_clear()
    replies, calls = fake_llm
    replies.append(json.dumps({"queries": ["q"]}))
    # source classifier: the shop and Patreon links are not sources; a URL not in the text is ignored
    replies.append(json.dumps({"urls": ["https://linktr.ee/x", "https://dead.example", "https://invented.example"]}))
    # picks: one real collection entry, one invented URL that must not be fetched
    replies.append(json.dumps({"urls": ["https://journal.org/x", "https://made-up.example"]}))
    replies.append(json.dumps({"verdict": "false", "confidence": 0.8, "reasoning": "The cited study says the opposite.",
                               "sources": [{"id": 1, "quote": "no effect"}],
                               "author_sources": [{"id": 1, "supports": "no", "note": "It found no effect."}]}))
    monkeypatch.setattr(check_mod, "gather_evidence", lambda *a, **k: [SearchResult(url="https://a.b", title="t")])
    text = ("X causes Y, see the study.\nQuellen: https://linktr.ee/x https://dead.example\n"
            "Merch: https://shop.example/store  Unterstütze mich: https://patreon.com/me")
    res = check_claim("X causes Y.", "fake/model", post_text=text)
    assert "Quellen:" in calls[1][1]["content"] and "https://shop.example/store" in calls[1][1]["content"]
    assert set(fetched) == {"https://linktr.ee/x", "https://dead.example", "https://journal.org/x"}
    assert "LISTED IN A SOURCE COLLECTION THE POST/VIDEO LINKED (https://linktr.ee/x)" in calls[3][1]["content"]
    assert "author_sources" in calls[3][1]["content"]
    assert "https://journal.org/x: does NOT say what is claimed. It found no effect." in res["reasoning"]
    assert "https://dead.example: could not be read" in res["reasoning"]
    src = {s["url"]: s for s in res["sources"]}
    assert src["https://journal.org/x"]["author_support"] == "no" and "made-up.example" not in str(src)
    assert "author_support" not in src["https://a.b"]


def test_check_without_links_makes_no_extra_call(fake_llm, monkeypatch):
    replies, calls = fake_llm
    replies.append(json.dumps({"queries": ["q"]}))
    replies.append(json.dumps({"verdict": "true", "confidence": 0.5, "reasoning": "ok", "sources": [{"id": 1}]}))
    monkeypatch.setattr(check_mod, "gather_evidence", lambda *a, **k: [SearchResult(url="https://a.b", title="t")])
    res = check_claim("X", "fake/model")
    assert len(calls) == 2 and "linked in the post" not in res["reasoning"]


def test_post_without_source_links_skips_reading(fake_llm, monkeypatch):
    from app.pipeline import linked
    linked.source_links.cache_clear()
    monkeypatch.setattr(linked, "fetch_page", lambda *a: pytest.fail("non-source link fetched"))
    replies, calls = fake_llm
    replies += [json.dumps({"queries": ["q"]}), json.dumps({"urls": []}),
                json.dumps({"verdict": "true", "confidence": 0.5, "reasoning": "ok", "sources": [{"id": 1}]})]
    monkeypatch.setattr(check_mod, "gather_evidence", lambda *a, **k: [SearchResult(url="https://a.b", title="t")])
    res = check_claim("X", "fake/model", post_text="Abonniere! Shop: https://shop.example")
    assert len(calls) == 3 and "linked in the post" not in res["reasoning"]
