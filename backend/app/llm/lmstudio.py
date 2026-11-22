"""LM Studio local server (https://lmstudio.ai). Chat goes through its OpenAI-compatible /v1 API; model
discovery, loading with a chosen context length and unloading use the native REST API (/api/v1)."""
from __future__ import annotations

import logging

import httpx

from .openai_compat import OpenAICompatProvider

log = logging.getLogger(__name__)


class LMStudioProvider(OpenAICompatProvider):
    default_json_mode = "schema"  # LM Studio documents json_schema structured output, not json_object

    def availability(self):
        if not self.cfg.get("base_url"):
            return False, "base_url missing"
        return True, ""  # API token is optional (only if enabled in LM Studio's server settings)

    @property
    def native_url(self) -> str:
        base = self.cfg["base_url"].rstrip("/")
        return (base[: -len("/v1")] if base.endswith("/v1") else base) + "/api/v1"

    def _native_models(self) -> list[dict]:
        r = httpx.get(f"{self.native_url}/models", headers=self._headers(), timeout=5)
        r.raise_for_status()
        return r.json().get("models", [])

    def installed_models(self) -> list[str]:
        try:
            return [m["key"] for m in self._native_models() if m.get("type", "llm") == "llm"]
        except Exception:
            pass
        try:  # older LM Studio without /api/v1: fall back to the OpenAI-style list
            r = httpx.get(f"{self.cfg['base_url'].rstrip('/')}/models", headers=self._headers(), timeout=5)
            return [m["id"] for m in r.json().get("data", []) if "embed" not in m["id"]]
        except Exception:
            return []

    def ensure_loaded(self, model: str) -> None:
        """Load `model` with the configured context length if it isn't loaded yet. Without this, LM Studio's
        just-in-time loading uses the model's default context, which can be too small for the evidence prompt."""
        ctx = self.cfg.get("context_length")
        if not ctx:
            return
        try:
            for m in self._native_models():
                if m.get("key") == model and m.get("loaded_instances"):
                    return
            r = httpx.post(f"{self.native_url}/models/load", headers=self._headers(),
                           json={"model": model, "context_length": int(ctx)}, timeout=self.timeout)
            if r.status_code >= 400:
                log.warning("LM Studio load of %s failed (%s): %s", model, r.status_code, r.text[:200])
        except Exception as e:  # native API unavailable -> rely on JIT loading
            log.warning("LM Studio ensure_loaded skipped: %s", e)

    def unload_all(self) -> list[str]:
        if not self.cfg.get("unload_before_transcribe", True):
            return []
        unloaded = []
        try:
            for m in self._native_models():
                for inst in m.get("loaded_instances") or []:
                    httpx.post(f"{self.native_url}/models/unload", headers=self._headers(),
                               json={"instance_id": inst["id"]}, timeout=30)
                    unloaded.append(inst["id"])
        except Exception:
            pass
        return unloaded

    def chat(self, messages, model, *, json_schema=None, temperature=0.1) -> str:
        self.ensure_loaded(model)
        return super().chat(messages, model, json_schema=json_schema, temperature=temperature)
