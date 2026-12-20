from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import get_config
from app.db import session
from app.models import Claim, Job


@pytest.fixture
def client(monkeypatch):
    submitted = {"jobs": [], "checks": []}
    monkeypatch.setattr(main.worker, "start", lambda: None)
    monkeypatch.setattr(main.worker, "submit_job", lambda jid: submitted["jobs"].append(jid))
    monkeypatch.setattr(main.worker, "submit_check", lambda cid: submitted["checks"].append(cid))
    monkeypatch.setattr(main.worker, "submit_defense", lambda cid: submitted.setdefault("defenses", []).append(cid))
    with TestClient(main.app) as c:
        c.submitted = submitted
        yield c


def test_create_job_and_reject_bad_url(client):
    r = client.post("/api/jobs", json={"url": "https://www.tiktok.com/@a/video/1"})
    assert r.status_code == 200 and r.json()["platform"] == "tiktok"
    assert client.submitted["jobs"] == [r.json()["id"]]
    assert client.post("/api/jobs", json={"url": "https://example.com"}).status_code == 400
    assert any(j["id"] == r.json()["id"] for j in client.get("/api/jobs").json())


def test_check_flow_and_provider_validation(client):
    with session() as s:
        job = Job(url="https://youtu.be/x", platform="youtube", status="done")
        s.add(job)
        s.commit()
        s.refresh(job)
        claim = Claim(job_id=job.id, text="Claim", speaker="SPEAKER_00")
        s.add(claim)
        s.commit()
        s.refresh(claim)

    r = client.post(f"/api/claims/{claim.id}/check", json={"model": "fake/model"})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert client.post(f"/api/claims/{claim.id}/check", json={"model": "nokey/m"}).status_code == 400
    assert client.post(f"/api/claims/{claim.id}/check", json={"model": "bogus/m"}).status_code == 400

    detail = client.get(f"/api/jobs/{job.id}").json()
    assert detail["claims"][0]["checks"][0]["model"] == "fake/model"

    assert client.patch(f"/api/claims/{claim.id}", json={"hidden": True}).json()["hidden"] is True
    assert client.delete(f"/api/jobs/{job.id}").status_code == 200
    assert client.get(f"/api/jobs/{job.id}").status_code == 404


def test_providers_endpoint(client):
    data = client.get("/api/providers").json()
    names = {p["name"]: p for p in data["providers"]}
    assert names["fake"]["available"] and not names["nokey"]["available"]


def test_chat_about_check(client, fake_llm):
    from app.models import Check, Segment

    replies, calls = fake_llm
    with session() as s:
        job = Job(url="https://youtu.be/y", platform="youtube", status="done", title="Debate night")
        s.add(job)
        s.commit()
        s.refresh(job)
        s.add(Segment(job_id=job.id, start=10, end=14, speaker="SPEAKER_01", text="Unemployment doubled last year."))
        claim = Claim(job_id=job.id, text="Unemployment doubled last year", speaker="SPEAKER_01", timestamp=10)
        s.add(claim)
        s.commit()
        s.refresh(claim)
        chk = Check(claim_id=claim.id, model="fake/model", status="done", verdict="false", confidence=0.8,
                    reasoning="Official data shows a small rise.",
                    sources=[{"url": "https://stats.example/u", "title": "Labour stats", "quote": "rose 0.3 points",
                              "kind": "web", "credibility": "high"}])
        pending = Check(claim_id=claim.id, model="fake/model")
        s.add(chk)
        s.add(pending)
        s.commit()
        s.refresh(chk)
        s.refresh(pending)

    assert client.post(f"/api/checks/{pending.id}/chat", json={"message": "hi"}).status_code == 409
    assert client.post(f"/api/checks/{chk.id}/chat", json={"message": "  "}).status_code == 400

    replies.append("<think>hmm</think>Source [1] shows only a 0.3 point rise.")
    r = client.post(f"/api/checks/{chk.id}/chat", json={"message": "Why false?"})
    assert r.status_code == 200
    assert [(m["role"], m["content"]) for m in r.json()] == [
        ("user", "Why false?"), ("assistant", "Source [1] shows only a 0.3 point rise.")]
    system = calls[0][0]["content"]
    assert "Debate night" in system and "Unemployment doubled last year." in system
    assert "Labour stats" in system and "Official data shows a small rise." in system

    replies.append("Yes.")
    client.post(f"/api/checks/{chk.id}/chat", json={"message": "Sure?"})
    assert [m["role"] for m in calls[1][1:]] == ["user", "assistant", "user"]  # history is sent along
    assert len(client.get(f"/api/checks/{chk.id}/chat").json()) == 4

    assert client.delete(f"/api/checks/{chk.id}/chat").status_code == 200
    assert client.get(f"/api/checks/{chk.id}/chat").json() == []


def test_transcript_excerpt_windows_around_claim():
    from app.models import Segment
    from app.pipeline.chat import transcript_excerpt

    segs = [Segment(job_id=1, start=i * 10, end=i * 10 + 9, speaker="S", text=f"line {i} " + "x" * 80) for i in range(200)]
    out = transcript_excerpt(segs, around=1000, budget=1000)
    assert "line 100 " in out and "line 0 " not in out and "line 199 " not in out and out.startswith("(excerpt")
    assert transcript_excerpt(segs[:3], around=None).startswith("(full transcript)")


def test_upload_recording(client):
    def post(body, content_type="audio/webm;codecs=opus"):
        return client.post("/api/recordings?title=Call", content=body, headers={"Content-Type": content_type})

    job = post(b"sound").json()
    assert (job["platform"], job["title"]) == ("recording", "Call") and client.submitted["jobs"] == [job["id"]]
    jobs_dir = Path(get_config()["data_dir"]) / "jobs"
    assert (jobs_dir / str(job["id"]) / "recording.webm").read_bytes() == b"sound"
    assert post(b"").status_code == 400 and post(b"x", "text/plain").status_code == 415
    assert not list(jobs_dir.glob("upload-*"))


def test_defend_only_false_or_mixed_checks(client):
    from app.models import Check

    with session() as s:
        job = Job(url="https://youtu.be/z", platform="youtube", status="done")
        s.add(job)
        s.commit()
        s.refresh(job)
        claim = Claim(job_id=job.id, text="Claim")
        s.add(claim)
        s.commit()
        s.refresh(claim)
        checks = [Check(claim_id=claim.id, model="fake/model", status="done", verdict="true",
                        sources=[{"url": "https://a.b", "kind": "web", "text": "long page"}]),
                  Check(claim_id=claim.id, model="fake/model"),
                  Check(claim_id=claim.id, model="fake/model", status="done", verdict="false")]
        s.add_all(checks)
        s.commit()
        ids = [c.id for c in checks]

    assert client.post(f"/api/checks/{ids[0]}/defend", json={}).status_code == 409
    assert client.post(f"/api/checks/{ids[1]}/defend", json={}).status_code == 409
    assert client.post("/api/checks/999999/defend", json={}).status_code == 404
    r = client.post(f"/api/checks/{ids[2]}/defend", json={"model": "fake/model"})
    assert r.status_code == 200 and r.json()["defense"]["status"] == "pending"
    assert client.submitted["defenses"] == [ids[2]]
    assert client.post(f"/api/checks/{ids[2]}/defend", json={}).status_code == 409  # already running
    polled = client.get(f"/api/jobs/{job.id}").json()["claims"][0]["checks"]
    assert all("text" not in src for c in polled for src in c["sources"])  # saved texts stay on the server
