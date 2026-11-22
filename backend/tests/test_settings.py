import pytest
from fastapi.testclient import TestClient

from app import main, settings_store
from app.pipeline.check import verdict_system_prompt
from app.search.credibility import rate


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.worker, "start", lambda: None)
    with TestClient(main.app) as c:
        yield c
    # leave the shared temp DB clean for other tests
    for name in settings_store.PROMPTS:
        settings_store.reset_prompt(name)
    settings_store.reset_policy()
    for r in settings_store.list_user_rules():
        settings_store.delete_rule(r["domain"])


def test_prompt_edit_and_reset(client):
    prompts = {p["name"]: p for p in client.get("/api/settings/prompts").json()}
    assert set(prompts) == {"verdict", "search_queries", "extract_claims", "chat"}
    assert not prompts["verdict"]["customized"] and "{{SOURCE_POLICY}}" in prompts["verdict"]["value"]

    r = client.put("/api/settings/prompts/verdict", json={"value": "Be strict.\n{{SOURCE_POLICY}}"})
    assert r.status_code == 200 and r.json()["customized"]
    assert verdict_system_prompt(settings_store.get_policy()).startswith("Be strict.\nWeighing sources")

    # placeholder removed -> policy is appended, never silently lost
    client.put("/api/settings/prompts/verdict", json={"value": "Custom without placeholder"})
    assert "Weighing sources" in verdict_system_prompt(settings_store.get_policy())

    assert client.put("/api/settings/prompts/verdict", json={"value": "  "}).status_code == 400
    assert client.put("/api/settings/prompts/nope", json={"value": "x"}).status_code == 404
    r = client.delete("/api/settings/prompts/verdict")
    assert not r.json()["customized"] and r.json()["value"] == settings_store.default_prompt("verdict")


def test_source_policy_edit_validate_reset(client):
    base = client.get("/api/settings/source-policy").json()
    assert base["policy"]["min_independent_sources"] == 2
    p = dict(base["policy"], min_independent_sources=3, exclude_low=True,
             tier_guidance={"low": "Ignore these completely."})
    r = client.put("/api/settings/source-policy", json=p)
    assert r.status_code == 200
    got = r.json()
    assert got["policy"]["min_independent_sources"] == 3 and got["policy"]["exclude_low"] is True
    assert "LOW: Ignore these completely." in got["rendered"] and "at least 3 independent" in got["rendered"]
    assert got["policy"]["tier_guidance"]["high"] == settings_store.DEFAULT_POLICY["tier_guidance"]["high"]
    assert client.put("/api/settings/source-policy", json={"min_independent_sources": 9}).status_code == 400
    assert client.delete("/api/settings/source-policy").json()["policy"] == settings_store.DEFAULT_POLICY


def test_user_source_list_overrides_builtin(client):
    assert rate("https://propaganda-blog.example/a").tier == "unknown"
    r = client.post("/api/sources", json={"domain": "https://www.Propaganda-Blog.example/path?x=1",
                                         "tier": "low", "reason": "Kremlin narratives"})
    assert r.status_code == 200 and r.json()["domain"] == "propaganda-blog.example"
    got = rate("https://sub.propaganda-blog.example/a")
    assert got.tier == "low" and got.reason == "Kremlin narratives"

    # un-flag a built-in entry
    client.post("/api/sources", json={"domain": "theduran.com", "tier": "unknown"})
    assert rate("https://theduran.com/x").tier == "unknown"

    lst = client.get("/api/sources").json()
    assert {u["domain"] for u in lst["user"]} == {"propaganda-blog.example", "theduran.com"}
    assert any(b["domain"] == "rt.com" for b in lst["builtin"])

    assert client.post("/api/sources", json={"domain": "not a domain", "tier": "low"}).status_code == 400
    assert client.post("/api/sources", json={"domain": "x.org", "tier": "evil"}).status_code == 400
    assert client.delete("/api/sources/propaganda-blog.example").status_code == 200
    assert rate("https://propaganda-blog.example/a").tier == "unknown"
    assert client.delete("/api/sources/propaganda-blog.example").status_code == 404
