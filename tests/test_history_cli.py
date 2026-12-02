"""Historique persistant, notation réutilisable, lignes de commande (run, historique, éval, refs) et lanceur de l'exe."""
import json
import sys
import types
from datetime import date

import pandas as pd
import pytest

from src.evaluation import human_eval as he
from src.pipeline import run_pipeline
from src.storage import db

D0, D1 = date(2026, 11, 7), date(2026, 11, 13)


def fake_llm(rec_lookup=None, bad_first=False):
    """LLM simulé : texte fidèle (recopie des KPI), éventuellement halluciné au 1er appel de chaque période."""
    seen = set()

    def fn(system, user):
        rec = json.loads(user.split("KPI :\n", 1)[1].split("\n\n")[0])
        k = {x["nom"]: x for x in rec["kpis"]}
        if bad_first and rec["periode"] not in seen:
            seen.add(rec["periode"])
            return json.dumps({"resume": "Activité record : 9999 commits.", "points_cles": [], "alertes": []})
        return json.dumps({"resume": f"Le {rec['debut']}, {k['commits']['valeur']} commits ont été enregistrés.",
                           "points_cles": [f"{k['pr_fusionnees']['valeur']} PR fusionnées."], "alertes": []})
    return fn


def run_both(cfg, bad_first=False, end=D1):
    return run_pipeline(cfg, "x", end.replace(day=end.day - 6), end, "D", "both", sample=True, llm_fn=fake_llm(bad_first=bad_first))


# ------------------------------------------------------------------ stockage
def test_run_roundtrip_and_tables(cfg, tmp_path):
    run = run_both(cfg, bad_first=True)
    rid = db.save_run(run, tmp_path)
    back = db.load_run(rid)
    assert back["records"] == run["records"] and back["meta"]["run_id"] == rid and len(back["results"]) == 7
    assert db.list_runs().iloc[0].id == rid and db.last_run_id() == rid
    st = db.stats()
    assert st["kpi"] == 7 * 7 and st["rapports"] == 14
    h = db.hallucination_history().set_index("mode")
    assert h.loc["baseline", "non_supportes"] == 0
    assert h.loc["llm_brut", "fautifs"] == 7 and h.loc["llm_final", "fautifs"] == 0  # régénération efficace
    with pytest.raises(KeyError):
        db.load_run(999)


def test_kpi_history_keeps_latest_run(cfg):
    a = run_pipeline(cfg, "x", D0, D1, "D", "baseline", sample=True)
    b = run_pipeline(cfg, "x", D0, D1, "D", "baseline", sample=True, seed=7)  # mêmes périodes, autres valeurs
    db.save_run(a)
    rb = db.save_run(b)
    k = db.kpi_history(freq="Jour", nom="commits")
    assert len(k) == 7 and set(k.run_id) == {rb}
    assert list(k.valeur) == [x["kpis"][0]["valeur"] for x in b["records"]]


def test_invalid_llm_output_counts_as_failure(cfg):
    run = run_pipeline(cfg, "x", D0, D1, "D", "both", sample=True, llm_fn=lambda s, u: "pas du json")
    from src.evaluation.hallucination_report import build_table, summarize
    s = summarize(build_table(run["results"]))
    assert s.loc["llm_brut", "sorties_invalides"] == 7 and s.loc["llm_brut", "taux_rapports_fautifs"] == 1.0
    assert s.loc["llm_final", "replis_baseline"] == 7
    db.save_run(run)
    h = db.hallucination_history().set_index("mode")
    assert h.loc["llm_brut", "fautifs"] == 7 and h.loc["llm_final", "replis"] == 7


def test_delete_run_keeps_ratings(cfg):
    run = run_pipeline(cfg, "x", D0, D1, "D", "baseline", sample=True)
    rid = db.save_run(run)
    _, items = he.run_items(rid)
    he.rate("A", items[0], {"clarte": 5, "exactitude": 5, "utilite": 4})
    assert db.delete_run(rid) and not db.delete_run(rid)
    assert db.stats()["runs"] == 0 and len(db.ratings("A")) == 1


# ------------------------------------------------------------------ notation réutilisable
def test_ratings_reused_across_runs(cfg):
    r1 = db.save_run(run_pipeline(cfg, "x", D0, D1, "D", "baseline", sample=True))
    _, items = he.run_items(r1)
    for it in items:
        he.rate("A", it, {"clarte": 4, "exactitude": 5, "utilite": 3})
    r2 = db.save_run(run_pipeline(cfg, "x", D0, D1, "D", "baseline", sample=True))  # baseline déterministe
    _, items2 = he.run_items(r2)
    assert len(he.ratings_for("A", items2)) == 7  # rien à renoter
    r3 = db.save_run(run_pipeline(cfg, "x", D0, D1, "D", "baseline", sample=True, seed=7))  # autres données
    _, items3 = he.run_items(r3)
    assert len(he.ratings_for("A", items3)) == 0  # textes différents : à noter
    with pytest.raises(ValueError):
        he.rate("A", items[0], {"clarte": 6, "exactitude": 5, "utilite": 3})
    with pytest.raises(ValueError):
        he.rate("  ", items[0], {"clarte": 1, "exactitude": 5, "utilite": 3})


