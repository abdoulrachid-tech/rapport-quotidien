import pandas as pd

from src.evaluation.hallucination_report import build_table, summarize, write_report
from src.evaluation.human_eval import make_sheet, quadratic_kappa
from src.evaluation.rouge_eval import evaluate, init_references, rouge_l, rouge_n
from src.export.render import render_html, render_pdf
from src.pipeline import run_pipeline
from datetime import date


def test_rouge_values():
    assert rouge_n("a b c", "a b c", 1) == 1.0 and rouge_n("a b", "c d", 2) == 0.0 and rouge_l("a b c", "a c") > 0.7
    assert rouge_n("éèà un", "éèà un", 1) == 1.0  # Unicode


def test_rouge_references(tmp_path, records):
    init_references(records[:2], tmp_path)
    assert len(evaluate({records[0]["periode"]: "x"}, tmp_path)) == 0  # non rédigée -> ignorée
    (tmp_path / f"{records[0]['periode']}.txt").write_text("le dépôt compte 5 commits", encoding="utf-8")
    assert len(evaluate({records[0]["periode"]: "le dépôt compte 5 commits"}, tmp_path)) == 1


def test_kappa():
    assert quadratic_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == 1.0
    assert quadratic_kappa([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]) < 0


def test_report_export_and_sheet(cfg, tmp_path):
    run = run_pipeline(cfg, "x", date(2026, 11, 7), date(2026, 11, 13), "D", "baseline", sample=True)
    s = write_report(run["results"], tmp_path)
    assert s["baseline"]["taux_hallucination_nombres"] == 0 and (tmp_path / "hallucination_taux.png").exists()
    assert make_sheet(run["results"], tmp_path).exists()
    render_pdf(tmp_path / "r.pdf", run["meta"], run["records"], run["results"], s, "both")
    assert (tmp_path / "r.pdf").read_bytes().startswith(b"%PDF")
    html = render_html(run["meta"], run["records"], run["results"])
    assert "Détail des indicateurs" in html and "Comment lire ce rapport" in html and "Nombres vérifiés : 100" in html


def test_reference_read_cp1252_and_comments(tmp_path, records):
    p = tmp_path / f"{records[0]['periode']}.txt"
    p.write_bytes("# commentaire ignoré\nle dépôt compte 5 commits".encode("cp1252"))  # Bloc-notes Windows
    assert len(evaluate({records[0]["periode"]: "le dépôt compte 5 commits"}, tmp_path)) == 1


def test_human_sheet_excel_fr_semicolon_cp1252(tmp_path):
    from src.evaluation.human_eval import agreement
    for n in "ab":
        (tmp_path / f"{n}.csv").write_bytes("item_id;text;clarte;exactitude;utilite\n0;é;4;5;3\n1;à;2;3;5\n2;x;5;5;4\n".encode("cp1252"))
    assert set(agreement(tmp_path / "a.csv", tmp_path / "b.csv")["kappa_pondere"]) == {"clarte", "exactitude", "utilite"}


def test_human_eval_items_dedup_and_blind(cfg):
    from src.evaluation import human_eval as he
    run = run_pipeline(cfg, "x", date(2026, 11, 7), date(2026, 11, 13), "D", "baseline", sample=True)
    items = he.build_items(run["results"], 42)
    assert len(items) == 7 and items == he.build_items(run["results"], 42)  # ordre reproductible
    assert all("mode" not in it for it in items)  # générateur masqué
    # un repli LLM identique à la baseline n'est présenté qu'une fois, avec ses deux générateurs
    for r in run["results"]:
        r["llm"] = dict(r["baseline"])
    items2 = he.build_items(run["results"], 42)
    assert len(items2) == 7 and all(sorted(it["modes"]) == ["baseline", "llm"] for it in items2)


def test_human_eval_cli_rate_skip_and_resume(cfg, tmp_path, monkeypatch, capsys):
    from src.evaluation import human_eval as he
    from src.storage import db
    run = run_pipeline(cfg, "x", date(2026, 11, 7), date(2026, 11, 13), "D", "baseline", sample=True)
    rid = db.save_run(run)
    answers = iter(["4", "9", "5", "3", "s", "q"])  # 9 refusé ; 1 texte noté ; 1 passé ; arrêt
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    sheet = he.rate_cli("A", rid, tmp_path)
    _, items = he.run_items(rid)
    assert len(he.ratings_for("A", items)) == 1 and sheet.exists()
    monkeypatch.setattr("builtins.input", lambda *_: "5")
    he.rate_cli("A", None, tmp_path)  # reprend (dernière exécution) et termine
    assert len(he.ratings_for("A", items)) == 7
    assert len(he.read_sheet(sheet).dropna()) == 7  # copie CSV à jour
    he.main([str(sheet), str(sheet), "--dir", str(tmp_path)])
    assert "Kappa" in capsys.readouterr().out


def test_reports_show_anomaly_and_fallback(cfg, tmp_path):
    run = run_pipeline(cfg, "x", date(2026, 11, 7), date(2026, 11, 13), "D", "baseline", sample=True)
    rec, res = run["records"][-1:], run["results"][-1:]
    rec[0]["kpis"][0]["anomalie"] = True
    run["meta"]["generated_at"] = "now"
    html = render_html(run["meta"], rec, res, None, "baseline")
    assert "valeur inhabituelle" in html and "Nombres vérifiés" in html and "data:image" not in html
    html_multi = render_html(run["meta"], run["records"], run["results"], None, "baseline")
    assert html_multi.count("data:image/png;base64") >= 1
    render_pdf(tmp_path / "a.pdf", run["meta"], rec, res, None, "baseline")
    assert (tmp_path / "a.pdf").read_bytes().startswith(b"%PDF") and (tmp_path / "a.pdf").stat().st_size > 3000


def test_export_all_and_cli_parity(cfg, tmp_path):
    from src.run_daily import main
    r = main(["--sample", "--start", "2026-10-01", "--end", "2026-11-15", "--freq", "semaine", "--mode", "baseline", "--out", str(tmp_path)])
    names = {f.name for f in r["files"]}
    assert "rapport_synthese.pdf" in names and "records.json" in names and "hallucination.md" in names
    assert any(n.startswith("rapport_2026-10-26_2026-11-01_baseline") for n in names)  # semaines : '/' remplacé
    assert len(r["run"]["results"]) >= 6
    r2 = main(["--sample", "--start", "2026-10-01", "--end", "2026-12-31", "--freq", "mois", "--mode", "baseline", "--out", str(tmp_path / "m")])
    assert len(r2["run"]["results"]) == 3
    r3 = main(["--sample", "--end", "2026-11-13", "--days", "7", "--out", str(tmp_path / "d")])
    assert len(r3["run"]["results"]) == 7
