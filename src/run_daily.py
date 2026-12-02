"""CLI (équivalent de l'interface). Chaque exécution est enregistrée dans l'historique (data/historique.db).

python -m src.run_daily --sample --days 7 --mode baseline                 démo hors-ligne
python -m src.run_daily --end 2026-11-13 --days 7 --mode both             7 rapports quotidiens réels
python -m src.run_daily --start 2026-10-01 --end 2026-11-15 --freq semaine
python -m src.run_daily --days 1                                          rapport du jour (planification quotidienne)
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

from src import labels as _labels  # noqa: F401  (aide des commandes en français)
from src.config import ROOT, load_config

FREQ_ALIAS = {"d": "D", "jour": "D", "w": "W", "semaine": "W", "m": "M", "mois": "M"}
DEFAULT_SPAN = {"D": 1, "W": 28, "M": 90}


def _date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"date invalide « {s} » (format AAAA-MM-JJ)") from None


def build_parser(cfg: dict) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m src.run_daily",
        description="Génère les rapports d'activité d'un dépôt GitHub (un par jour, semaine ou mois), vérifie chaque "
                    "chiffre et enregistre l'analyse dans l'historique.",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog="exemples :\n" + __doc__.split("\n", 2)[2])
    g = p.add_argument_group("données")
    g.add_argument("--repo", default=cfg["repo"], metavar="PROPRIO/NOM", help=f"dépôt GitHub (défaut : {cfg['repo']})")
    g.add_argument("--sample", action="store_true", help="données fictives : démo sans Internet ni clé")
    g.add_argument("--offline", action="store_true", help="utiliser uniquement les données déjà téléchargées (cache)")
    g.add_argument("--refresh", action="store_true", help="re-télécharger même si la période est déjà en cache")
    g.add_argument("--token", metavar="TOKEN", help="token GitHub (sinon GITHUB_TOKEN dans .env) : évite la limite de 60 requêtes/h")
    g = p.add_argument_group("période")
    g.add_argument("--start", type=_date, metavar="AAAA-MM-JJ", help="premier jour étudié")
    g.add_argument("--end", "--date", dest="end", type=_date, metavar="AAAA-MM-JJ", help="dernier jour étudié (défaut : hier)")
    g.add_argument("--days", type=int, metavar="N", help="nombre de jours jusqu'au dernier jour (si --start absent ; défaut : 1)")
    g.add_argument("--freq", default="jour", choices=sorted(FREQ_ALIAS), metavar="{jour,semaine,mois}",
                   help="un rapport par jour (défaut), semaine ou mois")
    g = p.add_argument_group("rédaction des textes")
    g.add_argument("--mode", default="auto", choices=["baseline", "llm", "both", "auto"],
                   help="baseline = modèle à règles (sans IA) ; llm = Gemini ; both = les deux pour comparer ; "
                        "auto (défaut) = les deux si une clé Gemini existe, sinon règles")
    g.add_argument("--api-key", metavar="CLE", help="clé Gemini (sinon GEMINI_API_KEY dans .env)")
    g.add_argument("--model", metavar="NOM", help="modèle Gemini (défaut : GEMINI_MODEL ou config.yaml)")
    g.add_argument("--seed", type=int, default=cfg["seed"], metavar="N", help=f"graine aléatoire, pour des résultats reproductibles (défaut : {cfg['seed']})")
    g = p.add_argument_group("sortie")
    g.add_argument("--out", default="reports", metavar="DOSSIER", help="dossier des rapports (défaut : reports/)")
    g.add_argument("--sans-historique", action="store_true", help="ne pas enregistrer l'analyse dans l'historique")
    g.add_argument("--json", action="store_true", help="afficher le résultat en JSON (pour un script)")
    g.add_argument("-q", "--quiet", action="store_true", help="masquer les messages de progression")
    return p


def main(argv: list[str] | None = None) -> dict:
    cfg = load_config()
    p = build_parser(cfg)
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING if a.quiet else logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        force=True)
    freq = FREQ_ALIAS[a.freq]
    if a.days is not None and a.days < 1:
        p.error("--days doit être >= 1")
    end = a.end or date.today() - timedelta(days=1)
    start = a.start or end - timedelta(days=(a.days or DEFAULT_SPAN[freq]) - 1)
    if start > end:
        p.error("--start doit précéder --end")
    if end > date.today() and not a.sample:
        p.error("--end ne peut pas être dans le futur (données GitHub)")
    out = Path(a.out) if Path(a.out).is_absolute() else ROOT / a.out

    # imports tardifs : --help reste instantané
    from src.evaluation import rouge_eval
    from src.export.bundle import export_all
    from src.pipeline import run_pipeline
    from src.storage import db

    run = run_pipeline(cfg, a.repo, start, end, freq, a.mode, a.seed, token=a.token, offline=a.offline, sample=a.sample,
                       refresh=a.refresh, model=a.model, api_key=a.api_key)
    rid = None if a.sans_historique else db.save_run(run, out)
    res = export_all(run, out)
    if rid is not None:
        db.save_rouge(rid, res["rouge_frames"])
        db.set_folder(rid, out)
    if a.json:
        print(json.dumps({"run_id": rid, "fiabilite": res["hallucination"], "rouge": res["rouge"], "dossier": str(out)},
                         indent=2, ensure_ascii=False, default=str))
    else:
        print_summary(run, res, out, rid, a.mode)
    return {"run": run, "run_id": rid, **res}


def print_summary(run: dict, res: dict, out: Path, rid: int | None, asked: str) -> None:
    """Résumé lisible d'une génération (au lieu du JSON brut ; --json pour celui-ci)."""
    from src import labels as L
    from src.evaluation import rouge_eval
    m, n = run["meta"], len(run["results"])
    line = "=" * 64
    print(f"\n{line}\n {L.APP} - analyse terminée\n{line}")
    print(f"Dépôt        : {m['repo']} · {L.SOURCE.get(m.get('source'), m.get('source', ''))}")
    print(f"Période      : du {m['start']} au {m['end']}, un rapport par {m['freq'].lower()} -> {n} rapport(s)")
    print(f"Rédaction    : {L.GEN.get(m['mode'], m['mode'])}"
          + (" (pas de clé Gemini : modèle à règles seul)" if asked == "auto" and m["mode"] == "baseline" else ""))
    print("Fiabilité des chiffres (chaque nombre du texte comparé aux indicateurs) :")
    for mode, v in res["hallucination"].items():
        extra = f", {v['rapports_fautifs']} rapport(s) sur {v['rapports']} avec erreur" if v["rapports_fautifs"] else ""
        if v.get("sorties_invalides"):
            extra += f", {v['sorties_invalides']} réponse(s) inutilisable(s)"
        if mode == "llm_final" and v.get("replis_baseline"):
            extra += f", {v['replis_baseline']} texte(s) remplacé(s) par les règles"
        print(f"  - {L.FIAB.get(mode, mode):28s}: {L.verdict(v['taux_hallucination_nombres'])} "
              f"({v['nombres']} nombres vérifiés{extra})")
    if res["rouge"]:
        for v, sc in res["rouge"].items():
            print(f"ROUGE        : {L.GEN.get(v, v)} : ROUGE-1 {sc['rouge1']:.3f} · ROUGE-2 {sc['rouge2']:.3f} · ROUGE-L {sc['rougeL']:.3f}")
    else:
        refs = ROOT / "data" / "references"
        if not any(rouge_eval.read_ref(f) for f in refs.glob("*.txt")):
            print("ROUGE        : pas encore de texte de référence (à écrire à la main : python -m src.evaluation.rouge_eval --init)")
        else:
            print("ROUGE        : aucune référence rédigée pour ces périodes")
    print(f"Fichiers     : {out}")
    print("               rapport_synthese.pdf/.html = toute l'étude ; un PDF par période ; evaluation/ = analyses")
    if rid is not None:
        print(f"Historique   : analyse n°{rid} enregistrée  ->  python -m src.history show {rid}")
    print("Ensuite      : noter les textes en aveugle  ->  python -m src.evaluation.human_eval --rate VOTRE_NOM")
    print(line)


def cli(argv: list[str] | None = None) -> int:
    """Point d'entrée avec messages d'erreur lisibles (code de sortie 1) au lieu d'une trace Python."""
    try:
        main(argv)
        return 0
    except KeyboardInterrupt:
        print("\nInterrompu.", file=sys.stderr)
        return 130
    except (ValueError, FileNotFoundError, ConnectionError, RuntimeError, LookupError) as exc:
        from src.labels import explain_error
        what, todo = explain_error(exc)
        print(f"Erreur : {what}\nQue faire : {todo}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(cli())
