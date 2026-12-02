"""Export de l'ensemble des livrables (utilisé à l'identique par la ligne de commande et l'interface)."""
from __future__ import annotations

import json
from pathlib import Path

from src.config import ROOT
from src.evaluation import human_eval, rouge_eval
from src.evaluation.hallucination_report import write_report
from src.export.render import render_html, render_pdf
from src.pipeline import faithfulness_summary


def safe(periode: str) -> str:
    """Nom de fichier sûr (les semaines contiennent '/')."""
    return periode.replace("/", "_")


def _write(path: Path, fn_pdf: bool, meta: dict, records: list, results: list, summ: dict | None, view: str) -> None:
    if fn_pdf:
        render_pdf(path, meta, records, results, summ, view)
    else:
        path.write_text(render_html(meta, records, results, summ, view), encoding="utf-8")


def export_all(run: dict, out_dir: Path, refs_dir: Path | None = None) -> dict:
    """Écrit PDF/HTML par période et par mode, synthèse, records.json, analyse d'hallucination, fiche humaine, ROUGE."""
    out_dir.mkdir(parents=True, exist_ok=True)
    meta, records, results = run["meta"], run["records"], run["results"]
    views = ["baseline"] + (["llm"] if meta["mode"] in ("llm", "both") else [])
    files: list[Path] = []
    for res, rec in zip(results, records):
        m = {**meta, "start": rec["debut"], "end": rec["fin"]}
        for v in views:
            for ext in ("pdf", "html"):
                path = out_dir / f"rapport_{safe(rec['periode'])}_{v}.{ext}"
                _write(path, ext == "pdf", m, [rec], [res], None, v)
                files.append(path)
    summ = faithfulness_summary(results)
    both = "both" if len(views) == 2 else "baseline"
    for ext in ("pdf", "html"):
        path = out_dir / f"rapport_synthese.{ext}"
        _write(path, ext == "pdf", meta, records, results, summ, both)
        files.append(path)
    (out_dir / "records.json").write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
    ev = out_dir / "evaluation"
    hallu = write_report(results, ev)
    human_eval.make_sheet(results, ev, meta["seed"])
    rouge, frames = rouge_scores(results, views, refs_dir)
    for v, df in frames.items():
        df.to_csv(ev / f"rouge_{v}.csv", index=False)
    files += [out_dir / "records.json", *sorted(p for p in ev.glob("*") if p.is_file())]
    return {"files": files, "hallucination": hallu, "rouge": rouge, "rouge_frames": frames}


def rouge_scores(results: list[dict], views: list[str], refs_dir: Path | None = None) -> tuple[dict, dict]:
    """(moyennes ROUGE par générateur, détail par période) pour les périodes ayant une référence rédigée."""
    rouge: dict = {}
    frames: dict = {}
    for v in views:
        df = rouge_eval.evaluate({r["periode"]: r[v]["text"] for r in results if r.get(v)}, refs_dir or ROOT / "data" / "references")
        if len(df):
            frames[v] = df
            rouge[v] = {k: float(x) for k, x in df[["rouge1", "rouge2", "rougeL"]].mean().round(3).items()}
    return rouge, frames
