"""Local speech-to-text with WhisperX (faster-whisper + alignment) and pyannote speaker diarization."""
from __future__ import annotations

import gc
import inspect
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

# Model names faster-whisper knows; any Hugging Face repo in faster-whisper (CTranslate2) format works too.
WHISPER_MODELS = ("large-v3-turbo", "large-v3", "large-v2", "large-v1", "medium", "small", "base", "tiny",
                  "distil-large-v3.5", "distil-large-v3", "distil-large-v2", "medium.en", "small.en", "base.en",
                  "tiny.en", "distil-medium.en", "distil-small.en")


@dataclass
class TranscriptSegment:
    start: float
    end: float
    text: str
    speaker: str | None = None


@dataclass
class Transcript:
    language: str | None
    segments: list[TranscriptSegment]
    warnings: list[str] = field(default_factory=list)


def diarization_warning(error: Exception, model: str | None) -> str:
    """Short, actionable message for the UI when speaker labels couldn't be produced."""
    msg = str(error)
    model = model or "pyannote/speaker-diarization-community-1"
    if "gated" in msg or "403" in msg or "authorized list" in msg:
        return (f"No speaker labels: your Hugging Face account hasn't accepted the terms of {model}. "
                f"Accept them at https://huggingface.co/{model}, then use Retry.")
    if "401" in msg or "Invalid credentials" in msg or "token" in msg.lower():
        return "No speaker labels: the Hugging Face token (HF_TOKEN) was rejected. Check it, then use Retry."
    return f"No speaker labels: diarization failed ({msg[:200]})"


def _free_gpu():
    """Call after `del model` so the next model (or a local LLM) has the VRAM."""
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


def _make_diarizer(whisperx_diarize, token: str, model_name: str, device: str):
    cls = whisperx_diarize.DiarizationPipeline
    params = inspect.signature(cls.__init__).parameters
    kwargs: dict = {"device": device}
    if "model_name" in params:
        kwargs["model_name"] = model_name
    kwargs["token" if "token" in params else "use_auth_token"] = token
    return cls(**kwargs)


def _load_json(path: Path | None, key: dict) -> dict | None:
    """Checkpoint written by an earlier run with the same settings (`key`), else None."""
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get("result") if data.get("key") == key else None


def _save_json(path: Path | None, key: dict, result: dict):
    if path is not None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"key": key, "result": result}, ensure_ascii=False, default=float), encoding="utf-8")
        tmp.replace(path)  # atomic: a crash never leaves a half-written checkpoint


def transcribe(audio_path: str, cfg: dict, on_progress=lambda msg, frac=None: None,
               cache_dir: Path | None = None) -> Transcript:
    """Whisper -> word alignment -> diarization. With `cache_dir`, the Whisper and alignment results are
    checkpointed, so a retry after a crash (e.g. out of VRAM while diarizing) only redoes what failed."""
    try:
        import whisperx
    except ImportError as e:
        raise RuntimeError(
            "WhisperX is not installed. Run: cd backend && uv sync --extra stt  (see README)"
        ) from e

    tcfg = cfg["transcription"]
    device = tcfg.get("device", "cuda")
    compute_type = tcfg.get("compute_type", "float16")
    if device == "cuda":
        import torch

        if not torch.cuda.is_available():
            log.warning("CUDA not available, falling back to CPU (slow)")
            device, compute_type = "cpu", "int8"

    whisper_file = cache_dir / "whisper.json" if cache_dir else None
    aligned_file = cache_dir / "aligned.json" if cache_dir else None
    whisper_key = {"model": tcfg["model"], "language": tcfg.get("language")}
    audio = whisperx.load_audio(audio_path)

    result = _load_json(whisper_file, whisper_key)
    if result is not None:
        log.info("Reusing saved Whisper transcription from %s", whisper_file)
    else:
        on_progress("Loading speech model", 0.03)
        model = whisperx.load_model(tcfg["model"], device, compute_type=compute_type, language=tcfg.get("language"))
        on_progress("Transcribing (Whisper)", 0.1)
        kwargs: dict = {"batch_size": int(tcfg.get("batch_size", 16))}
        if "progress_callback" in inspect.signature(model.transcribe).parameters:  # newer WhisperX versions
            kwargs["progress_callback"] = lambda pct: on_progress("Transcribing (Whisper)", 0.1 + 0.5 * float(pct) / 100)
        result = model.transcribe(audio, **kwargs)
        result = {"segments": result["segments"], "language": result.get("language")}
        del model
        _free_gpu()
        _save_json(whisper_file, whisper_key, result)
    language = result.get("language") or tcfg.get("language") or "en"

    aligned_key = {**whisper_key, "detected": language}
    aligned = _load_json(aligned_file, aligned_key)
    if aligned is not None:
        result = aligned
    else:
        on_progress("Aligning words", 0.62)
        try:
            model_a, metadata = whisperx.load_align_model(language_code=language, device=device)
            result = whisperx.align(result["segments"], model_a, metadata, audio, device, return_char_alignments=False)
            del model_a
            _free_gpu()
        except Exception as e:  # no alignment model for this language -> keep segment-level timestamps
            log.warning("Alignment skipped: %s", e)
        _save_json(aligned_file, aligned_key, result)

    warnings: list[str] = []
    if tcfg.get("diarize", True):
        token = tcfg.get("hf_token")
        if not token:
            log.warning("No HF_TOKEN set: skipping speaker diarization")
        else:
            on_progress("Identifying speakers", 0.78)
            try:
                import whisperx.diarize as wd

                diarizer = _make_diarizer(wd, token, tcfg.get("diarization_model"), device)
                diarize_segments = diarizer(audio)
                result = whisperx.assign_word_speakers(diarize_segments, result)
                del diarizer
            except Exception as e:  # keep the transcript, just without speaker labels
                log.warning("Diarization failed: %s", e)
                warnings.append(diarization_warning(e, tcfg.get("diarization_model")))
            _free_gpu()

    segments = [
        TranscriptSegment(
            start=float(s.get("start", 0.0)),
            end=float(s.get("end", 0.0)),
            text=s.get("text", "").strip(),
            speaker=s.get("speaker"),
        )
        for s in result["segments"]
        if s.get("text", "").strip()
    ]
    tr = Transcript(language=language, segments=segments, warnings=warnings)
    if cache_dir is not None:  # human-readable copy of the finished transcript next to the audio
        (cache_dir / "transcript.json").write_text(json.dumps(asdict(tr), ensure_ascii=False, indent=1), encoding="utf-8")
    return tr
