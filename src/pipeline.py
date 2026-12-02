"""Orchestration : ingestion -> anonymisation -> KPI -> génération (baseline/LLM) -> fidélité."""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta
from typing import Any

from src.config import set_seed
from src.evaluation.numeric_faithfulness import check_report
from src.generation.baseline_templates import generate_baseline
from src.generation.llm_generator import LLMFn, LLMUnavailable, generate_llm, make_gemini_fn
from src.generation.schema import to_text
from src.ingestion.github import fetch_window, purge_old_cache, to_frames
from src.ingestion.sample import make_sample
from src.kpi.compute import FREQ_LABEL, compute_table, to_records

log = logging.getLogger(__name__)


MODES = ("baseline", "llm", "both", "auto")


def resolve_mode(mode: str, api_key: str | None = None) -> str:
    """auto : baseline + LLM si une clé Gemini est disponible, sinon baseline seule."""
    if mode not in MODES:
        raise ValueError(f"Mode inconnu : {mode} (attendu : {', '.join(MODES)})")
    return ("both" if (api_key or os.getenv("GEMINI_API_KEY")) else "baseline") if mode == "auto" else mode


def run_pipeline(cfg: dict, repo: str, start: date, end: date, freq: str = "D", mode: str = "baseline",
                 seed: int | None = None, token: str | None = None, offline: bool = False, sample: bool = False,
                 refresh: bool = False, llm_fn: LLMFn | None = None, model: str | None = None,
                 api_key: str | None = None) -> dict[str, Any]:
    """Exécute le pipeline complet pour [start, end] et retourne meta, records et résultats par période."""
    seed = cfg["seed"] if seed is None else seed
    set_seed(seed)
    if freq not in cfg["kpi"]["lookback_days"]:
        raise ValueError(f"Granularité inconnue : {freq} (D, W ou M)")
    if start > end:
        raise ValueError(f"La date de début ({start}) doit précéder la date de fin ({end}).")
    asked = mode
    mode = resolve_mode(mode, api_key)
    model = model or os.getenv("GEMINI_MODEL") or cfg["generation"]["llm_model"]
    if mode in ("llm", "both") and llm_fn is None:  # vérifié AVANT l'ingestion : échec immédiat et explicite
        try:
            llm_fn = make_gemini_fn(model, seed, cfg["generation"]["temperature"], api_key)
        except LLMUnavailable as exc:
            if asked != "auto":
                raise
            log.warning("%s -> mode baseline", exc)
            mode = "baseline"
    lo = start - timedelta(days=cfg["kpi"]["lookback_days"][freq])  # historique pour variations et anomalies
    if sample:
        raw = make_sample(lo, end, seed)
    else:
        purge_old_cache(cfg, repo)
        raw = fetch_window(cfg, repo, lo, end, token, offline, refresh)
    commits, issues = to_frames(raw, lo, end)
    kt = compute_table(commits, issues, lo, end, freq, cfg["kpi"])
    records = to_records(kt, start, end)
    history = to_records(kt, lo, end)  # contexte pour les graphiques
    results = []
    for rec in records:
        base = generate_baseline(rec, cfg)
        text = to_text(base)
        res: dict[str, Any] = {"periode": rec["periode"], "record": rec, "llm": None,
                               "baseline": {"output": base, "text": text, "faithfulness": check_report(text, rec, cfg)}}
        if mode in ("llm", "both"):
            g = generate_llm(rec, cfg, llm_fn)
            res["llm"] = {"output": g.output, "text": g.text, "faithfulness": g.faithfulness or res["baseline"]["faithfulness"],
                          "attempts": g.attempts, "fallback": g.fallback}
        results.append(res)
    meta = {"repo": raw["repo"], "start": str(start), "end": str(end), "freq": FREQ_LABEL[freq], "seed": seed,
            "mode": mode, "source": "demo" if sample else "github", "model": model if mode != "baseline" else "",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M")}
    return {"meta": meta, "records": records, "results": results, "history": history}


def faithfulness_summary(results: list[dict]) -> dict[str, dict]:
    """Taux global par mode (baseline, llm brut, llm final)."""
    from src.evaluation.hallucination_report import build_table, summarize
    t = build_table(results)
    return summarize(t)[["nombres", "non_supportes", "taux_hallucination_nombres", "taux_rapports_fautifs"]].to_dict("index")
