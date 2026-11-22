import json
from pathlib import Path

import pytest
from sqlmodel import select

from app import worker as worker_mod
from app.db import session
from app.models import Claim, Job, Segment
from app.pipeline.claims import ExtractedClaim, extract_claims
from app.pipeline.download import DownloadResult
from app.pipeline.transcribe import Transcript, TranscriptSegment


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    """Stub the three pipeline steps; `fail` names a step that should raise."""
    calls = {"download": 0, "transcribe": 0, "extract": 0}
    state = {"fail": None}

    def download(url, out_dir, cfg, on_progress=None):
        calls["download"] += 1
        if state["fail"] == "download":
            raise RuntimeError("download boom")
        out_dir.mkdir(parents=True, exist_ok=True)
        wav = out_dir / "audio.wav"
        wav.write_bytes(b"RIFF")
        return DownloadResult(str(wav), "Title", "Uploader", "Desc", 12.0)

    def transcribe(audio_path, cfg, on_progress=None, cache_dir=None):
        calls["transcribe"] += 1
        if state["fail"] == "transcribe":
            raise RuntimeError("cuda out of memory")
        return Transcript("de", [TranscriptSegment(0.0, 2.0, "Hallo Welt", "SPEAKER_00")])

    def extract(segments, model_spec, **kw):
        calls["extract"] += 1
        if state["fail"] == "extract":
            raise RuntimeError("LLM down")
        return [ExtractedClaim(text="Claim", speaker="SPEAKER_00", timestamp=0.0)]

    monkeypatch.setattr(worker_mod, "download_audio", download)
    monkeypatch.setattr(worker_mod, "transcribe", transcribe)
    monkeypatch.setattr(worker_mod, "extract_claims", extract)
    monkeypatch.setattr(worker_mod, "_free_llm_vram", lambda: None)
    return calls, state


def _new_job() -> int:
    with session() as s:
        job = Job(url="https://youtu.be/x", platform="youtube")
        s.add(job)
        s.commit()
        s.refresh(job)
        return job.id


def _job(job_id) -> Job:
    with session() as s:
        return s.get(Job, job_id)


def test_failed_extraction_keeps_audio_and_transcript(pipeline):
    calls, state = pipeline
    jid = _new_job()

    state["fail"] = "extract"
    worker_mod.run_job(jid)
    job = _job(jid)
    assert job.status == "error" and job.step == "transcribe"
    assert job.title == "Title" and Path(job.audio_path).is_file()
    with session() as s:
        assert len(s.exec(select(Segment).where(Segment.job_id == jid)).all()) == 1

    state["fail"] = None
    worker_mod.run_job(jid)
    job = _job(jid)
    assert job.status == "done" and job.step == "extract"
    assert calls == {"download": 1, "transcribe": 1, "extract": 2}
    with session() as s:
        assert len(s.exec(select(Claim).where(Claim.job_id == jid)).all()) == 1


def test_failed_transcription_keeps_download(pipeline):
    calls, state = pipeline
    jid = _new_job()
    state["fail"] = "transcribe"
    worker_mod.run_job(jid)
    assert _job(jid).step == "download"

    state["fail"] = None
    worker_mod.run_job(jid)
    assert _job(jid).status == "done"
    assert calls == {"download": 1, "transcribe": 2, "extract": 1}


def test_missing_audio_restarts_download(pipeline):
    calls, state = pipeline
    jid = _new_job()
    state["fail"] = "extract"
    worker_mod.run_job(jid)
    Path(_job(jid).audio_path).unlink()

    state["fail"] = None
    worker_mod.run_job(jid)
    assert _job(jid).status == "done" and calls["download"] == 2


def test_extraction_resumes_at_failed_chunk(fake_llm, tmp_path):
    replies, calls = fake_llm
    segs = [TranscriptSegment(float(i), float(i) + 1, f"Satz {i} " + "x" * 400, "S") for i in range(40)]
    cache = tmp_path / "claims_partial.json"
    ok = json.dumps({"claims": [{"text": "A claim"}]})

    replies.append(ok)  # chunk 1 succeeds, chunk 2 has no reply -> IndexError
    with pytest.raises(IndexError):
        extract_claims(segs, "fake/model", cache_file=cache)
    assert len(json.loads(cache.read_text(encoding="utf-8"))) == 1

    n_before = len(calls)
    replies.extend([ok] * 10)
    extract_claims(segs, "fake/model", cache_file=cache)
    first_retry_msg = calls[n_before][1]["content"]
    assert "part 2/" in first_retry_msg  # chunk 1 came from the checkpoint
