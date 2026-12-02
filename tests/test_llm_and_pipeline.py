import json
from datetime import date

import pytest

from src.generation.baseline_templates import generate_baseline
from src.generation.llm_generator import generate_llm
from src.ingestion import github
from src.pipeline import run_pipeline


def good(rec):
    k = {x["nom"]: x for x in rec["kpis"]}
    return json.dumps({"resume": f"{k['commits']['valeur']} commits le {rec['debut']}.", "points_cles": [], "alertes": []})


def test_llm_valid_first_try(records, cfg):
    g = generate_llm(records[0], cfg, lambda s, u: good(records[0]))
    assert not g.fallback and len(g.attempts) == 1


def test_llm_regenerates_after_hallucination(records, cfg):
    calls = []
    def fn(s, u):
        calls.append(u)
        return json.dumps({"resume": "9999 commits.", "points_cles": [], "alertes": []}) if len(calls) == 1 else good(records[0])
    g = generate_llm(records[0], cfg, fn)
    assert not g.fallback and len(g.attempts) == 2 and "9999" in calls[1]


def test_llm_fallback_to_baseline(records, cfg):
    g = generate_llm(records[0], cfg, lambda s, u: "pas du json")
    assert g.fallback and g.output == generate_baseline(records[0], cfg)
    g2 = generate_llm(records[0], cfg, lambda s, u: json.dumps({"resume": "777 commits", "points_cles": [], "alertes": []}))
    assert g2.fallback and g2.attempts[0]["faithfulness"]["unsupported"] == ["777"]


def test_llm_refuses_pii(records, cfg):
    bad = {**records[0], "note": "contact a@b.fr"}
    with pytest.raises(ValueError):
        generate_llm(bad, cfg, lambda s, u: "{}")


def test_pipeline_reproducible_seed(cfg):
    a = run_pipeline(cfg, "x", date(2026, 11, 7), date(2026, 11, 13), "D", "baseline", seed=42, sample=True)
    b = run_pipeline(cfg, "x", date(2026, 11, 7), date(2026, 11, 13), "D", "baseline", seed=42, sample=True)
    assert a["records"] == b["records"] and len(a["results"]) == 7


def test_pipeline_weekly_and_monthly(cfg):
    for f, n in (("W", 2), ("M", 1)):
        r = run_pipeline(cfg, "x", date(2026, 10, 1), date(2026, 11, 15) if f == "W" else date(2026, 10, 31), f, "baseline", sample=True)
        assert len(r["results"]) >= 1 and all(x["baseline"]["faithfulness"]["faithful"] for x in r["results"])


def test_ingestion_idempotent_and_offline(cfg, tmp_path, monkeypatch):
    cfg = {**cfg, "ingestion": {**cfg["ingestion"], "cache_dir": str(tmp_path)}}
    monkeypatch.setattr(github, "ROOT", tmp_path.parent)
    cfg["ingestion"]["cache_dir"] = tmp_path.name
    n = {"calls": 0}
    def fake(repo, start, end, token, ic):
        n["calls"] += 1
        return {"repo": repo, "start": str(start), "end": str(end), "fetched_at": "2026-11-01T00:00:00+00:00",
                "commits": [{"sha": "a", "ts": "2026-01-01T10:00:00Z", "author": "dev_x"}], "issues": []}
    monkeypatch.setattr(github, "_download", fake)
    d1, d2 = date(2026, 1, 1), date(2026, 1, 5)
    github.fetch_window(cfg, "o/r", d1, d2)
    github.fetch_window(cfg, "o/r", d1, d2)               # fenêtre passée : cache, pas de ré-téléchargement
    assert n["calls"] == 1 and len(list((tmp_path / "o__r").glob("*_*.json"))) == 1
    assert github.fetch_window(cfg, "o/r", d1, d2, offline=True)["commits"][0]["sha"] == "a"
    with pytest.raises(FileNotFoundError):
        github.fetch_window(cfg, "autre/depot", d1, d2, offline=True)
    assert github.purge_old_cache({**cfg, "privacy": {"retention_days": 1}}, "o/r") == 1


def test_corrupt_cache_is_ignored_and_purged(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(github, "ROOT", tmp_path)
    d = tmp_path / cfg["ingestion"]["cache_dir"] / "o__r"
    d.mkdir(parents=True)
    (d / "2026-01-01_2026-01-05.json").write_text("{tronqué", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        github.fetch_window(cfg, "o/r", date(2026, 1, 1), date(2026, 1, 5), offline=True)
    assert github.purge_old_cache(cfg, "o/r") == 1 and not list(d.glob("*.json"))
