import httpx
import pytest
import respx
from pydantic import BaseModel

from app.llm import LLMError, chat_json, extract_json, get_provider, resolve


class Simple(BaseModel):
    answer: int


def test_extract_json_variants():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('```json\n{"a": 2}\n```') == {"a": 2}
    assert extract_json('Sure! Here it is: {"a": 3} hope that helps') == {"a": 3}
    assert extract_json('<think>hmm {"no": 1}</think>{"a": 4}') == {"a": 4}
    with pytest.raises(LLMError):
        extract_json("no json here")


def test_resolve_splits_on_first_slash():
    p, m = resolve("fake/openai/gpt-oss-120b")
    assert p.name == "fake" and m == "openai/gpt-oss-120b"
    with pytest.raises(LLMError):
        resolve("unknown/x")
    with pytest.raises(LLMError):
        resolve("noslash")


def test_availability_requires_key():
    assert get_provider("fake").availability()[0] is True
    assert get_provider("nokey").availability()[0] is False


def test_chat_json_retries_on_invalid(fake_llm):
    replies, calls = fake_llm
    replies.extend(["not json", '{"answer": 42}'])
    p, m = resolve("fake/model")
    assert chat_json(p, m, [{"role": "user", "content": "q"}], Simple).answer == 42
    assert len(calls) == 2 and "not valid JSON" in calls[1][-1]["content"]


def test_chat_json_gives_up(fake_llm):
    replies, _ = fake_llm
    replies.extend(['{"answer": "x"}', '{"wrong": 1}'])
    p, m = resolve("fake/model")
    with pytest.raises(LLMError):
        chat_json(p, m, [{"role": "user", "content": "q"}], Simple)


@respx.mock
def test_openai_compat_http_and_json_mode_fallback():
    route = respx.post("http://fake-llm.test/v1/chat/completions")
    route.side_effect = [
        httpx.Response(400, json={"error": "response_format not supported"}),
        httpx.Response(200, json={"choices": [{"message": {"content": '{"answer": 1}'}}]}),
    ]
    p, m = resolve("fake/model")
    out = p.chat([{"role": "user", "content": "hi"}], m, json_schema={"type": "object"})
    assert out == '{"answer": 1}'
    first, second = (c.request for c in route.calls)
    assert b"response_format" in first.content and b"response_format" not in second.content
    assert first.headers["authorization"] == "Bearer test-key"


LMS = "http://lms.test:1234"


def _lms(**cfg):
    from app.llm.lmstudio import LMStudioProvider

    return LMStudioProvider("lmstudio", {"base_url": f"{LMS}/v1", "context_length": 16384, **cfg})


@respx.mock
def test_lmstudio_loads_with_context_and_uses_json_schema():
    import json

    respx.get(f"{LMS}/api/v1/models").mock(return_value=httpx.Response(200, json={"models": [
        {"key": "qwen/qwen3-8b", "type": "llm", "loaded_instances": []},
        {"key": "text-embedding-nomic", "type": "embedding", "loaded_instances": []},
    ]}))
    load = respx.post(f"{LMS}/api/v1/models/load").mock(return_value=httpx.Response(200, json={"status": "loaded"}))
    chat = respx.post(f"{LMS}/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": '{"answer": 3}'}}]})
    )
    p = _lms()
    assert p.availability()[0] is True  # no API key needed
    assert p.installed_models() == ["qwen/qwen3-8b"]  # embeddings filtered out
    assert chat_json(p, "qwen/qwen3-8b", [{"role": "user", "content": "q"}], Simple).answer == 3
    assert json.loads(load.calls[0].request.content) == {"model": "qwen/qwen3-8b", "context_length": 16384}
    body = json.loads(chat.calls[0].request.content)
    assert body["max_tokens"] == 4096  # default output cap
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"]["properties"]["answer"]["type"] == "integer"
    assert "authorization" not in chat.calls[0].request.headers


@respx.mock
def test_lmstudio_skips_load_when_loaded_and_unloads():
    respx.get(f"{LMS}/api/v1/models").mock(return_value=httpx.Response(200, json={"models": [
        {"key": "qwen/qwen3-8b", "type": "llm", "loaded_instances": [{"id": "qwen/qwen3-8b"}]},
        {"key": "gemma-3-27b-it", "type": "llm", "loaded_instances": [{"id": "gemma-3-27b-it:2"}]},
    ]}))
    load = respx.post(f"{LMS}/api/v1/models/load")
    unload = respx.post(f"{LMS}/api/v1/models/unload").mock(return_value=httpx.Response(200, json={}))
    p = _lms()
    p.ensure_loaded("qwen/qwen3-8b")
    assert not load.called
    assert p.unload_all() == ["qwen/qwen3-8b", "gemma-3-27b-it:2"]
    assert unload.call_count == 2
    assert _lms(unload_before_transcribe=False).unload_all() == []


@respx.mock
def test_lmstudio_down_reports_no_models():
    respx.get(f"{LMS}/api/v1/models").mock(side_effect=httpx.ConnectError("refused"))
    respx.get(f"{LMS}/v1/models").mock(side_effect=httpx.ConnectError("refused"))
    p = _lms()
    assert p.installed_models() == []
    assert p.unload_all() == []


@respx.mock
def test_ollama_provider():
    from app.llm.ollama import OllamaProvider

    respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(200, json={"message": {"content": '{"answer": 7}'}})
    )
    p = OllamaProvider("ollama", {"base_url": "http://localhost:11434", "max_tokens": 512})
    assert chat_json(p, "gpt-oss:20b", [{"role": "user", "content": "q"}], Simple).answer == 7
    import json

    assert json.loads(respx.calls[0].request.content)["options"]["num_predict"] == 512


def test_max_tokens_can_be_disabled():
    from app.llm.lmstudio import LMStudioProvider

    assert LMStudioProvider("x", {"base_url": "http://x/v1"}).max_tokens == 4096
    assert LMStudioProvider("x", {"base_url": "http://x/v1", "max_tokens": 0}).max_tokens is None
