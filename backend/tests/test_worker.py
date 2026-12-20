import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import worker as worker_mod
from app.db import session
from app.main import app
from app.models import Claim, Job, Segment
from app.pipeline.claims import ExtractedClaim, extract_claims
from app.pipeline.download import DownloadResult, save_result
from app.pipeline.transcribe import Transcript, TranscriptSegment


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    """Stub the three pipeline steps; `fail` names a step that should raise."""
    calls = {"download": 0, "transcribe": 0, "extract": 0}
    state = {"fail": None}

    def download(url, platform, out_dir, cfg, on_progress=None):
        calls["download"] += 1
        if state["fail"] == "download":
            raise RuntimeError("download boom")
        out_dir.mkdir(parents=True, exist_ok=True)
        wav = out_dir / "audio.wav"
        wav.write_bytes(b"RIFF")
        return DownloadResult(str(wav), "Title", "Uploader", "Desc", 12.0)

    def transcribe(audio_path, cfg, on_progress=None, cache_dir=None):
        calls["transcribe"] += 1
        state["whisper"] = cfg["transcription"]["model"]
        if state["fail"] == "transcribe":
            raise RuntimeError("cuda out of memory")
        return Transcript("de", [TranscriptSegment(0.0, 2.0, "Hallo Welt", "SPEAKER_00")])

    def extract(segments, model_spec, **kw):
        calls["extract"] += 1
        if state["fail"] == "extract":
            raise RuntimeError("LLM down")
        return [ExtractedClaim(text="Claim", context="Why", speaker="SPEAKER_00", timestamp=0.0)]

    monkeypatch.setattr(worker_mod, "download", download)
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


@pytest.mark.parametrize("step,redone", [
    ("download", {"download": 2, "transcribe": 2, "extract": 2}),
    ("transcribe", {"download": 1, "transcribe": 2, "extract": 2}),
    ("extract", {"download": 1, "transcribe": 1, "extract": 2}),
])
def test_redo_step(pipeline, monkeypatch, step, redone):
    calls, state = pipeline
    monkeypatch.setattr(worker_mod.worker, "submit_job", worker_mod.run_job)
    jid = _new_job()
    worker_mod.run_job(jid)
    out_dir = Path(_job(jid).audio_path).parent
    files = ["meta.json", "whisper.json", "aligned.json", "claims_partial.json"]
    for f in files:
        (out_dir / f).write_text("{}")

    body = {"step": step, "transcription_model": "small", "extraction_model": "fake/other"}
    client = TestClient(app)
    assert client.post(f"/api/jobs/{jid}/redo", json=body).status_code == 200
    assert calls == redone
    kept = {"download": 0, "transcribe": 1, "extract": 3}[step]
    assert [f for f in files if (out_dir / f).exists()] == files[:kept]
    job = _job(jid)
    assert job.status == "done" and job.extraction_model == "fake/other"
    assert state["whisper"] == ("large-v3-turbo" if step == "extract" else "small")


def test_failed_redownload_keeps_old_results(pipeline, monkeypatch):
    calls, state = pipeline
    monkeypatch.setattr(worker_mod.worker, "submit_job", worker_mod.run_job)
    client = TestClient(app)
    jid = _new_job()
    worker_mod.run_job(jid)

    state["fail"] = "download"  # e.g. the video was deleted
    client.post(f"/api/jobs/{jid}/redo", json={"step": "download"})
    data = client.get(f"/api/jobs/{jid}").json()
    assert data["job"]["status"] == "error" and data["segments"] and data["claims"]
    assert client.post(f"/api/jobs/{jid}/redo", json={"step": "extract"}).status_code == 200
    assert _job(jid).status == "done" and calls["download"] == 2


def test_post_job_reads_images_instead_of_transcribing(pipeline, monkeypatch, fake_llm):
    calls, state = pipeline
    replies, llm_calls = fake_llm

    def download(url, platform, out_dir, cfg, on_progress=None):
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "image_01.png").write_bytes(b"png")
        return save_result(out_dir, DownloadResult(None, "T", "Author", None, None, text="Line one\n\nLine two",
                                                   images=[str(out_dir / "image_01.png")]))

    monkeypatch.setattr(worker_mod, "download", download)
    monkeypatch.setattr(worker_mod.worker, "submit_job", worker_mod.run_job)
    replies.append("<think>hm</think>90 % of statistics")
    jid = _new_job()
    worker_mod.run_job(jid)
    job = _job(jid)
    assert (job.status, job.error, job.audio_path, calls["transcribe"]) == ("done", None, None, 0)
    with session() as s:
        segs = s.exec(select(Segment).where(Segment.job_id == jid).order_by(Segment.start)).all()
    assert [(x.speaker, x.text) for x in segs] == [("POST", "Line one"), ("POST", "Line two"), ("IMAGE 1", "90 % of statistics")]
    assert llm_calls[0][0]["content"][1]["image_url"]["url"] == "data:image/png;base64,cG5n"

    # A model that can't read the image leaves a warning, and the text is still used
    replies.append("")
    assert TestClient(app).post(f"/api/jobs/{jid}/redo", json={"step": "transcribe"}).status_code == 200
    assert _job(jid).status == "done" and "Image 1 could not be read" in _job(jid).error


def test_redo_rejects_bad_requests():
    client = TestClient(app)
    jid = _new_job()
    url = f"/api/jobs/{jid}/redo"
    assert client.post(url, json={"step": "download"}).status_code == 409  # still queued
    worker_mod._update(Job, jid, status="error")
    assert client.post(url, json={"step": "transcribe"}).status_code == 400  # no audio
    assert client.post(url, json={"step": "extract"}).status_code == 400  # no transcript
    for model in ("nope", "../x", "a/b/c"):
        assert client.post(url, json={"step": "download", "transcription_model": model}).status_code == 422


def test_extraction_resumes_at_failed_chunk(fake_llm, tmp_path):
    replies, calls = fake_llm
    segs = [TranscriptSegment(float(i), float(i) + 1, f"Satz {i} " + "x" * 400, "S") for i in range(40)]
    cache = tmp_path / "claims_partial.json"
    ok = json.dumps({"claims": [{"text": "A claim"}]})

    reviewed = json.dumps({"reviews": []})
    replies.extend([ok, reviewed])  # chunk 1 succeeds, chunk 2 has no reply -> IndexError
    with pytest.raises(IndexError):
        extract_claims(segs, "fake/model", cache_file=cache)
    assert len(json.loads(cache.read_text(encoding="utf-8"))) == 2

    n_before = len(calls)
    replies.extend([ok, reviewed] * 10)
    extract_claims(segs, "fake/model", cache_file=cache)
    first_retry_msg = calls[n_before][1]["content"]
    assert "part 2/" in first_retry_msg  # chunk 1 came from the checkpoint
