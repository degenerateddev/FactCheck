from __future__ import annotations

import logging
import time

import httpx

from .base import LLMError, LLMProvider

log = logging.getLogger(__name__)


class OpenAICompatProvider(LLMProvider):
    """Any OpenAI-compatible /chat/completions API: Groq, OpenRouter, Gemini, Mistral, Cerebras, LM Studio..."""

    default_json_mode: bool | str = True

    def _headers(self) -> dict:
        headers = {"Authorization": f"Bearer {self.cfg['api_key']}"} if self.cfg.get("api_key") else {}
        headers.update(self.cfg.get("headers") or {})
        return headers

    def availability(self):
        if not self.cfg.get("base_url"):
            return False, "base_url missing"
        if self.cfg.get("requires_key", True) and not self.cfg.get("api_key"):
            return False, "API key not set (.env)"
        return True, ""

    def chat(self, messages, model, *, json_schema=None, temperature=0.1) -> str:
        ok, reason = self.availability()
        if not ok:
            raise LLMError(f"{self.name}: {reason}")
        url = self.cfg["base_url"].rstrip("/") + "/chat/completions"
        headers = self._headers()
        body: dict = {"model": model, "messages": messages, "temperature": temperature}
        if self.max_tokens:
            body["max_tokens"] = self.max_tokens
        # json_mode: true/"object" -> response_format json_object (Groq, Gemini, Mistral, ...)
        #            "schema"      -> response_format json_schema (LM Studio, OpenAI structured outputs)
        #            false         -> prompt-only JSON
        mode = self.cfg.get("json_mode", self.default_json_mode)
        use_json_mode = json_schema is not None and mode not in (False, None, "off")
        if use_json_mode:
            if mode == "schema":
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "response", "schema": json_schema},
                }
            else:
                body["response_format"] = {"type": "json_object"}
            # json_object mode requires the word "JSON" in the prompt on some providers
            body["messages"] = messages + [
                {"role": "system", "content": "Respond with a single JSON object only."}
            ]

        for attempt in range(4):
            r = httpx.post(url, json=body, headers=headers, timeout=self.timeout)
            if r.status_code == 429 and attempt < 3:  # free tiers rate-limit aggressively
                wait = float(r.headers.get("retry-after", 0) or 0) or 5 * (attempt + 1)
                time.sleep(min(wait, 60))
                continue
            if r.status_code == 400 and use_json_mode and "response_format" in body:
                body.pop("response_format")  # provider/model doesn't support JSON mode -> plain prompt
                continue
            break
        if r.status_code != 200:
            raise LLMError(f"{self.name} error {r.status_code}: {r.text[:300]}")
        data = r.json()
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"] or ""
        except (KeyError, IndexError) as e:
            raise LLMError(f"{self.name}: unexpected response {str(data)[:300]}") from e
        if choice.get("finish_reason") == "length":
            log.warning("%s/%s hit max_tokens=%s; output truncated", self.name, model, self.max_tokens)
        return content
