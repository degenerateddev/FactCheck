"""Background processing. Media jobs run one at a time (GPU); claim checks run in a small thread pool."""
from __future__ import annotations

import logging
import queue
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlmodel import delete, select

from .config import get_config
from .db import session
from .models import ChatMessage, Check, Claim, Job, Segment
from .pipeline.chat import transcript_excerpt
from .pipeline.check import check_claim
from .pipeline.claims import extract_claims
from .pipeline.defense import defend
from .pipeline.download import META_FILE, cached_download, convert_recording, download
from .pipeline.post import read_post
from .pipeline.transcribe import Transcript, TranscriptSegment, transcribe
from .settings_store import record_used_sources

log = logging.getLogger(__name__)


def _update(model, id_: int, **fields):
    with session() as s:
        obj = s.get(model, id_)
        if obj is None:
            return None
        for k, v in fields.items():
            setattr(obj, k, v)
        s.add(obj)
        s.commit()
        return obj


def _free_llm_vram():
    """Local LLM servers (LM Studio / Ollama) share the GPU with WhisperX - unload their models first."""
    from .llm import list_providers

    for p in list_providers().values():
        if names := p.unload_all():
            log.info("Unloaded %s models before transcription: %s", p.name, names)


CHECK_TRANSCRIPT_CHARS = 2500  # transcript around the claim that a check gets to see

STEPS = ["download", "transcribe", "extract"]
# Checkpoint files that would make a step reuse its old output (names set by the steps themselves)
_CHECKPOINTS = {"download": [META_FILE], "transcribe": ["whisper.json", "aligned.json"], "extract": ["claims_partial.json"]}


def clear_checkpoints(job_id: int, step: str):
    """Forget cached results of `step` and everything after it, so a redo really does the work again.
    The audio, transcript and claims themselves stay until their replacement is ready."""
    out_dir = Path(get_config()["data_dir"]) / "jobs" / str(job_id)
    for st in STEPS[STEPS.index(step):]:
        for name in _CHECKPOINTS[st]:
            (out_dir / name).unlink(missing_ok=True)


class _Reporter:
    """Writes progress to the job row, throttled so fast callbacks (yt-dlp) don't hammer SQLite."""

    def __init__(self, job_id: int):
        self.job_id, self.last, self.msg = job_id, 0.0, None

    def __call__(self, msg: str, frac: float | None = None):
        now = time.monotonic()
        if msg != self.msg or now - self.last > 0.5:
            self.msg, self.last = msg, now
            _update(Job, self.job_id, progress=msg, step_progress=frac)


def run_job(job_id: int):
    """Run the pipeline from the step after `job.step`. Each step persists its output before `job.step`
    advances, so a failure (or server restart) never throws away finished work."""
    cfg = get_config()
    with session() as s:
        job = s.get(Job, job_id)
    if job is None:
        return
    out_dir = Path(cfg["data_dir"]) / "jobs" / str(job_id)
    report = _Reporter(job_id)
    completed = STEPS.index(job.step) + 1 if job.step in STEPS else 0
    if completed >= 1 and not (job.audio_path and Path(job.audio_path).is_file()) and not cached_download(out_dir):
        completed = 0  # audio or post was deleted - start over
    try:
        if completed < 1:
            job = _update(Job, job_id, status="downloading", progress="Preparing recording" if job.platform == "recording" else "Downloading",
                          step_progress=0.0, error=None)
            if job.platform == "recording":
                dl = convert_recording(job.title, out_dir, cfg)
            else:
                dl = download(job.url, job.platform, out_dir, cfg, on_progress=report)
            job = _update(Job, job_id, audio_path=dl.audio_path, title=dl.title, uploader=dl.uploader,
                          description=dl.description, duration=dl.duration, step="download")

        if completed < 2:
            job = _update(Job, job_id, status="transcribing", progress="Preparing transcription" if job.audio_path else "Reading post",
                          step_progress=0.0, error=None)
            whisper_model = job.transcription_model
            if job.audio_path:
                _free_llm_vram()
                whisper_model = whisper_model or cfg["transcription"]["model"]
                tcfg = {**cfg, "transcription": {**cfg["transcription"], "model": whisper_model}}
                tr = transcribe(job.audio_path, tcfg, on_progress=report, cache_dir=out_dir)
            else:
                extraction = job.extraction_model or cfg["llm"]["extraction"]
                vision = cfg["llm"].get("vision") or extraction
                post = cached_download(out_dir)
                if post.images and vision != extraction:
                    _free_llm_vram()  # two local models rarely fit on the GPU together
                segments, post_warnings = read_post(post, vision, on_progress=report)
                if post.images and vision != extraction:
                    _free_llm_vram()
                tr = Transcript(None, segments, post_warnings)
            with session() as s:
                s.exec(delete(Segment).where(Segment.job_id == job_id))
                for seg in tr.segments:
                    s.add(Segment(job_id=job_id, start=seg.start, end=seg.end, speaker=seg.speaker, text=seg.text))
                s.commit()
            # Non-fatal problems (e.g. no speaker labels) are kept in `error` on a finished job
            job = _update(Job, job_id, language=tr.language, step="transcribe", transcription_model=whisper_model)
            warnings = "\n".join(tr.warnings) or None
        else:
            warnings = job.error

        model_spec = job.extraction_model or cfg["llm"]["extraction"]
        _update(Job, job_id, status="extracting", progress=f"Extracting claims ({model_spec})", step_progress=0.0, error=None)
        with session() as s:
            segs = s.exec(select(Segment).where(Segment.job_id == job_id).order_by(Segment.start)).all()
        segments = [TranscriptSegment(x.start, x.end, x.text, x.speaker) for x in segs]
        cache_file = out_dir / "claims_partial.json"
        out_dir.mkdir(parents=True, exist_ok=True)
        claims = extract_claims(segments, model_spec, title=job.title, description=job.description,
                                language=job.language, on_progress=report, cache_file=cache_file,
                                is_post=not job.audio_path)
        with session() as s:
            old_ids = [c.id for c in s.exec(select(Claim).where(Claim.job_id == job_id)).all()]
            if old_ids:
                old_checks = [c.id for c in s.exec(select(Check).where(Check.claim_id.in_(old_ids))).all()]
                if old_checks:
                    s.exec(delete(ChatMessage).where(ChatMessage.check_id.in_(old_checks)))
                s.exec(delete(Check).where(Check.claim_id.in_(old_ids)))
                s.exec(delete(Claim).where(Claim.job_id == job_id))
            for c in claims:
                s.add(Claim(job_id=job_id, **c.model_dump(exclude={"stance"})))
            s.commit()
        cache_file.unlink(missing_ok=True)  # finished: a later re-extract should ask the model again
        _update(Job, job_id, status="done", step="extract", progress=f"{len(claims)} claims found",
                step_progress=None, extraction_model=model_spec, error=warnings)
    except Exception as e:
        log.error("Job %s failed: %s", job_id, traceback.format_exc())
        _update(Job, job_id, status="error", error=str(e)[:2000], progress="", step_progress=None)


