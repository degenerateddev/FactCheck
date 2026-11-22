import os
import tempfile
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp(prefix="factcheck-test-")
cfg = Path(_tmp) / "config.yaml"
cfg.write_text(
    f"""
data_dir: {Path(_tmp, 'data').as_posix()}
llm:
  default: fake/model
  extraction: fake/model
  providers:
    fake:
      type: openai
      base_url: http://fake-llm.test/v1
      api_key: test-key
      models: [model]
    nokey:
      type: openai
      base_url: http://nokey.test/v1
      api_key: ""
      models: [m]
search:
  provider: none
  factcheck_api_key: ""
""",
    encoding="utf-8",
)
os.environ["FACTCHECK_CONFIG"] = str(cfg)


@pytest.fixture
def fake_llm(monkeypatch):
    """Replace OpenAICompatProvider.chat with a scripted responder: list of strings returned in order."""
    from app.llm.openai_compat import OpenAICompatProvider

    replies: list[str] = []
    calls: list[list[dict]] = []

    def chat(self, messages, model, *, json_schema=None, temperature=0.1):
        calls.append(messages)
        return replies.pop(0)

    monkeypatch.setattr(OpenAICompatProvider, "chat", chat)
    return replies, calls
