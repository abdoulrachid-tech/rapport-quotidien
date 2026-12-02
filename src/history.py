"""Consultation de l'historique persistant (data/historique.db) et suivi de l'avancement du projet 4.

python -m src.history runs                         lister les analyses enregistrées
python -m src.history show 12                      détail d'une analyse (indicateurs, fiabilité, textes)
python -m src.history kpi --nom commits            un indicateur dans le temps (toutes analyses)
python -m src.history hallucination                fiabilité des chiffres, analyse par analyse
python -m src.history rouge                        scores ROUGE enregistrés
python -m src.history notes                        notes humaines moyennes (tout l'historique)
python -m src.history export 12                    refait les PDF/HTML d'une analyse passée
python -m src.history synthese --days 7            rapport de la semaine à partir des analyses quotidiennes
python -m src.history supprimer 12                 supprime une analyse (les notes sont gardées)
python -m src.history progres                      avancement par rapport aux exigences du projet 4
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from src import labels as L
from src.config import ROOT, load_config
from src.storage import db

FREQ_LABELS = {"jour": "Jour", "semaine": "Semaine", "mois": "Mois"}
pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 30)
pd.set_option("display.max_colwidth", 60)


def _print(df: pd.DataFrame, empty: str = "(aucune donnée)") -> None:
    print(empty if df.empty else df.to_string(index=False))


def _out(path: str | None, default: Path) -> Path:
    p = Path(path) if path else default
    return p if p.is_absolute() else ROOT / p


# ------------------------------------------------------------------ commandes
def cmd_runs(a) -> None:
    runs = db.list_runs(a.limit, a.repo)
    if runs.empty:
        return print("L'historique est vide : lancez une analyse (python -m src.run_daily --sample --days 7 pour une démo).")
    print(f"{len(runs)} analyse(s) enregistrée(s), la plus récente en premier :\n")
    _print(L.runs_table(runs, short=not a.complet))
    print("\nDétail d'une analyse : python -m src.history show N°   ·   la refaire en PDF : python -m src.history export N°")


def cmd_show(a) -> None:
    run = db.load_run(a.id)
    m = run["meta"]
    print(f"Analyse n°{a.id} - lancée le {m['generated_at']}")
    print(f"  Dépôt     : {m['repo']} · {L.SOURCE.get(m.get('source'), m.get('source', '?'))}")
    print(f"  Période   : du {m['start']} au {m['end']}, un rapport par {m['freq'].lower()} ({len(run['results'])} rapports)")
    print(f"  Rédaction : {L.GEN.get(m['mode'], m['mode'])} · graine {m['seed']}\n")
    rows = []
    for r in run["results"]:
        k = {x["nom"]: x for x in r["record"]["kpis"]}
        anom = [x["libelle"] for x in r["record"]["kpis"] if x["anomalie"]]
        row = {"Période": r["periode"], "Commits": k["commits"]["valeur"], "PR fusionnées": k["pr_fusionnees"]["valeur"],
               "Valeurs inhabituelles": ", ".join(anom) or "-",
               "Règles": "exact" if r["baseline"]["faithfulness"]["faithful"] else "ERREUR"}
        if r.get("llm"):
            row.update({"Gemini": "exact" if r["llm"]["faithfulness"]["faithful"] else "ERREUR",
                        "Essais IA": len(r["llm"]["attempts"]),
                        "Texte final": "règles (repli)" if r["llm"]["fallback"] else "Gemini"})
        rows.append(row)
    _print(pd.DataFrame(rows))
    h = db.hallucination_history()
    h = h[h.run_id == a.id]
    if len(h):
        print("\nFiabilité des chiffres (nombres du texte retrouvés dans les indicateurs) :")
        _print(L.fiab_table(h.drop(columns="run_id"), compact=True))
    rg = db.rouge_history()
    rg = rg[rg.run_id == a.id]
    if len(rg):
        print("\nRessemblance avec les références écrites à la main (ROUGE, 0 à 1) :")
        _print(L.rouge_table(rg.drop(columns="run_id")))
    if not a.texte:
        print(f"\nPour lire les textes : python -m src.history show {a.id} --texte")
    if a.texte:
        for r in run["results"]:
            for mode in ("baseline", "llm"):
                if r.get(mode):
                    print(f"\n--- {r['periode']} · {L.GEN[mode]} ---\n{r[mode]['text']}")


def cmd_kpi(a) -> None:
    df = db.kpi_history(a.repo, FREQ_LABELS[a.freq], a.nom, a.source)
    if a.debut:
        df = df[df.debut >= a.debut]
    if a.fin:
        df = df[df.fin <= a.fin]
    if df.empty:
        return print("(aucun KPI pour ces critères)")
    from src.kpi.compute import KPI_META
    if a.nom:
        print(f"{KPI_META[a.nom][0]} : {L.KPI_HELP[a.nom]}\n")
        out = df[["repo", "periode", "valeur", "variation_pct", "variation_j7_pct", "anomalie", "run_id"]].copy()
        if out["valeur"].dropna().apply(float.is_integer).all():
            out["valeur"] = out["valeur"].astype("Int64")
        out["anomalie"] = out["anomalie"].map({True: "oui", False: ""})
        out = out.rename(columns={"repo": "Dépôt", "periode": "Période", "valeur": f"Valeur ({KPI_META[a.nom][1]})",
                                  "variation_pct": "Var. période préc. (%)", "variation_j7_pct": "Var. J-7 (%)",
                                  "anomalie": "Inhabituel", "run_id": "Analyse n°"})
    else:
        out = df.pivot_table(index=["repo", "periode"], columns="nom", values="valeur", aggfunc="first").reset_index()
        out.columns.name = None
        for c in out.columns[2:]:
            if out[c].dropna().apply(float.is_integer).all():
                out[c] = out[c].astype("Int64")
        out = out.rename(columns={"repo": "Dépôt", "periode": "Période", **{k: v[0] for k, v in KPI_META.items()}})
    if a.csv:
        p = _out(a.csv, Path("reports/kpi_historique.csv"))
        p.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(p, index=False, encoding="utf-8-sig")
        print("Écrit :", p)
    _print(out)


def cmd_hallucination(a) -> None:
    h = db.hallucination_history()
    if h.empty:
        return print("(aucun rapport dans l'historique)")
    print("Fiabilité des chiffres : chaque nombre/date du texte est cherché dans les indicateurs calculés.")
    print("« Gemini - 1re réponse » = avant toute correction ; « après vérification » = texte finalement retenu.\n")
    _print(L.fiab_table(h, compact=True))
    g = h.groupby("mode")[["rapports", "nombres", "non_supportes", "fautifs", "replis"]].sum()
    g["taux_hallucination_nombres"] = (g.non_supportes / g.nombres.where(g.nombres > 0)).fillna(0).round(4)
    g["taux_rapports_fautifs"] = (g.fautifs / g.rapports).round(4)
    print("\nTotal sur toutes les analyses :")
    _print(L.fiab_table(g.reset_index(), compact=True))
    if a.csv:
        p = _out(a.csv, Path("reports/evaluation/hallucination_historique.csv"))
        p.parent.mkdir(parents=True, exist_ok=True)
        h.to_csv(p, index=False)
        print("Écrit :", p)


def cmd_rouge(a) -> None:
    rg = db.rouge_history()
    if rg.empty:
        return print("Aucun score ROUGE : écrivez des références (python -m src.evaluation.rouge_eval --init), "
                     "puis python -m src.evaluation.rouge_eval --score")
    print("Ressemblance avec les références écrites à la main (0 = aucun mot commun, 1 = identique) :\n")
    _print(L.rouge_table(rg))


def cmd_notes(a) -> None:
    from src.evaluation import human_eval
    human_eval.print_summary(human_eval.summary(a.run))


def _export(run: dict, out: Path, rid: int | None = None) -> dict:
    from src.export.bundle import export_all
    res = export_all(run, out)
    if rid is not None:
        db.save_rouge(rid, res["rouge_frames"])
    return res


def cmd_export(a) -> None:
    run = db.load_run(a.id)
    out = _out(a.out, Path("reports") / "historique" / f"run_{a.id}")
    res = _export(run, out, a.id)
    print(f"{len(res['files'])} fichiers régénérés pour l'analyse n°{a.id} dans {out}\n(rapport_synthese.pdf = toute l'étude)")


def consolidate(repo: str | None, freq: str, start: date, end: date, source: str | None = None) -> dict:
    """Assemble un run à partir de l'historique : pour chaque période de [start, end], le résultat le plus récent."""
    runs = db.list_runs(10_000, repo)
    runs = runs[runs.granularite == freq]
    if source:
        runs = runs[runs.source == source]
    picked: dict[str, tuple[dict, dict, dict]] = {}
    for rid in runs.id:  # du plus récent au plus ancien
        run = db.load_run(int(rid))
        for rec, res in zip(run["records"], run["results"]):
            if rec["periode"] not in picked and start <= date.fromisoformat(rec["debut"]) and date.fromisoformat(rec["fin"]) <= end:
                picked[rec["periode"]] = (rec, res, run["meta"])
    if not picked:
        raise LookupError(f"Aucune période {freq.lower()} entre {start} et {end} dans l'historique"
                          + (f" pour {repo}" if repo else "") + ".")
    keys = sorted(picked)
    metas = [picked[k][2] for k in keys]
    has_llm = any(picked[k][1].get("llm") for k in keys)
    meta = {**metas[-1], "start": picked[keys[0]][0]["debut"], "end": picked[keys[-1]][0]["fin"],
            "mode": "both" if has_llm else "baseline", "repo": metas[-1]["repo"],
            "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"), "consolide_depuis": sorted({m.get("run_id") for m in metas})}
    meta.pop("run_id", None)
    return {"meta": meta, "records": [picked[k][0] for k in keys], "results": [picked[k][1] for k in keys], "history": []}