def _load_check(check_id: int):
    """(check, claim, job, context, said, post_text): what a check or defense gets; post_text = the description or
    post text, where the post/video may link its sources."""
    with session() as s:
        chk = s.get(Check, check_id)
        claim = s.get(Claim, chk.claim_id) if chk else None
        job = s.get(Job, claim.job_id) if claim else None
        segments = list(s.exec(select(Segment).where(Segment.job_id == claim.job_id).order_by(Segment.start))) if claim else []
    if not chk or not claim:
        return None
    # A video's links are in its description; a post's are in its text (stored as segments)
    post_text = "\n".join(x for x in [job and job.description, *(s.text for s in segments if job and not job.audio_path)] if x)
    context = " | ".join(x for x in [job.title, job.uploader, job.platform] if x) if job else None
    said = "\n".join(x for x in [
        claim.context and f"Meaning: {claim.context}",
        claim.quote and f"Original wording: {claim.quote}",
        segments and "Transcript: " + transcript_excerpt(segments, claim.timestamp, CHECK_TRANSCRIPT_CHARS)] if x)
    return chk, claim, job, context, said, post_text


def run_check(check_id: int):
    loaded = _load_check(check_id)
    if not loaded:
        return
    chk, claim, job, context, said, post_text = loaded
    try:
        _update(Check, check_id, status="running", progress="Starting")
        res = check_claim(claim.text, chk.model, speaker=claim.speaker, context=context, said=said,
                          language=job.language if job else None, post_text=post_text,
                          on_progress=lambda m: _update(Check, check_id, progress=m))
        record_used_sources(res["sources"])
        _update(Check, check_id, status="done", progress="", **res)
    except Exception as e:
        log.error("Check %s failed: %s", check_id, traceback.format_exc())
        _update(Check, check_id, status="error", error=str(e)[:2000], progress="")


def run_defense(check_id: int):
    loaded = _load_check(check_id)
    if not loaded or not loaded[0].defense:
        return
    chk, claim, job, context, said, _ = loaded
    base = {"status": "running", "model": chk.defense.get("model") or chk.model}

    def progress(msg: str):
        _update(Check, check_id, defense={**base, "progress": msg})

    try:
        progress("Starting")
        res = defend(chk.verdict, chk.reasoning or "", chk.sources, claim.text, base["model"], speaker=claim.speaker,
                     context=context, said=said, language=job.language if job else None, on_progress=progress)
        record_used_sources(res["sources"])
        _update(Check, check_id, defense={**base, **res, "status": "done", "progress": ""})
    except Exception as e:
        log.error("Defense of check %s failed: %s", check_id, traceback.format_exc())
        _update(Check, check_id, defense={**base, "status": "error", "error": str(e)[:2000], "progress": ""})


class Worker:
    def __init__(self):
        self.jobs: queue.Queue = queue.Queue()
        self.checks = ThreadPoolExecutor(max_workers=2, thread_name_prefix="check")
        self._thread = threading.Thread(target=self._loop, daemon=True, name="job-worker")

    def start(self):
        self._recover()
        self._thread.start()

    def _loop(self):
        while True:
            run_job(self.jobs.get())

    def submit_job(self, job_id: int):
        self.jobs.put(job_id)

    def submit_check(self, check_id: int):
        self.checks.submit(run_check, check_id)

    def submit_defense(self, check_id: int):
        self.checks.submit(run_defense, check_id)

    def _recover(self):
        """Re-queue work interrupted by a server restart; it resumes after the last finished step."""
        with session() as s:
            for job in s.exec(select(Job).where(Job.status.in_(["queued", "downloading", "transcribing", "extracting"]))):
                self.submit_job(job.id)
            for chk in s.exec(select(Check).where(Check.status.in_(["pending", "running"]))):
                self.submit_check(chk.id)
            for chk in s.exec(select(Check).where(Check.status == "done")):
                if (chk.defense or {}).get("status") in ("pending", "running"):
                    self.submit_defense(chk.id)


worker = Worker()
