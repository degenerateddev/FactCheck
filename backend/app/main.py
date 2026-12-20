from __future__ import annotations

import logging
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator
from sqlmodel import delete, select

from . import settings_store
from .config import ROOT, get_config
from .db import get_engine, session
from .llm import LLMError, list_providers, resolve
from .models import ChatMessage, Check, Claim, Job, Segment
from .pipeline import chat as check_chat
from .pipeline.claims import normalize_topics
from .pipeline.defense import DEFENSIBLE
from .pipeline.download import RECORDING_FILE, cached_download, detect_platform, ffmpeg_location
from .pipeline.transcribe import WHISPER_MODELS
from .worker import clear_checkpoints, worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_engine()
    worker.start()
    yield


app = FastAPI(title="FactCheck", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


# ---------- schemas ----------
class JobCreate(BaseModel):
    url: str
    extraction_model: Optional[str] = None


class RedoRequest(BaseModel):
    step: Literal["download", "transcribe", "extract"]
    transcription_model: Optional[str] = None
    extraction_model: Optional[str] = None

    @field_validator("transcription_model")
    @classmethod
    def _known_whisper_model(cls, v):
        v = (v or "").strip()
        if v and v not in WHISPER_MODELS and not re.fullmatch(r"[\w-][\w.-]*/[\w-][\w.-]*", v):
            raise ValueError(f"Unknown Whisper model '{v}'. Use one of {', '.join(WHISPER_MODELS)} or a "
                             "Hugging Face repo (owner/name) in faster-whisper format.")
        return v or None


class CheckRequest(BaseModel):
    model: Optional[str] = None


class ChatRequest(BaseModel):
    message: str


class ClaimPatch(BaseModel):
    text: Optional[str] = None
    hidden: Optional[bool] = None
    checkable: Optional[bool] = None
    topics: Optional[list[str]] = None

    @field_validator("topics")
    @classmethod
    def _norm_topics(cls, v):
        return None if v is None else normalize_topics(v)


# ---------- jobs ----------
@app.post("/api/jobs")
def create_job(body: JobCreate):
    platform = detect_platform(body.url)
    if not platform:
        raise HTTPException(400, "Unsupported URL. Supported: YouTube, TikTok, Instagram, X/Twitter, Facebook.")
    if body.extraction_model:
        _validate_model(body.extraction_model)
    with session() as s:
        job = Job(url=body.url.strip(), platform=platform, extraction_model=body.extraction_model)
        s.add(job)
        s.commit()
        s.refresh(job)
    worker.submit_job(job.id)
    return job


@app.post("/api/recordings")
async def create_recording(request: Request, title: str = "Recording", extraction_model: Optional[str] = None):
    """The request body is the audio file itself, written to disk as it arrives."""
    # Also keeps other websites out: browsers only send an audio content type cross-site after a CORS preflight
    if not request.headers.get("content-type", "").startswith("audio/"):
        raise HTTPException(415, "Expected an audio recording")
    if extraction_model:
        _validate_model(extraction_model)
    jobs_dir = Path(get_config()["data_dir"]) / "jobs"
    tmp = jobs_dir / f"upload-{uuid.uuid4().hex}"
    tmp.mkdir(parents=True)
    try:
        with open(tmp / RECORDING_FILE, "wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        if not (tmp / RECORDING_FILE).stat().st_size:
            raise HTTPException(400, "The recording is empty")
        with session() as s:
            job = Job(url="", platform="recording", title=title.strip()[:200] or "Recording", extraction_model=extraction_model)
            s.add(job)
            s.flush()  # assigns the id; the job only becomes visible once its file is in place
            shutil.rmtree(jobs_dir / str(job.id), ignore_errors=True)  # SQLite reuses ids of deleted jobs
            tmp.rename(jobs_dir / str(job.id))
            s.commit()
            s.refresh(job)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    worker.submit_job(job.id)
    return job


@app.get("/api/jobs")
def list_jobs():
    with session() as s:
        jobs = s.exec(select(Job).order_by(Job.created_at.desc())).all()
        counts = {}
        for c in s.exec(select(Claim)).all():
            counts[c.job_id] = counts.get(c.job_id, 0) + (0 if c.hidden else 1)
    return [{**j.model_dump(), "claim_count": counts.get(j.id, 0)} for j in jobs]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int):
    with session() as s:
        job = s.get(Job, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        segments = s.exec(select(Segment).where(Segment.job_id == job_id).order_by(Segment.start)).all()
        claims = s.exec(select(Claim).where(Claim.job_id == job_id).order_by(Claim.timestamp)).all()
        claim_ids = [c.id for c in claims]
        checks = s.exec(select(Check).where(Check.claim_id.in_(claim_ids)).order_by(Check.created_at.desc())).all() if claim_ids else []
    by_claim: dict[int, list] = {}
    for chk in checks:
        by_claim.setdefault(chk.claim_id, []).append(_slim(chk.model_dump()))
    return {
        "job": job.model_dump(),
        "segments": [x.model_dump() for x in segments],
        "claims": [{**c.model_dump(), "checks": by_claim.get(c.id, [])} for c in claims],
    }


def _slim(chk: dict) -> dict:
    """Drop the saved source texts (for the defense judge) from what the page polls every 2 seconds."""
    def strip(sources):
        return [{k: v for k, v in x.items() if k != "text"} for x in sources or []]
    chk["sources"] = strip(chk["sources"])
    if chk.get("defense"):
        chk["defense"] = {**chk["defense"], "sources": strip(chk["defense"].get("sources"))}
    return chk


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: int):
    with session() as s:
        job = s.get(Job, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        claim_ids = [c.id for c in s.exec(select(Claim).where(Claim.job_id == job_id)).all()]
        if claim_ids:
            check_ids = [c.id for c in s.exec(select(Check).where(Check.claim_id.in_(claim_ids))).all()]
            if check_ids:
                s.exec(delete(ChatMessage).where(ChatMessage.check_id.in_(check_ids)))
            s.exec(delete(Check).where(Check.claim_id.in_(claim_ids)))
        s.exec(delete(Claim).where(Claim.job_id == job_id))
        s.exec(delete(Segment).where(Segment.job_id == job_id))
        s.delete(job)
        s.commit()
    shutil.rmtree(Path(get_config()["data_dir"]) / "jobs" / str(job_id), ignore_errors=True)
    return {"ok": True}


@app.get("/api/jobs/{job_id}/audio")
def job_audio(job_id: int):
    with session() as s:
        job = s.get(Job, job_id)
    if not job or not job.audio_path or not Path(job.audio_path).is_file():
        raise HTTPException(404, "No audio")
    return FileResponse(job.audio_path)


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: int):
    """A failed job resumes after its last finished step. A finished job (e.g. one with a diarization
    warning) is transcribed again, reusing the downloaded audio and saved Whisper output."""
    with session() as s:
        job = s.get(Job, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        if job.status not in ("done", "error"):
            raise HTTPException(409, "Job is still running")
        if job.status == "done":
            job.step = "download" if job.step else ""
        job.status, job.error, job.progress = "queued", None, "Queued"
        s.add(job)
        s.commit()
    worker.submit_job(job_id)
    return {"ok": True}


@app.post("/api/jobs/{job_id}/redo")
def redo_step(job_id: int, body: RedoRequest):
    """Run one step again from scratch, optionally with other models. The steps after it depend on its
    output, so they run again too. Old results are only replaced once the new ones are ready."""
    if body.extraction_model:
        _validate_model(body.extraction_model)
    with session() as s:
        job = s.get(Job, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        if job.status not in ("done", "error"):
            raise HTTPException(409, "Job is still running")
        out_dir = Path(get_config()["data_dir"]) / "jobs" / str(job_id)
        if body.step == "transcribe" and not (job.audio_path and Path(job.audio_path).is_file()) and not cached_download(out_dir):
            raise HTTPException(400, "No audio or post saved - redo the download instead")
        if body.step == "extract" and job.step not in ("transcribe", "extract") and not s.exec(
                select(Segment).where(Segment.job_id == job_id)).first():
            raise HTTPException(400, "No transcript yet - redo the transcription instead")
        if body.extraction_model:
            job.extraction_model = body.extraction_model
        if body.transcription_model:
            job.transcription_model = body.transcription_model
        if job.status == "error" or body.step != "extract":
            job.error = None  # re-extracting a finished job keeps its transcription warnings
        job.step = {"download": "", "transcribe": "download", "extract": "transcribe"}[body.step]
        job.status, job.progress, job.step_progress = "queued", "Queued", None
        clear_checkpoints(job_id, body.step)
        s.add(job)
        s.commit()
    worker.submit_job(job_id)
    return {"ok": True}


# ---------- claims ----------
@app.patch("/api/claims/{claim_id}")
def patch_claim(claim_id: int, body: ClaimPatch):
    with session() as s:
        claim = s.get(Claim, claim_id)
        if not claim:
            raise HTTPException(404, "Claim not found")
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(claim, k, v)
        s.add(claim)
        s.commit()
        s.refresh(claim)
    return claim


@app.post("/api/claims/{claim_id}/check")
def start_check(claim_id: int, body: CheckRequest):
    model = body.model or get_config()["llm"]["default"]
    _validate_model(model)
    with session() as s:
        if not s.get(Claim, claim_id):
            raise HTTPException(404, "Claim not found")
        chk = Check(claim_id=claim_id, model=model)
        s.add(chk)
        s.commit()
        s.refresh(chk)
    worker.submit_check(chk.id)
    return chk


@app.post("/api/checks/{check_id}/defend")
def start_defense(check_id: int, body: CheckRequest):
    """Let the speaker's lawyer argue against a false/mixed verdict; a judge then gives the final verdict."""
    model = body.model or get_config()["llm"]["default"]
    _validate_model(model)
    with session() as s:
        chk = s.get(Check, check_id)
        if not chk:
            raise HTTPException(404, "Check not found")
        if chk.status != "done" or chk.verdict not in DEFENSIBLE:
            raise HTTPException(409, "Only finished checks rated false, mostly false or mixed can be defended")
        if (chk.defense or {}).get("status") in ("pending", "running"):
            raise HTTPException(409, "A defense is already running")
        chk.defense = {"status": "pending", "model": model, "progress": "Queued"}
        s.add(chk)
        s.commit()
        s.refresh(chk)
    worker.submit_defense(check_id)
    return chk


@app.delete("/api/checks/{check_id}")
def delete_check(check_id: int):
    with session() as s:
        chk = s.get(Check, check_id)
        if chk:
            s.exec(delete(ChatMessage).where(ChatMessage.check_id == check_id))
            s.delete(chk)
            s.commit()
    return {"ok": True}


# ---------- chat about a check ----------
def _chat_list(s, check_id: int) -> list[ChatMessage]:
    return list(s.exec(select(ChatMessage).where(ChatMessage.check_id == check_id)
                       .order_by(ChatMessage.created_at, ChatMessage.id)).all())


@app.get("/api/checks/{check_id}/chat")
def get_chat(check_id: int):
    with session() as s:
        if not s.get(Check, check_id):
            raise HTTPException(404, "Check not found")
        return _chat_list(s, check_id)


@app.post("/api/checks/{check_id}/chat")
def post_chat(check_id: int, body: ChatRequest):
    """Ask the check's own model a follow-up question. Blocks until it answers (sync def -> threadpool)."""
    text = body.message.strip()
    if not text:
        raise HTTPException(400, "Message must not be empty")
    with session() as s:
        chk = s.get(Check, check_id)
        if not chk:
            raise HTTPException(404, "Check not found")
        if chk.status != "done":
            raise HTTPException(409, "The check has not finished yet")
        claim = s.get(Claim, chk.claim_id)
        job = s.get(Job, claim.job_id) if claim else None
        segments = list(s.exec(select(Segment).where(Segment.job_id == claim.job_id).order_by(Segment.start)).all())             if claim else []
        history = [{"role": m.role, "content": m.content} for m in _chat_list(s, check_id)]
    if not claim:
        raise HTTPException(404, "Claim not found")
    _validate_model(chk.model)
    try:
        reply = check_chat.answer(chk, claim, job, segments, history + [{"role": "user", "content": text}])
    except LLMError as e:
        raise HTTPException(502, str(e))
    except httpx.HTTPError as e:
        raise HTTPException(502, f"{chk.model} not reachable: {e}")
    with session() as s:  # store both turns only once the model answered, so a failure can simply be re-sent
        user_msg = ChatMessage(check_id=check_id, role="user", content=text)
        s.add(user_msg)
        s.commit()
        s.add(ChatMessage(check_id=check_id, role="assistant", content=reply))
        s.commit()
        return _chat_list(s, check_id)


@app.delete("/api/checks/{check_id}/chat")
def clear_chat(check_id: int):
    with session() as s:
        s.exec(delete(ChatMessage).where(ChatMessage.check_id == check_id))
        s.commit()
    return {"ok": True}


# ---------- providers / health ----------
def _validate_model(spec: str):
    try:
        provider, _ = resolve(spec)
    except LLMError as e:
        raise HTTPException(400, str(e))
    ok, reason = provider.availability()
    if not ok:
        raise HTTPException(400, f"Provider '{provider.name}' unavailable: {reason}")


@app.get("/api/providers")
def providers():
    cfg = get_config()
    out = []
    for name, p in list_providers().items():
        ok, reason = p.availability()
        models = p.models
        installed = p.installed_models() if ok else None  # local servers report what's really there
        if installed is not None:
            ok = bool(installed)
            reason = "" if ok else f"{name} server not reachable (is it running?) or no models installed"
        out.append({"name": name, "type": p.cfg.get("type", "openai"), "available": ok, "reason": reason,
                    "models": models, "installed": installed})
    return {"providers": out, "default": cfg["llm"]["default"], "extraction": cfg["llm"]["extraction"],
            "transcription": cfg["transcription"]["model"], "transcription_models": WHISPER_MODELS}


# ---------- editable settings: prompts, source policy, source list ----------
class PromptUpdate(BaseModel):
    value: str


class SourceRuleIn(BaseModel):
    domain: str
    tier: str = "low"
    reason: str = ""


@app.get("/api/settings/prompts")
def get_prompts():
    return settings_store.list_prompts()


@app.put("/api/settings/prompts/{name}")
def put_prompt(name: str, body: PromptUpdate):
    if name not in settings_store.PROMPTS:
        raise HTTPException(404, f"Unknown prompt '{name}'")
    if not body.value.strip():
        raise HTTPException(400, "Prompt must not be empty (use reset to restore the default)")
    settings_store.set_prompt(name, body.value)
    return next(p for p in settings_store.list_prompts() if p["name"] == name)


@app.delete("/api/settings/prompts/{name}")
def reset_prompt(name: str):
    if name not in settings_store.PROMPTS:
        raise HTTPException(404, f"Unknown prompt '{name}'")
    settings_store.reset_prompt(name)
    return next(p for p in settings_store.list_prompts() if p["name"] == name)


@app.get("/api/settings/source-policy")
def get_source_policy():
    return {"policy": settings_store.get_policy(), "default": settings_store.DEFAULT_POLICY,
            "rendered": settings_store.render_policy(settings_store.get_policy())}


@app.put("/api/settings/source-policy")
def put_source_policy(body: dict):
    try:
        policy = settings_store.set_policy(body)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    return {"policy": policy, "default": settings_store.DEFAULT_POLICY, "rendered": settings_store.render_policy(policy)}


@app.delete("/api/settings/source-policy")
def reset_source_policy():
    settings_store.reset_policy()
    return get_source_policy()


@app.get("/api/sources")
def list_sources():
    from .search.credibility import builtin_rules

    return {"user": settings_store.list_user_rules(), "builtin": builtin_rules(),
            "used": settings_store.list_used_sources()}


@app.post("/api/sources")
def add_source(body: SourceRuleIn):
    try:
        return settings_store.upsert_rule(body.domain, body.tier, body.reason)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/sources/{domain}")
def delete_source(domain: str):
    try:
        ok = settings_store.delete_rule(domain)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not ok:
        raise HTTPException(404, "Not on your list")
    return {"ok": True}


@app.get("/api/health")
def health():
    cfg = get_config()
    info: dict = {"config": cfg["_config_path"], "ffmpeg": bool(ffmpeg_location(cfg))}
    try:
        import torch  # noqa: F401

        info["cuda"] = torch.cuda.is_available()
        info["gpu"] = torch.cuda.get_device_name(0) if info["cuda"] else None
        info["whisperx"] = True
        try:
            import whisperx  # noqa: F401
        except ImportError:
            info["whisperx"] = False
    except ImportError:
        info.update(cuda=False, gpu=None, whisperx=False)
    info["hf_token"] = bool(cfg["transcription"].get("hf_token"))
    scfg = cfg["search"]
    info["search_provider"] = scfg.get("provider")
    if scfg.get("provider") == "searxng":
        try:
            r = httpx.get(f"{scfg['searxng_url'].rstrip('/')}/search", params={"q": "test", "format": "json"}, timeout=5)
            info["search_ok"] = r.status_code == 200
        except Exception:
            info["search_ok"] = False
    else:
        info["search_ok"] = bool(scfg.get("tavily_api_key")) if scfg.get("provider") == "tavily" else False
    info["factcheck_api"] = bool(scfg.get("factcheck_api_key"))
    return info


# ---------- serve built frontend (npm run build) ----------
DIST = ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (DIST / path).resolve()
        ok = path and f.is_file() and f.is_relative_to(DIST.resolve())
        return FileResponse(f if ok else DIST / "index.html")