def test_import_export_sheet_and_agreement_by_mode(cfg, tmp_path):
    rid = db.save_run(run_both(cfg))
    _, items = he.run_items(rid)
    assert len(items) == 14
    blank = he.export_sheet(tmp_path / "fiche.csv", items)
    for name, delta in (("A", 0), ("B", 1)):
        df = he.read_sheet(blank)
        for c in he.CRITERIA:
            df[c] = [min(5, 1 + (i + delta) % 5) for i in range(len(df))]
        df.to_csv(tmp_path / f"{name}.csv", sep=";", index=False, encoding="cp1252")  # Excel FR
        assert he.import_sheet(tmp_path / f"{name}.csv", name) == 14
    res = he.agreement_db("A", "B", rid)
    assert res["textes_communs"] == 14 and set(res["notes_moyennes"]) == {"baseline", "llm"}
    assert set(res["kappa_pondere"]) == set(he.CRITERIA) and res["interpretation"]["clarte"]
    full = he.summary(None)
    assert full["notes_par_evaluateur"] == {"A": 14, "B": 14}
    bad = he.read_sheet(blank)
    bad[he.CRITERIA] = 7
    bad.to_csv(tmp_path / "bad.csv", index=False)
    with pytest.raises(ValueError):
        he.import_sheet(tmp_path / "bad.csv", "C")


def test_agreement_needs_common_texts(cfg):
    rid = db.save_run(run_pipeline(cfg, "x", D0, D1, "D", "baseline", sample=True))
    _, items = he.run_items(rid)
    he.rate("A", items[0], {"clarte": 1, "exactitude": 1, "utilite": 1})
    with pytest.raises(ValueError):
        he.agreement_db("A", "B", rid)


def test_human_eval_cli_commands(cfg, tmp_path, capsys):
    rid = db.save_run(run_pipeline(cfg, "x", D0, D1, "D", "baseline", sample=True))
    he.main(["--export", "A", "--dir", str(tmp_path)])
    sheet = tmp_path / f"notes_A_run{rid}.csv"
    df = he.read_sheet(sheet)
    df[he.CRITERIA] = 4
    df.to_csv(sheet, index=False)
    he.main(["--import", str(sheet), "--evaluateur", "A"])
    he.main(["--import", str(sheet), "--evaluateur", "B"])
    he.main(["--accord", "A", "B"])
    he.main(["--bilan", "--tout"])
    out = capsys.readouterr().out
    assert "7 note(s) importée(s)" in out and "Kappa" in out and "Notes moyennes" in out
    with pytest.raises(SystemExit):
        he.main(["--import", str(sheet)])  # --evaluateur manquant


# ------------------------------------------------------------------ CLI historique
def test_history_cli_all_commands(cfg, tmp_path, capsys, monkeypatch):
    from src import history
    from src.run_daily import main as run_main
    run_main(["--sample", "--end", "2026-11-13", "--days", "7", "--mode", "baseline", "--out", str(tmp_path / "r1"), "-q"])
    run_main(["--sample", "--end", "2026-11-20", "--days", "7", "--mode", "baseline", "--out", str(tmp_path / "r2"), "-q"])
    for args in (["runs"], ["show", "1", "--texte"], ["kpi"], ["kpi", "--nom", "commits", "--csv", str(tmp_path / "k.csv")],
                 ["hallucination"], ["rouge"], ["notes"], ["export", "1", "--out", str(tmp_path / "ex")],
                 ["synthese", "--debut", "2026-11-07", "--fin", "2026-11-20", "--out", str(tmp_path / "syn"), "--enregistrer"],
                 ["progres"], ["progres", "--json"], ["supprimer", "2", "--oui"]):
        assert history.main(args) == 0, args
    out = capsys.readouterr().out
    assert "Analyse n°1" in out and "Avancement projet 4" in out and "14 période(s) consolidée(s)" in out
    assert (tmp_path / "ex" / "rapport_synthese.pdf").exists() and (tmp_path / "syn" / "rapport_synthese.html").exists()
    assert pd.read_csv(tmp_path / "k.csv").shape[0] >= 7
    assert history.main(["show", "999"]) == 1  # erreur lisible, pas de trace
    assert history.main(["synthese", "--debut", "2020-01-01", "--fin", "2020-01-07"]) == 1
    assert [i["ok"] for i in history.progress() if i["etape"].startswith("2.")] == [True]


