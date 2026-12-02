"""Messages compréhensibles : erreurs expliquées, aide en français, résumés lisibles."""
import json

import pytest

from src import labels as L
from src.generation.llm_generator import LLMUnavailable
from src.ingestion.github import RateLimitError


@pytest.mark.parametrize("exc, mot", [
    (LLMUnavailable("Mode LLM demandé mais aucune clé GEMINI_API_KEY"), "aucune clé"),
    (RateLimitError("limite"), "60 par heure"),
    (FileNotFoundError("Mode offline : aucune donnée en cache pour x"), "cache"),
    (ConnectionError("Échec réseau"), "connexion"),
    (KeyError("Analyse n°9 introuvable dans l'historique."), "introuvable"),
    (RuntimeError("bizarre"), "inattendue"),
])
def test_every_error_has_an_explanation_and_an_action(exc, mot):
    what, todo = L.explain_error(exc)
    assert mot in what.lower() and len(todo) > 20


def test_help_and_argument_errors_are_in_french(capsys):
    from src.run_daily import build_parser
    from src.config import load_config
    p = build_parser(load_config())
    with pytest.raises(SystemExit):
        p.parse_args(["--help"])
    out = capsys.readouterr().out
    assert "utilisation" in out and "afficher cette aide" in out and "rédaction des textes" in out and "usage:" not in out
    with pytest.raises(SystemExit):
        p.parse_args(["--freq", "annee"])
    assert "choix invalide" in capsys.readouterr().err


def test_run_summary_is_readable_and_json_on_request(tmp_path, capsys):
    from src.run_daily import main
    main(["--sample", "--days", "2", "--mode", "baseline", "--out", str(tmp_path), "-q"])
    out = capsys.readouterr().out
    assert "analyse terminée" in out and "aucune erreur de chiffre" in out and "{" not in out
    main(["--sample", "--days", "2", "--mode", "baseline", "--out", str(tmp_path), "-q", "--json"])
    assert json.loads(capsys.readouterr().out)["run_id"] == 2


def test_tables_use_plain_words():
    import pandas as pd
    t = L.fiab_table(pd.DataFrame([{"mode": "llm_brut", "nombres": 10, "non_supportes": 1, "taux_hallucination_nombres": 0.1}]))
    assert list(t.columns) == ["Générateur", "Nombres vérifiés", "Introuvables", "Taux d'erreur"]
    assert t.iloc[0].tolist() == ["Gemini - 1re réponse", 10, 1, "10,0 %"]
    assert L.kappa_words(0.7) == "bon accord" and L.kappa_words(float("nan")).startswith("non calculable")


def test_displayed_tables_have_unique_columns_with_llm_runs(cfg):
    """Régression : l'onglet Historique plantait (« Duplicate column names ») dès qu'une analyse Gemini existait."""
    import pandas as pd
    from datetime import date
    from src.pipeline import faithfulness_summary, run_pipeline
    from src.storage import db
    from tests.test_history_cli import fake_llm
    run = run_pipeline(cfg, "x", date(2026, 11, 7), date(2026, 11, 13), "D", "both", sample=True, llm_fn=fake_llm(bad_first=True))
    db.save_run(run)
    db.save_run(run_pipeline(cfg, "x", date(2026, 11, 7), date(2026, 11, 13), "D", "baseline", sample=True))
    h = db.hallucination_history()
    g = h.groupby("mode")[["rapports", "nombres", "non_supportes", "fautifs", "replis"]].sum().reset_index()
    tables = [L.fiab_table(h), L.fiab_table(h, compact=True), L.fiab_table(g), L.fiab_summary(faithfulness_summary(run["results"])),
              L.runs_table(db.list_runs()), L.runs_table(db.list_runs(), short=True)]
    for t in tables:
        assert not t.columns.duplicated().any(), list(t.columns)
    try:  # ce que fait Streamlit avant d'afficher un tableau
        import pyarrow as pa
        for t in tables:
            pa.Table.from_pandas(t.reset_index(drop=True))
    except ImportError:
        pass
    with pytest.raises(ValueError):
        L._check_unique(pd.DataFrame([[1, 2]], columns=["a", "a"]))


def test_app_uses_only_plotly_charts():
    """Régression : st.bar_chart (Vega-Lite) plante sur un nom de colonne avec apostrophe (« Taux d'erreur »).
    L'interface n'utilise donc que des graphiques Plotly, insensibles aux noms de colonnes."""
    import re
    from src.config import ROOT
    code = (ROOT / "app.py").read_text(encoding="utf-8")
    assert not re.search(r"st\.(bar|line|area|scatter|altair|vega_lite)_chart\(", code)
