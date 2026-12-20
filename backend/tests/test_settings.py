import pytest
from fastapi.testclient import TestClient

from app import main, settings_store, worker
from app.db import session
from app.models import Check, Claim, Job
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
    assert set(prompts) == {"verdict", "search_queries", "extract_claims", "review_claims", "chat",
                            "defense_queries", "defense", "defense_verdict"}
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


def test_used_sources_are_listed_once_per_site_and_rankable(client, monkeypatch):
    def src(*urls, kind="web"):
        return [{"url": u, "kind": kind} for u in urls]

    results = [src("https://de.wikipedia.org/a", "https://en.wikipedia.org/b", "https://www.some-blog.com/x",
                   "https://one.substack.com/p", "https://two.substack.com/p", "not a url"),
               src("https://m.some-blog.com/y") + src("https://small-checker.org/z", kind="factcheck")]
    monkeypatch.setattr(worker, "check_claim", lambda *a, **k: {"verdict": "mixed", "sources": results.pop(0)})
    with session() as s:
        job = Job(url="https://youtu.be/used", platform="youtube", status="done")
        s.add(job)
        s.commit()
        claim = Claim(job_id=job.id, text="c")
        s.add(claim)
        s.commit()
        checks = [Check(claim_id=claim.id, model="fake/model") for _ in results]
        s.add_all(checks)
        s.commit()
    for c in checks:
        worker.run_check(c.id)
    client.delete(f"/api/jobs/{job.id}")  # the list outlives the checks

    used = {u["domain"]: u for u in client.get("/api/sources").json()["used"]}
    assert {d: used[d]["checks"] for d in ("wikipedia.org", "some-blog.com", "one.substack.com", "two.substack.com")} == {
        "wikipedia.org": 1, "some-blog.com": 2, "one.substack.com": 1, "two.substack.com": 1}
    assert not any("wikipedia.org" in d and d != "wikipedia.org" for d in used) and all("." in d for d in used)
    assert used["some-blog.com"]["tier"] == "unknown" and used["small-checker.org"]["tier"] == "high"

    client.post("/api/sources", json={"domain": "some-blog.com", "tier": "low"})
    used = {u["domain"]: u for u in client.get("/api/sources").json()["used"]}
    assert used["some-blog.com"]["tier"] == "low" and rate("https://m.some-blog.com/y").tier == "low"
