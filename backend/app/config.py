"""Configuration: config.yaml (project root) with ${ENV_VAR} expansion, secrets from .env."""
from __future__ import annotations

import copy
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]  # FactCheck/
BACKEND = ROOT / "backend"

# ${VAR} or ${VAR:-default} (default used when VAR is unset or empty, like in a shell)
_ENV_RE = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")

DEFAULTS: dict[str, Any] = {
    "data_dir": "./data",
    "download": {"cookies_from_browser": None, "cookies_file": None, "ffmpeg_location": None},
    "transcription": {
        "model": "large-v3-turbo",
        "device": "cuda",
        "compute_type": "float16",
        "batch_size": 16,
        "language": None,
        "diarize": True,
        "hf_token": "",
        "diarization_model": "pyannote/speaker-diarization-community-1",
    },
    "llm": {
        "default": "lmstudio/qwen/qwen3-8b",
        "extraction": "lmstudio/qwen/qwen3-8b",
        "vision": None,  # reads images of posts; None = use the extraction model
        "timeout": 300,
        "providers": {
            "lmstudio": {"type": "lmstudio", "base_url": "http://localhost:1234/v1", "context_length": 16384,
                         "models": ["qwen/qwen3-8b"]},
        },
    },
    "search": {
        "provider": "searxng",
        "searxng_url": "http://localhost:8888",
        "tavily_api_key": "",
        "factcheck_api_key": "",
        "max_results": 5,
        "fetch_pages": 3,
        "page_chars": 3000,
        "max_evidence": 12,
        "source_overrides": {},  # {domain: high|low|unknown}, overrides app/search/credibility.py
    },
}


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_RE.sub(lambda m: os.environ.get(m.group(1)) or (m.group(2) or ""), value)
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v) for v in value]
    return value


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "providers":
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


@lru_cache
def get_config() -> dict[str, Any]:
    load_dotenv(ROOT / ".env")
    path = Path(os.environ.get("FACTCHECK_CONFIG", ROOT / "config.yaml"))
    if not path.exists():
        path = ROOT / "config.example.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg = _merge(copy.deepcopy(DEFAULTS), copy.deepcopy(raw or {}))
    # Env overrides for service URLs (set by docker-compose), applied even to custom config.yaml files
    # that still contain localhost URLs.
    providers = cfg["llm"].get("providers", {})
    for env, name in (("LMSTUDIO_URL", "lmstudio"), ("OLLAMA_URL", "ollama")):
        if os.environ.get(env) and name in providers:
            providers[name]["base_url"] = os.environ[env]
    if os.environ.get("SEARXNG_URL"):
        cfg["search"]["searxng_url"] = os.environ["SEARXNG_URL"]
    cfg = _expand(cfg)
    data_dir = Path(cfg["data_dir"])
    if not data_dir.is_absolute():
        data_dir = (ROOT / data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg["data_dir"] = str(data_dir)
    cfg["_config_path"] = str(path)
    return cfg