def cmd_synthese(a) -> None:
    end = a.fin or date.today() - timedelta(days=1)
    start = a.debut or end - timedelta(days=a.days - 1)
    run = consolidate(a.repo, FREQ_LABELS[a.freq], start, end, a.source)
    n = len(run["records"])
    out = _out(a.out, Path("reports") / "historique" / f"synthese_{run['meta']['start']}_{run['meta']['end']}")
    rid = None
    if a.enregistrer:
        run["meta"]["source"] = run["meta"].get("source", "") + "+consolide"
        rid = db.save_run(run, out)
    res = _export(run, out, rid)
    print(f"{n} période(s) consolidée(s) depuis les analyses {run['meta']['consolide_depuis']} -> {out}")
    print(f"(rapport_synthese.pdf = le rapport complet du {run['meta']['start']} au {run['meta']['end']})")
    for mode, v in res["hallucination"].items():
        print(f"  - {L.FIAB.get(mode, mode):28s}: {L.verdict(v['taux_hallucination_nombres'])}")
    if rid:
        print(f"Synthèse enregistrée comme analyse n°{rid}.")


def cmd_supprimer(a) -> None:
    if not a.oui:
        rep = input(f"Supprimer l'analyse n°{a.id} de l'historique ? (o/N) ").strip().lower()
        if rep not in ("o", "oui", "y"):
            return print("Annulé.")
    print(f"Analyse n°{a.id} supprimée (les notes des évaluateurs sont conservées)." if db.delete_run(a.id)
          else f"Analyse n°{a.id} introuvable.")


