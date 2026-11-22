import json

from app.pipeline import check as check_mod
from app.pipeline.check import Verdict, check_claim
from app.pipeline.claims import chunk_lines, extract_claims
from app.pipeline.transcribe import TranscriptSegment
from app.search import SearchResult


def test_verdict_normalization():
    v = Verdict.model_validate({"verdict": "Mostly False", "confidence": 80, "reasoning": "x"})
    assert v.verdict == "mostly_false" and v.confidence == 0.8


def test_chunk_lines_splits_with_overlap():
    lines = [f"line {i} " + "x" * 100 for i in range(100)]
    chunks = chunk_lines(lines, max_chars=2000)
    assert len(chunks) > 1
    assert all(len(c) < 2600 for c in chunks)
    assert "line 99" in chunks[-1]


def test_extract_claims_dedupes(fake_llm):
    replies, calls = fake_llm
    replies.append(json.dumps({"claims": [
        {"text": "Die Inflation lag 2023 bei 5,9 %.", "speaker": "SPEAKER_00", "timestamp": 3.0,
         "quote": "Inflation 5,9 Prozent", "checkable": True, "category": "statistic"},
        {"text": "die inflation lag 2023 bei 5,9 %", "speaker": "SPEAKER_00", "timestamp": 9.0,
         "quote": "...", "checkable": True, "category": "statistic"},
        {"text": "Das ist eine Schande.", "speaker": "SPEAKER_01", "checkable": False, "category": "other"},
    ]}))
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
