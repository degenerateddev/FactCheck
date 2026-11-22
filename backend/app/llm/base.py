from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMProvider(ABC):
    def __init__(self, name: str, cfg: dict, timeout: float = 300):
        self.name = name
        self.cfg = cfg
        self.timeout = timeout

    @property
    def models(self) -> list[str]:
        return list(self.cfg.get("models") or [])

    @property
    def max_tokens(self) -> int | None:
        """Output-length cap per request, so a model that never stops can't hang a job.
        Set `max_tokens: 0` (or null) on a provider to disable."""
        value = self.cfg.get("max_tokens", 4096)
        return int(value) if value else None

    def availability(self) -> tuple[bool, str]:
        """(available, reason). Cheap check, no network."""
        return True, ""

    # --- local-server hooks (Ollama, LM Studio); remote APIs keep the no-op defaults ---
    def installed_models(self) -> list[str] | None:
        """Models actually present on a local server, or None for remote APIs."""
        return None

    def unload_all(self) -> list[str]:
        """Free VRAM held by this provider before GPU-heavy work (transcription). Returns unloaded names."""
        return []

    @abstractmethod
    def chat(
        self,
        messages: list[dict],
        model: str,
        *,
        json_schema: dict | None = None,
        temperature: float = 0.1,
    ) -> str: ...


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def extract_json(text: str) -> dict:
    """Parse a JSON object from model output, tolerating code fences, reasoning text and preamble."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    cleaned = _FENCE_RE.sub("", text).strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise LLMError(f"No JSON object in model output: {text[:200]!r}")
    try:
        return json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as e:
        raise LLMError(f"Invalid JSON from model: {e}") from e


def chat_json(
    provider: LLMProvider,
    model: str,
    messages: list[dict],
    schema: type[T],
    *,
    retries: int = 1,
    temperature: float = 0.1,
) -> T:
    """Ask for JSON matching `schema`; on parse/validation failure, retry with the error fed back."""
    msgs = list(messages)
    last_err: Exception | None = None
    for _ in range(retries + 1):
        raw = provider.chat(msgs, model, json_schema=schema.model_json_schema(), temperature=temperature)
        try:
            return schema.model_validate(extract_json(raw))
        except (LLMError, ValidationError) as e:
            last_err = e
            msgs = msgs + [
                {"role": "assistant", "content": raw[:4000]},
                {
                    "role": "user",
                    "content": f"Your reply was not valid JSON for the required schema ({str(e)[:500]}). "
                    "Reply again with ONLY the corrected JSON object.",
                },
            ]
    raise LLMError(f"Model {provider.name}/{model} did not return valid JSON: {last_err}")
