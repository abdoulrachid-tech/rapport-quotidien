"""Point d'entrée unique de l'exécutable (PyInstaller) et du lanceur Python.

Sans argument : ouvre l'interface (Streamlit) dans le navigateur. Avec une sous-commande : ligne de commande.
Aussi utilisable sans exécutable : python launcher.py [commande ...]"""
from __future__ import annotations

import os
import sys

USAGE = """RapportQuotidien - rapports d'activité quotidiens d'un dépôt GitHub, avec vérification des chiffres.

INTERFACE (le plus simple)
  RapportQuotidien                         double-clic : l'application s'ouvre dans le navigateur

GÉNÉRER DES RAPPORTS
  RapportQuotidien run --sample --days 7              essai sur des données fictives (sans Internet ni clé)
  RapportQuotidien run --days 7 --mode both           7 rapports quotidiens réels, règles + Gemini
  RapportQuotidien run --days 1                       le rapport d'hier (utilisé par la tâche planifiée)
  RapportQuotidien run --help                         toutes les options (période, granularité, dépôt...)

CONSULTER L'HISTORIQUE (toutes les analyses sont conservées)
  RapportQuotidien hist runs                          liste des analyses
  RapportQuotidien hist show 3                        détail de l'analyse n°3 (ajoutez --texte pour lire les textes)
  RapportQuotidien hist kpi --nom commits             un indicateur dans le temps
  RapportQuotidien hist hallucination                 fiabilité des chiffres
  RapportQuotidien hist synthese --days 7             rapport de la semaine à partir des analyses quotidiennes
  RapportQuotidien hist --help                        toutes les commandes

ÉVALUER LES TEXTES
  RapportQuotidien eval --rate A                      noter les textes en aveugle (reprise automatique)
  RapportQuotidien eval --accord A B                  accord entre deux évaluateurs et notes moyennes
  RapportQuotidien refs --init   puis   refs --score  textes de référence à écrire, puis scores ROUGE

SUIVI DU PROJET ET VÉRIFICATION
  RapportQuotidien progres                            ce qui est fait / ce qui reste à faire (projet 4)
  RapportQuotidien --selftest                         vérifie que l'installation fonctionne

Les clés (GITHUB_TOKEN, GEMINI_API_KEY, ANON_SALT) se règlent dans le fichier .env à côté de l'application."""


def _pyinstaller_hints() -> None:  # pragma: no cover - jamais appelée : déclare à PyInstaller les modules chargés dynamiquement
    import jinja2, matplotlib, numpy, pandas, plotly.graph_objects, reportlab, requests, sqlite3, yaml  # noqa: E401,F401
    import src.evaluation.hallucination_report, src.evaluation.human_eval, src.evaluation.rouge_eval  # noqa: E401,F401
    import src.export.bundle, src.export.render, src.history, src.ingestion.sample, src.pipeline, src.run_daily  # noqa: E401,F401
    import src.storage.db  # noqa: F401
    import google.genai  # noqa: F401


def selftest() -> int:
    """Chaîne complète hors-ligne dans une base temporaire : ingestion démo, KPI, rapports, historique, notation."""
    import tempfile
    from datetime import date
    from pathlib import Path

    previous = os.environ.get("RAPPORT_QUOTIDIEN_DB")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["RAPPORT_QUOTIDIEN_DB"] = str(Path(tmp) / "selftest.db")  # ne touche pas à l'historique de l'utilisateur
        from src.config import BUNDLE, ROOT, load_config
        from src.evaluation import human_eval
        from src.export.bundle import export_all
        from src.generation.llm_generator import SYSTEM
        from src.pipeline import run_pipeline
        from src.storage import db
        assert "RÈGLES" in SYSTEM, "prompt système introuvable"
        assert (BUNDLE / "app.py").exists() or (ROOT / "app.py").exists(), "app.py introuvable"
        run = run_pipeline(load_config(), "x", date(2026, 11, 7), date(2026, 11, 13), "D", "baseline", sample=True)
        rid = db.save_run(run, Path(tmp) / "reports")
        out = export_all(run, Path(tmp) / "reports")
        _, items = human_eval.run_items(rid)
        human_eval.rate("selftest", items[0], {"clarte": 4, "exactitude": 5, "utilite": 4})
        assert db.load_run(rid)["records"] == run["records"] and human_eval.ratings_for("selftest", items)
        print(f"SELFTEST OK : installation fonctionnelle ({len(out['files'])} fichiers générés sur des données de démo, "
              "historique et notation vérifiés).")
        if previous is None:
            os.environ.pop("RAPPORT_QUOTIDIEN_DB", None)
        else:
            os.environ["RAPPORT_QUOTIDIEN_DB"] = previous
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    from src.config import BUNDLE, ROOT, load_config
    os.chdir(ROOT)  # .env, config.yaml, reports/, data/ se trouvent à côté de l'exécutable
    if args and args[0] in ("-h", "--help", "help", "aide"):
        print(USAGE)
        return 0
    if "--selftest" in args:
        return selftest()
    if args:
        cmd, rest = args[0], args[1:]
        load_config()  # charge .env
        if cmd == "run":
            from src.run_daily import cli
            return cli(rest)
        if cmd in ("hist", "historique", "history"):
            from src.history import main as hist_main
            return hist_main(rest)
        if cmd in ("progres", "progress"):
            from src.history import main as hist_main
            return hist_main(["progres", *rest])
        if cmd == "eval":
            from src.evaluation.human_eval import main as eval_main
            eval_main(rest)
            return 0
        if cmd == "refs":
            from src.evaluation.rouge_eval import main as refs_main
            refs_main(rest)
            return 0
        print(f"Commande inconnue : « {cmd} ». Commandes possibles : run, hist, eval, refs, progres.\n\n{USAGE}", file=sys.stderr)
        return 2
    try:
        from streamlit.web import cli as stcli
    except ImportError:
        print("Streamlit n'est pas installé : pip install -r requirements.txt (ou utilisez les commandes ci-dessous).\n\n" + USAGE,
              file=sys.stderr)
        return 1
    import threading
    import webbrowser
    port = os.environ.get("APP_PORT", "8501")
    if os.environ.get("APP_NO_BROWSER") != "1":
        threading.Timer(3.0, lambda: webbrowser.open(f"http://localhost:{port}")).start()
    app = BUNDLE / "app.py" if (BUNDLE / "app.py").exists() else ROOT / "app.py"
    sys.argv = ["streamlit", "run", str(app), "--global.developmentMode=false", "--server.headless=true",
                f"--server.port={port}", "--server.fileWatcherType=none", "--browser.gatherUsageStats=false",
                "--theme.base=light", "--theme.primaryColor=#1d5fb4", "--theme.backgroundColor=#ffffff",
                "--theme.secondaryBackgroundColor=#eef2f8", "--theme.textColor=#1c2733"]
    return stcli.main()


if __name__ == "__main__":
    sys.exit(main())
