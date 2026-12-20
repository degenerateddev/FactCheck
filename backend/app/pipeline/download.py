from __future__ import annotations

import json
import re
import shutil
import socket
import subprocess
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PLATFORMS: dict[str, list[str]] = {
    "youtube": [r"(^|\.)youtube\.com$", r"^youtu\.be$", r"(^|\.)youtube-nocookie\.com$"],
    "tiktok": [r"(^|\.)tiktok\.com$"],
    "instagram": [r"(^|\.)instagram\.com$"],
    "twitter": [r"(^|\.)twitter\.com$", r"(^|\.)x\.com$", r"(^|\.)fxtwitter\.com$", r"(^|\.)vxtwitter\.com$"],
    "facebook": [r"(^|\.)facebook\.com$", r"^fb\.watch$", r"^fb\.com$"],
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
    audio_path: str | None  # None for a post without a video
    title: str | None
    uploader: str | None
    description: str | None
    duration: float | None
    text: str | None = None  # posts only
    images: list[str] = field(default_factory=list)  # posts only


def ffmpeg_location(cfg: dict) -> str | None:
    loc = cfg.get("download", {}).get("ffmpeg_location")
    if loc:
        return loc
    found = shutil.which("ffmpeg")
    return str(Path(found).parent) if found else None


META_FILE = "meta.json"


def cached_download(out_dir: Path) -> DownloadResult | None:
    """A previous run's finished download (audio or post, with metadata), if it is still on disk."""
    try:
        res = DownloadResult(**json.loads((out_dir / META_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None
    files = [res.audio_path] if res.audio_path else res.images
    return res if (files or res.text) and all(Path(f).is_file() for f in files) else None


def save_result(out_dir: Path, res: DownloadResult) -> DownloadResult:
    (out_dir / META_FILE).write_text(json.dumps(asdict(res), ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def _reachable(host: str, cache: dict) -> bool:
    if host not in cache:
        try:
            socket.create_connection((host, 443), timeout=3).close()
            cache[host] = True
        except OSError:
            cache[host] = False
    return cache[host]


def avoid_dead_servers(info: dict | None, cache: dict | None = None) -> None:
    """YouTube streams name one cache server plus backups (`mn`); a dead one fails the whole download, so
    point formats on an unreachable server at a reachable backup.
    shortcut: only checked before the download; a server dying mid-download still fails it, retry then."""
    cache = {} if cache is None else cache
    for entry in (info or {}).get("entries") or []:
        avoid_dead_servers(entry, cache)
    for fmt in (info or {}).get("formats") or []:
        parsed = urlparse(fmt.get("url") or "")
        host = parsed.hostname or ""
        query = parse_qs(parsed.query)
        if not host.endswith(".googlevideo.com") or "---" not in host or not query.get("mn") or _reachable(host, cache):
            continue
        prefixes = dict.fromkeys([host.split("---")[0], f"rr{query.get('fvip', ['1'])[0]}"])
        for alt in (f"{pre}---{name}.googlevideo.com" for name in query["mn"][0].split(",") for pre in prefixes):
            if alt != host and _reachable(alt, cache):
                fmt["url"] = parsed._replace(netloc=alt).geturl()
                break


def ydl_options(cfg: dict) -> dict:
    """yt-dlp options every request needs, including the user's cookies."""
    dl_cfg = cfg.get("download", {})
    opts: dict = {"quiet": True, "no_warnings": True}
    if dl_cfg.get("cookies_from_browser"):
        opts["cookiesfrombrowser"] = (dl_cfg["cookies_from_browser"],)
    if dl_cfg.get("cookies_file"):
        opts["cookiefile"] = dl_cfg["cookies_file"]
    return opts


# Links that never lead to a video, and Facebook links that always do
_POST_URL = re.compile(r"tiktok\.com/@[^/]*/photo/|youtube\.com/(post/|.*/community\b.*[?&]lb=)")
_FACEBOOK_VIDEO_URL = re.compile(r"fb\.watch/|/(reel|videos|watch|share/[rv])\b")
_NO_VIDEO = re.compile(r"no video|unsupported url", re.IGNORECASE)


def download(url: str, platform: str, out_dir: Path, cfg: dict, on_progress=lambda msg, frac=None: None) -> DownloadResult:
    """Download a link: the audio if it has a video, otherwise the post's text and images."""
    from yt_dlp.utils import DownloadError

    from .post import fetch_post

    if cached := cached_download(out_dir):
        return cached
    if not _POST_URL.search(url):
        try:
            return download_audio(url, out_dir, cfg, on_progress)
        except DownloadError as e:
            # yt-dlp reports Facebook posts without a video as all kinds of errors (404, "Cannot parse data", ...)
            no_video = _NO_VIDEO.search(str(e)) or (platform == "facebook" and not _FACEBOOK_VIDEO_URL.search(url))
            if not no_video:
                raise
    return fetch_post(url, platform, out_dir, cfg, on_progress)


RECORDING_FILE = "recording.webm"  # as uploaded by the browser; ffmpeg detects the real format


def convert_recording(title: str | None, out_dir: Path, cfg: dict) -> DownloadResult:
    """Turn an uploaded recording into the 16 kHz mono WAV Whisper wants."""
    ff = ffmpeg_location(cfg)
    if not ff:
        raise RuntimeError("ffmpeg not found. Install it (winget install Gyan.FFmpeg) or set download.ffmpeg_location.")
    tmp, wav = out_dir / "download.wav", out_dir / "audio.wav"
    r = subprocess.run([str(Path(ff) / "ffmpeg"), "-y", "-v", "error", "-i", str(out_dir / RECORDING_FILE),
                        "-vn", "-ar", "16000", "-ac", "1", str(tmp)], capture_output=True, text=True, errors="replace")
    if r.returncode:
        raise RuntimeError(f"The recording could not be converted: {r.stderr.strip()[-500:]}")
    tmp.replace(wav)
    with wave.open(str(wav)) as w:
        duration = w.getnframes() / w.getframerate()
    return DownloadResult(str(wav), title, None, None, duration)


def download_audio(url: str, out_dir: Path, cfg: dict, on_progress=lambda msg, frac=None: None) -> DownloadResult:
    """Download best audio with yt-dlp and convert to 16 kHz mono WAV (what Whisper wants).

    The result is checkpointed to meta.json, so a retry after a later failure skips the download."""
    import yt_dlp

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

    opts: dict = {
        **ydl_options(cfg),
        "format": "bestaudio/best",
        # Not audio.*: on a redo, the previous audio must survive until the new download is complete
        "outtmpl": str(out_dir / "download.%(ext)s"),
        "overwrites": True,
        "noplaylist": True,
        "ffmpeg_location": ff,
        "progress_hooks": [hook],
        # YouTube needs a JS runtime for signature solving; Node is usually installed, deno is yt-dlp's default
        "js_runtimes": {"deno": {}, "node": {}},
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "wav"}],
        "postprocessor_args": {"extractaudio": ["-ar", "16000", "-ac", "1"]},
    }

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        avoid_dead_servers(info)
        info = ydl.process_ie_result(info, download=True)
        if info and info.get("entries"):  # e.g. X post / IG carousel with several videos: take first
            info = next((e for e in info["entries"] if e), info)

    wav = out_dir / "download.wav"
    if not wav.exists():
        candidates = list(out_dir.glob("download.*"))
        if not candidates:
            raise RuntimeError("yt-dlp finished but no audio file was produced (post may contain no video).")
        wav = candidates[0]
    wav = wav.replace(out_dir / f"audio{wav.suffix}")
    return save_result(out_dir, DownloadResult(
        audio_path=str(wav),
        title=(info or {}).get("title"),
        uploader=(info or {}).get("uploader") or (info or {}).get("channel"),
        description=(info or {}).get("description"),
        duration=(info or {}).get("duration"),
    ))
