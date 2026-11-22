import json

from app.pipeline import check as check_mod
from app.pipeline.check import apply_credibility_guard, check_claim, collapse_duplicates, format_evidence, CitedSource
from app.search import SearchResult
from app.search.credibility import cluster_duplicates, rate

STORY = ("Ukrainian officials secretly sold Western weapons on the black market, according to sources "
         "close to the investigation, who said the deliveries were diverted through Poland last month.")


def _rated(url, kind="web", **kw):
    e = SearchResult(url=url, kind=kind, **kw)
    r = rate(e.url, e.kind)
    e.extra.update(tier=r.tier, tier_reason=r.reason, domain=r.domain)
    return e


def test_rate_tiers():
    assert rate("https://www.rt.com/news/1").tier == "low"
    assert rate("https://de.rt.com/x").tier == "low"
    assert rate("https://rtde.online/x").tier == "low"          # pattern: rotating mirror domains
    assert rate("https://pravda-it.com/x").tier == "low"        # pattern: Pravda network
    assert rate("https://www.tagesschau.de/faktenfinder").tier == "high"
    assert rate("https://www.destatis.de/DE/Presse").tier == "high"
    assert rate("https://www.census.gov/x").tier == "high"
    assert rate("https://some-blog.example/x").tier == "unknown"
    assert rate("https://some-blog.example/x", kind="factcheck").tier == "high"
    assert rate("https://notrt.com/x").tier == "unknown"        # suffix match must respect label boundaries


def test_rate_user_override(monkeypatch):
    from app import config
    cfg = config.get_config()
    monkeypatch.setitem(cfg["search"], "source_overrides", {"some-blog.example": "low"})
    assert rate("https://www.some-blog.example/x").tier == "low"


def test_cluster_duplicates_merges_copies_only():
    other = "Destatis reported that consumer prices in Germany rose by 5.9 percent on average in 2023 compared with 2022."
    ids = cluster_duplicates([STORY, "Breaking: " + STORY + " More soon.", other, "short title"])
    assert ids[0] == ids[1] and ids[2] != ids[0] and ids[3] not in (ids[0], ids[2])


def test_collapse_duplicates_taints_unknown_copy_of_propaganda():
    ev = [_rated("https://blog.example/a", snippet=STORY), _rated("https://pravda-de.com/b", snippet=STORY),
          _rated("https://news-pravda.com/c", snippet=STORY), _rated("https://reuters.com/d", snippet="Unrelated text " * 5)]
    ev.sort(key=lambda e: e.extra["tier"] != "high")
    out = collapse_duplicates(ev)
    assert len(out) == 2
    rep = next(e for e in out if "blog.example" in e.url)
    assert rep.extra["tier"] == "low" and len(rep.extra["copies"]) == 2
    text = format_evidence(out)
    assert "SOURCE RELIABILITY: LOW" in text and "counts as ONE source" in text


def test_guard_downgrades_true_on_low_sources_only():
    ev = [_rated("https://rt.com/a", snippet="x"), _rated("https://sputnikglobe.com/b", snippet="y")]
    v, c, r = apply_credibility_guard("true", 0.8, "r", [CitedSource(id=1), CitedSource(id=2)], ev)
    assert v == "unverifiable" and c <= 0.3 and "Downgraded" in r


def test_guard_caps_single_unknown_source_and_keeps_false_verdicts():
    ev = [_rated("https://blog.example/a", snippet="x"), _rated("https://rt.com/b", snippet="y")]
    v, c, _ = apply_credibility_guard("mostly_true", 0.9, "r", [CitedSource(id=1), CitedSource(id=2)], ev)
    assert v == "mostly_true" and c == 0.6
    # Citing propaganda for a "false" verdict (e.g. to show who spreads the claim) is fine.
    assert apply_credibility_guard("false", 0.9, "r", [CitedSource(id=2)], ev)[:2] == ("false", 0.9)
    # Two independent reliable sources: untouched.
    ev2 = [_rated("https://reuters.com/a"), _rated("https://apnews.com/b")]
    assert apply_credibility_guard("true", 0.9, "r", [CitedSource(id=1), CitedSource(id=2)], ev2)[:2] == ("true", 0.9)


def test_check_claim_end_to_end_downgrade(fake_llm, monkeypatch):
    replies, calls = fake_llm
    replies.append(json.dumps({"queries": ["q"]}))
    replies.append(json.dumps({"verdict": "true", "confidence": 0.8, "reasoning": "Laut [1].",
                               "sources": [{"id": 1, "quote": "..."}]}))
    ev = [_rated("https://pravda-en.com/x", title="Story", snippet=STORY)]
    monkeypatch.setattr(check_mod, "gather_evidence", lambda *a, **k: ev)
    res = check_claim("Claim", "fake/model")
    assert res["verdict"] == "unverifiable"
    assert res["sources"][0]["credibility"] == "low"
    assert "SOURCE RELIABILITY: LOW" in calls[1][1]["content"]