# ------------------------------------------------------------------ progression (exigences du PDF, projet 4)
def progress() -> list[dict]:
    """Vérifie, à partir de l'historique et des fichiers, chaque exigence du projet 4 et des exigences transversales."""
    cfg = load_config()
    runs = db.list_runs(10_000)
    rep = db.reports_table()
    real = runs[runs.source == "github"]
    items: list[dict] = []

    def add(etape: str, ok: bool, detail: str, action: str = "") -> None:
        items.append({"etape": etape, "ok": bool(ok), "detail": detail, "action": "" if ok else action})

    days = sorted(set(real.cree_le.str[:10])) if len(real) else []
    add("1. Collecte quotidienne automatique (planifiée)", len(days) >= 2,
        f"{len(real)} analyse(s) sur données GitHub réelles, lancées sur {len(days)} jour(s) différents",
        "Lancer une analyse sur GitHub chaque jour : Planifier_rapport_quotidien.bat (Windows), cron ou GitHub Actions")
    st = db.stats()
    add("1. Indicateurs, variations et anomalies", st["kpi"] > 0, f"{st['kpi']} valeurs d'indicateurs enregistrées",
        "python -m src.run_daily --days 7 --mode both")
    nb = int((rep["mode"] == "baseline").sum()) if len(rep) else 0
    add("2. Rapports par modèle à règles (baseline)", nb > 0, f"{nb} rapport(s) produit(s)", "python -m src.run_daily --days 7")
    llm = rep[rep["mode"] == "llm"] if len(rep) else rep
    n_llm_ok = int((llm.repli == 0).sum()) if len(llm) else 0
    add("3. Rapports par IA (Gemini, à partir des seuls indicateurs)", n_llm_ok > 0, f"{len(llm)} rapport(s) Gemini, dont {n_llm_ok} gardé(s) sans remplacement",
        "Ajouter GEMINI_API_KEY dans .env, puis python -m src.run_daily --days 7 --mode both")
    add("4a. Vérification automatique des chiffres", len(rep) > 0, f"{len(rep)} rapport(s) vérifié(s)", "Générer des rapports")
    refs = ROOT / "data" / "references"
    from src.evaluation.rouge_eval import read_ref
    n_refs = sum(1 for f in refs.glob("*.txt") if read_ref(f)) if refs.exists() else 0
    add("4b. ROUGE (références écrites à la main)", n_refs >= 7 and st["rouge"] > 0,
        f"{n_refs} référence(s) rédigée(s), {st['rouge']} score(s) ROUGE enregistrés",
        "python -m src.evaluation.rouge_eval --init ; rédiger data/references/*.txt ; python -m src.evaluation.rouge_eval --score")
    notes = db.ratings()
    per = notes.groupby("evaluateur").size() if len(notes) else pd.Series(dtype=int)
    common = 0
    if len(per) >= 2:
        e = per.sort_values(ascending=False).index[:2]
        common = len(set(notes[notes.evaluateur == e[0]].empreinte) & set(notes[notes.evaluateur == e[1]].empreinte))
    add("4c. Notation humaine (2 évaluateurs, accord kappa)", len(per) >= 2 and common >= 7,
        f"{len(per)} évaluateur(s), {len(notes)} note(s), {common} texte(s) notés par deux évaluateurs",
        "python -m src.evaluation.human_eval --rate A puis --rate B, puis --accord A B")
    dirs = [ROOT / "reports"] + [Path(d) for d in runs.dossier.dropna().unique() if d]
    pdfs = [d / "rapport_synthese.pdf" for d in dirs if (d / "rapport_synthese.pdf").exists()]
    add("5. Rapport final PDF/HTML", bool(pdfs), (f"{len(pdfs)} dossier(s) avec rapport_synthese.pdf/.html" if pdfs
                                                   else "aucun rapport_synthese.pdf"),
        "python -m src.run_daily ... (ou python -m src.history synthese --days 7)")
    seven = False
    if len(real):
        k = db.kpi_history(freq="Jour", source="github", nom="commits")
        for repo, g in k.groupby("repo"):
            ds = sorted(date.fromisoformat(x) for x in g.debut)
            run_len = best = 1
            for x, y in zip(ds, ds[1:]):
                run_len = run_len + 1 if (y - x).days == 1 else 1
                best = max(best, run_len)
            seven = seven or (len(ds) >= 7 and best >= 7)
    add("Livrable : 7 rapports quotidiens sur 7 jours", seven, "7 jours consécutifs de données GitHub réelles"
        + (" disponibles" if seven else " non encore réunis"), "python -m src.run_daily --days 7 --mode both")
    hm = any((d / "evaluation" / "hallucination.md").exists() for d in dirs)
    add("Livrable : analyse du taux d'hallucination", hm and len(llm) > 0,
        ("hallucination.md présent" if hm else "hallucination.md absent") + f", {len(llm)} rapport(s) LLM analysé(s)",
        "Générer en --mode both puis python -m src.history hallucination")
    add("Transverse : classique vs moderne", nb > 0 and n_llm_ok > 0, "baseline et LLM comparés sur les mêmes KPI",
        "--mode both")
    import os
    salt = os.getenv("ANON_SALT", "")
    add("Transverse : anonymisation", bool(salt) and salt not in ("changez-moi-par-une-valeur-secrete", "dev-only-salt"),
        "pseudonymisation HMAC salée" + (" avec un sel personnel" if salt else " avec le sel par défaut"),
        "Définir ANON_SALT (valeur secrète) dans .env")
    files = [ROOT / f for f in ("README.md", "requirements.txt", "environment.yml")]
    add("Transverse : reproductibilité", all(f.exists() for f in files) and "seed" in cfg,
        f"README, requirements, environment.yml, seed={cfg.get('seed')}", "")
    lim = ROOT / "docs" / "RGPD_ethique_limites.md"
    add("Transverse : analyse critique des limites", lim.exists(), "docs/RGPD_ethique_limites.md", "Compléter le document")
    return items


