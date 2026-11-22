from __future__ import annotations

import httpx

from .base import LLMError, LLMProvider


class OllamaProvider(LLMProvider):
    """Local models via Ollama (https://ollama.com). Uses structured outputs (format=<json schema>)."""

    @property
    def base_url(self) -> str:
        return (self.cfg.get("base_url") or "http://localhost:11434").rstrip("/")

    def chat(self, messages, model, *, json_schema=None, temperature=0.1) -> str:
        body: dict = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_ctx": int(self.cfg.get("num_ctx", 16384))},
        }
        if self.max_tokens:
            body["options"]["num_predict"] = self.max_tokens
        if json_schema is not None:
            body["format"] = json_schema
        try:
            r = httpx.post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout)
        except httpx.ConnectError as e:
            raise LLMError(f"Ollama not reachable at {self.base_url} - is it running? ({e})") from e
        if r.status_code != 200:
            raise LLMError(f"Ollama error {r.status_code}: {r.text[:300]}")
        return r.json()["message"]["content"]

    def unload_all(self) -> list[str]:
        """Evict loaded models from VRAM (keep_alive=0) so Whisper has room on the GPU. Best effort."""
        unloaded = []
        try:
            running = httpx.get(f"{self.base_url}/api/ps", timeout=3).json().get("models", [])
            for m in running:
                httpx.post(f"{self.base_url}/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=30)
                unloaded.append(m["name"])
        except Exception:
            pass
        return unloaded

    def installed_models(self) -> list[str]:
        try:
            r = httpx.get(f"{self.base_url}/api/tags", timeout=3)
            return [m["name"] for m in r.json().get("models", [])]
        except Exception:
            return []
