from app import config


def test_env_expansion_with_defaults(monkeypatch):
    monkeypatch.setenv("FC_SET", "value")
    monkeypatch.setenv("FC_EMPTY", "")
    monkeypatch.delenv("FC_UNSET", raising=False)
    assert config._expand("${FC_SET}") == "value"
    assert config._expand("${FC_SET:-fallback}") == "value"
    assert config._expand("${FC_EMPTY:-fallback}") == "fallback"
    assert config._expand("${FC_UNSET:-http://localhost:1}") == "http://localhost:1"
    assert config._expand("${FC_UNSET}") == ""
    assert config._expand({"a": ["${FC_SET}"]}) == {"a": ["value"]}


def test_docker_url_overrides(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://ollama:11434")
    monkeypatch.setenv("SEARXNG_URL", "http://searxng:8080")
    config.get_config.cache_clear()
    try:
        cfg = config.get_config()
        assert cfg["search"]["searxng_url"] == "http://searxng:8080"
        # test config defines no ollama provider -> override must not crash or invent one
        assert "ollama" not in cfg["llm"]["providers"]
        assert config.DEFAULTS["search"]["searxng_url"] == "http://localhost:8888"  # defaults not mutated
    finally:
        config.get_config.cache_clear()