def cmd_progres(a) -> None:
    items = progress()
    if a.json:
        return print(json.dumps(items, indent=2, ensure_ascii=False))
    done = sum(i["ok"] for i in items)
    print(f"Avancement projet 4 : {done}/{len(items)} exigences satisfaites\n")
    for i in items:
        print(f"[{'OK' if i['ok'] else '  '}] {i['etape']}\n       constaté : {i['detail']}")
        if i["action"]:
            print(f"       à faire  : {i['action']}")
    if done < len(items):
        print("\n(Les données de démo ne comptent pas pour les exigences « données GitHub réelles ».)")


# ------------------------------------------------------------------ CLI
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m src.history",
                                 description="Consulter les analyses enregistrées (data/historique.db), les indicateurs dans "
                                             "le temps, la fiabilité des textes, et l'avancement du projet.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="exemples :\n" + __doc__.split("\n\n", 1)[1])
    sp = ap.add_subparsers(dest="cmd", required=True, title="commandes", metavar="COMMANDE")
    p = sp.add_parser("runs", help="lister les analyses enregistrées")
    p.add_argument("--limit", type=int, default=30, help="nombre d'analyses affichées (défaut : 30)")
    p.add_argument("--repo", help="uniquement ce dépôt")
    p.add_argument("--complet", action="store_true", help="afficher aussi la graine, le modèle IA et le dossier")
    p.set_defaults(fn=cmd_runs)
    p = sp.add_parser("show", help="détail d'une analyse : indicateurs, fiabilité, textes")
    p.add_argument("id", type=int)
    p.add_argument("--texte", action="store_true", help="afficher aussi les textes générés")
    p.set_defaults(fn=cmd_show)
    p = sp.add_parser("kpi", help="suivre les indicateurs dans le temps (toutes analyses)")
    p.add_argument("--repo")
    p.add_argument("--freq", default="jour", choices=list(FREQ_LABELS))
    p.add_argument("--nom", choices=list(L.KPI_HELP), help="un seul indicateur, avec ses variations et anomalies")
    p.add_argument("--source", choices=["github", "demo"])
    p.add_argument("--debut", help="AAAA-MM-JJ")
    p.add_argument("--fin", help="AAAA-MM-JJ")
    p.add_argument("--csv", nargs="?", const="reports/kpi_historique.csv", help="exporter en CSV")
    p.set_defaults(fn=cmd_kpi)
    p = sp.add_parser("hallucination", help="fiabilité des chiffres, analyse par analyse")
    p.add_argument("--csv", nargs="?", const="reports/evaluation/hallucination_historique.csv")
    p.set_defaults(fn=cmd_hallucination)
    sp.add_parser("rouge", help="ressemblance avec les références écrites à la main").set_defaults(fn=cmd_rouge)
    p = sp.add_parser("notes", help="notes des évaluateurs humains (moyennes)")
    p.add_argument("--run", type=int, help="uniquement les textes de cette analyse")
    p.set_defaults(fn=cmd_notes)
    p = sp.add_parser("export", help="refaire les PDF/HTML d'une analyse passée")
    p.add_argument("id", type=int)
    p.add_argument("--out", help="dossier (défaut : reports/historique/run_<id>)")
    p.set_defaults(fn=cmd_export)
    p = sp.add_parser("synthese", help="un rapport de la semaine à partir des analyses quotidiennes")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--debut", type=date.fromisoformat)
    p.add_argument("--fin", type=date.fromisoformat)
    p.add_argument("--repo")
    p.add_argument("--freq", default="jour", choices=list(FREQ_LABELS))
    p.add_argument("--source", choices=["github", "demo"])
    p.add_argument("--out")
    p.add_argument("--enregistrer", action="store_true", help="enregistrer la synthèse comme une nouvelle analyse")
    p.set_defaults(fn=cmd_synthese)
    p = sp.add_parser("supprimer", help="supprimer une analyse (les notes sont gardées)")
    p.add_argument("id", type=int)
    p.add_argument("--oui", action="store_true", help="ne pas demander de confirmation")
    p.set_defaults(fn=cmd_supprimer)
    p = sp.add_parser("progres", help="ce qui est fait et ce qui reste à faire pour le projet 4")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_progres)
    return ap


def main(argv: list[str] | None = None) -> int:
    load_config()  # charge .env (ANON_SALT, RAPPORT_QUOTIDIEN_DB ...)
    a = build_parser().parse_args(argv)
    try:
        a.fn(a)
        return 0
    except (KeyError, LookupError, ValueError) as exc:
        what, todo = L.explain_error(exc)
        print(f"Erreur : {what}\nQue faire : {todo}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
