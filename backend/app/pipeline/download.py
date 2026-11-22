from __future__ import annotations

import json
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

PLATFORMS: dict[str, list[str]] = {
    "youtube": [r"(^|\.)youtube\.com$", r"^youtu\.be$", r"(^|\.)youtube-nocookie\.com$"],
    "tiktok": [r"(^|\.)tiktok\.com$"],
    "instagram": [r"(^|\.)instagram\.com$"],
    "twitter": [r"(^|\.)twitter\.com$", r"(^|\.)x\.com$", r"(^|\.)fxtwitter\.com$", r"(^|\.)vxtwitter\.com$"],
}


def detect_platform(url: str) -> str | None:
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    for platform, patterns in PLATFORMS.items():
        if any(re.search(p, host) for p in patterns):
            return platform
    return None


@dataclass
class DownloadResult:
    audio_path: str
    title: str | None
    uploader: str | None
    description: str | None
    duration: float | None


def ffmpeg_location(cfg: dict) -> str | None:
    loc = cfg.get("download", {}).get("ffmpeg_location")
    if loc:
        return loc
    found = shutil.which("ffmpeg")
    return str(Path(found).parent) if found else None


META_FILE = "meta.json"


def cached_download(out_dir: Path) -> DownloadResult | None:
    """A previous run's finished download (audio + metadata), if it is still on disk."""
    try:
        res = DownloadResult(**json.loads((out_dir / META_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None
    return res if Path(res.audio_path).is_file() else None


def download_audio(url: str, out_dir: Path, cfg: dict, on_progress=lambda msg, frac=None: None) -> DownloadResult:
    """Download best audio with yt-dlp and convert to 16 kHz mono WAV (what Whisper wants).

    The result is checkpointed to meta.json, so a retry after a later failure skips the download."""
    import yt_dlp

    if cached := cached_download(out_dir):
        return cached
    out_dir.mkdir(parents=True, exist_ok=True)

    def hook(d: dict):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                done = d.get("downloaded_bytes") or 0
                on_progress(f"Downloading audio ({done / 1e6:.1f} / {total / 1e6:.1f} MB)", min(done / total, 1.0) * 0.9)
        elif d.get("status") == "finished":
            on_progress("Converting audio", 0.92)
    ff = ffmpeg_location(cfg)
    if not ff:
        raise RuntimeError("ffmpeg not found. Install it (winget install Gyan.FFmpeg) or set download.ffmpeg_location.")

    dl_cfg = cfg.get("download", {})
    opts: dict = {
        "format": "bestaudio/best",
        "outtmpl": str(out_dir / "audio.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": ff,
        "progress_hooks": [hook],
        # YouTube needs a JS runtime for signature solving; Node is usually installed, deno is yt-dlp's default
        "js_runtimes": {"deno": {}, "node": {}},
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "wav"}],
        "postprocessor_args": {"extractaudio": ["-ar", "16000", "-ac", "1"]},
    }
    if dl_cfg.get("cookies_from_browser"):
        opts["cookiesfrombrowser"] = (dl_cfg["cookies_from_browser"],)
    if dl_cfg.get("cookies_file"):
        opts["cookiefile"] = dl_cfg["cookies_file"]

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info and info.get("entries"):  # e.g. X post / IG carousel with several videos: take first
            info = next((e for e in info["entries"] if e), info)

    wav = out_dir / "audio.wav"
    if not wav.exists():
        candidates = list(out_dir.glob("audio.*"))
        if not candidates:
            raise RuntimeError("yt-dlp finished but no audio file was produced (post may contain no video).")
        wav = candidates[0]
    res = DownloadResult(
        audio_path=str(wav),
        title=(info or {}).get("title"),
        uploader=(info or {}).get("uploader") or (info or {}).get("channel"),
        description=(info or {}).get("description"),
        duration=(info or {}).get("duration"),
    )
    (out_dir / META_FILE).write_text(json.dumps(asdict(res), ensure_ascii=False, indent=1), encoding="utf-8")
    return res
