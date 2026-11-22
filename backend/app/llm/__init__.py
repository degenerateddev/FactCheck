from __future__ import annotations

from ..config import get_config
from .base import LLMError, LLMProvider, chat_json, extract_json
from .lmstudio import LMStudioProvider
from .ollama import OllamaProvider
from .openai_compat import OpenAICompatProvider

__all__ = ["LLMError", "LLMProvider", "LMStudioProvider", "OllamaProvider", "chat_json", "extract_json",
           "get_provider", "list_providers", "resolve"]

_TYPES = {"lmstudio": LMStudioProvider, "ollama": OllamaProvider, "openai": OpenAICompatProvider}


def list_providers() -> dict[str, LLMProvider]:
    cfg = get_config()["llm"]
    out = {}
    for name, pcfg in (cfg.get("providers") or {}).items():
        cls = _TYPES.get(pcfg.get("type", "openai"))
        if cls:
            out[name] = cls(name, pcfg, timeout=float(cfg.get("timeout", 300)))
    return out


def get_provider(name: str) -> LLMProvider:
    providers = list_providers()
    if name not in providers:
        raise LLMError(f"Unknown LLM provider '{name}'. Configured: {', '.join(providers)}")
    return providers[name]


def resolve(spec: str) -> tuple[LLMProvider, str]:
    """'groq/openai/gpt-oss-120b' -> (groq provider, 'openai/gpt-oss-120b')."""
    if "/" not in spec:
        raise LLMError(f"Model spec must be 'provider/model', got '{spec}'")
    provider, model = spec.split("/", 1)
    return get_provider(provider), model