def test_rouge_cli_init_and_score(cfg, tmp_path, capsys):
    from src.evaluation import rouge_eval
    rid = db.save_run(run_pipeline(cfg, "x", D0, D1, "D", "baseline", sample=True))
    refs = tmp_path / "refs"
    rouge_eval.main(["--init", "--run", str(rid), "--refs", str(refs)])
    assert len(list(refs.glob("*.txt"))) == 7
    rouge_eval.main(["--score", "--refs", str(refs)])
    assert "Aucune référence rédigée" in capsys.readouterr().out
    (refs / "2026-11-13.txt").write_text("Sur la période 2026-11-13, le dépôt compte des commits.", encoding="utf-8")
    rouge_eval.main(["--score", "--refs", str(refs)])
    assert "(1 référence(s))" in capsys.readouterr().out and len(db.rouge_history()) == 1


# ------------------------------------------------------------------ CLI run_daily : erreurs lisibles
def test_run_daily_errors_are_readable(capsys):
    from src.run_daily import cli
    assert cli(["--sample", "--days", "3", "--mode", "llm"]) == 1  # pas de clé : échec immédiat
    assert "GEMINI_API_KEY" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli(["--end", "2026-13-45"])  # date invalide -> argparse
    with pytest.raises(SystemExit):
        cli(["--start", "2026-11-10", "--end", "2026-11-01"])
    with pytest.raises(SystemExit):
        cli(["--days", "0"])


def test_auto_mode_without_key_is_baseline(cfg):
    r = run_pipeline(cfg, "x", D0, D1, "D", "auto", sample=True)
    assert r["meta"]["mode"] == "baseline" and r["results"][0]["llm"] is None


# ------------------------------------------------------------------ Gemini simulé (bibliothèque google-genai factice)
@pytest.fixture
def fake_genai(monkeypatch):
    state = {"calls": 0, "fail": None}
    good = fake_llm()

    class APIError(Exception):
        def __init__(self, code):
            super().__init__(f"HTTP {code}")
            self.code = code

    class Models:
        def generate_content(self, model, contents, config):
            state["calls"] += 1
            if state["fail"]:
                code = state["fail"].pop(0)
                if not state["fail"]:
                    state["fail"] = None
                raise APIError(code)
            assert config.kw["response_mime_type"] == "application/json" and config.kw["temperature"] == 0
            return types.SimpleNamespace(text=good(config.kw["system_instruction"], contents))

    class Client:
        def __init__(self, api_key):
            assert api_key == "cle-test"
            self.models = Models()

    gtypes = types.ModuleType("google.genai.types")
    gtypes.GenerateContentConfig = lambda **kw: types.SimpleNamespace(kw=kw)
    genai = types.ModuleType("google.genai")
    genai.Client, genai.types = Client, gtypes
    google = types.ModuleType("google")
    google.genai = genai
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.genai", genai)
    monkeypatch.setitem(sys.modules, "google.genai.types", gtypes)
    monkeypatch.setattr("src.generation.llm_generator.time.sleep", lambda s: None)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-test")
    return state


def test_cli_both_with_simulated_gemini(fake_genai, tmp_path):
    from src.run_daily import main
    r = main(["--sample", "--end", "2026-11-13", "--days", "7", "--mode", "auto", "--out", str(tmp_path), "-q"])
    assert r["run"]["meta"]["mode"] == "both" and r["run_id"] == 1
    assert all(x["llm"] and not x["llm"]["fallback"] for x in r["run"]["results"])
    assert (tmp_path / "rapport_2026-11-13_llm.pdf").exists()
    assert set(db.reports_table(1)["mode"]) == {"baseline", "llm"}


def test_gemini_transient_retry_and_auth_error(fake_genai, cfg):
    from src.generation.llm_generator import LLMUnavailable
    fake_genai["fail"] = [429, 503]  # quota puis surcharge : réessais puis succès
    r = run_pipeline(cfg, "x", D1, D1, "D", "llm", sample=True)
    assert not r["results"][0]["llm"]["fallback"]
    fake_genai["fail"] = [401]  # clé refusée : arrêt immédiat, pas de repli silencieux
    with pytest.raises(LLMUnavailable):
        run_pipeline(cfg, "x", D0, D1, "D", "llm", sample=True)


# ------------------------------------------------------------------ lanceur (exécutable)
def test_launcher_commands(cfg, tmp_path, capsys):
    import launcher
    assert launcher.main(["--help"]) == 0 and "GÉNÉRER DES RAPPORTS" in capsys.readouterr().out
    assert launcher.main(["--selftest"]) == 0 and "SELFTEST OK" in capsys.readouterr().out
    assert launcher.main(["run", "--sample", "--days", "2", "--mode", "baseline", "--out", str(tmp_path), "-q"]) == 0
    assert launcher.main(["hist", "runs"]) == 0 and launcher.main(["progres"]) == 0
    assert launcher.main(["inconnue"]) == 2
    assert launcher.main(["run", "--sample", "--mode", "llm", "--out", str(tmp_path)]) == 1
