"""Évaluation humaine en aveugle : clarté, exactitude, utilité (1 à 5), accord inter-évaluateurs (kappa pondéré).

Les notes sont enregistrées dans l'historique (SQLite), rattachées à l'empreinte du texte noté :
- elles sont conservées d'une session à l'autre (reprise possible à tout moment) ;
- un texte identique produit par une autre exécution retrouve ses notes (pas de double saisie) ;
- l'accord et les notes moyennes par générateur se calculent sur une exécution ou sur tout l'historique.
Les fiches CSV (Excel FR ou UTF-8) restent utilisables : export pour noter hors-ligne, puis import.

Ligne de commande :
  python -m src.evaluation.human_eval --rate A [--run ID]            noter dans le terminal (reprise automatique)
  python -m src.evaluation.human_eval --accord A B [--run ID]        kappa pondéré + notes moyennes par générateur
  python -m src.evaluation.human_eval --bilan [--run ID]             notes moyennes (tous évaluateurs)
  python -m src.evaluation.human_eval --export A [--run ID]          fiche CSV à remplir (avec les notes déjà saisies)
  python -m src.evaluation.human_eval --import fiche.csv --evaluateur A   importer une fiche remplie
  python -m src.evaluation.human_eval fiche_A.csv fiche_B.csv        accord entre deux fiches CSV
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
from pathlib import Path

import numpy as np
import pandas as pd

from src import labels as L
from src.config import ROOT
from src.storage import db

CRITERIA = list(db.CRITERIA)
LABELS = {"clarte": "Clarté (lisible, bien construit)", "exactitude": "Exactitude (chiffres et interprétation justes)",
          "utilite": "Utilité (aide à comprendre l'activité)"}
KEY_FILE = "cle_evaluation_humaine.json"
SHEET_FILE = "fiche_evaluation_humaine.csv"
EVAL_DIR = ROOT / "reports" / "evaluation"


# ------------------------------------------------------------------ textes à noter
def build_items(results: list[dict], seed: int = 42) -> list[dict]:
    """Textes à noter, en aveugle et dans un ordre aléatoire reproductible.

    Un texte identique (ex. repli du LLM sur la baseline) n'est présenté qu'une fois ; ses générateurs sont gardés
    dans `modes` pour le calcul des notes moyennes."""
    seen: dict[str, dict] = {}
    for r in results:
        for m in ("baseline", "llm"):
            if r.get(m):
                h = db.text_hash(r[m]["text"])
                if h in seen:
                    if m not in seen[h]["modes"]:
                        seen[h]["modes"].append(m)
                else:
                    seen[h] = {"periode": r["periode"], "modes": [m], "text": r[m]["text"], "empreinte": h}
    items = list(seen.values())
    random.Random(seed).shuffle(items)
    return [{"item_id": i, **it} for i, it in enumerate(items)]


def run_items(run_id: int | None = None) -> tuple[int, list[dict]]:
    """(identifiant, textes) d'une exécution de l'historique (la dernière par défaut)."""
    rid = run_id or db.last_run_id()
    if rid is None:
        raise LookupError("Historique vide : lancez d'abord une génération (python -m src.run_daily ...).")
    run = db.load_run(rid)
    return rid, build_items(run["results"], int(run["meta"]["seed"]))


def ratings_for(evaluator: str, items: list[dict]) -> dict[int, dict[str, int]]:
    """Notes déjà données par l'évaluateur à ces textes (y compris lors d'exécutions précédentes)."""
    by_hash = db.ratings_by_hash(evaluator, [it["empreinte"] for it in items])
    return {it["item_id"]: by_hash[it["empreinte"]] for it in items if it["empreinte"] in by_hash}


def rate(evaluator: str, item: dict, scores: dict[str, int]) -> None:
    db.save_rating(evaluator, item["text"], scores)


# ------------------------------------------------------------------ fiches CSV
def safe_name(evaluator: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", evaluator) or "anonyme"


def make_sheet(results: list[dict], out_dir: Path, seed: int = 42) -> Path:
    """Fiche CSV vierge + clé de correspondance (id -> période, générateurs) pour une notation sur papier/Excel."""
    items = build_items(results, seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    export_sheet(out_dir / SHEET_FILE, items)
    key = {str(it["item_id"]): {"periode": it["periode"], "modes": it["modes"], "empreinte": it["empreinte"]} for it in items}
    (out_dir / KEY_FILE).write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    return out_dir / SHEET_FILE


def export_sheet(path: Path, items: list[dict], ratings: dict[int, dict[str, int]] | None = None) -> Path:
    """Écrit une fiche (item_id, text, clarte, exactitude, utilite) ; les notes connues sont pré-remplies."""
    ratings = ratings or {}
    rows = [{"item_id": it["item_id"], "text": it["text"], **{c: ratings.get(it["item_id"], {}).get(c, "") for c in CRITERIA}}
            for it in items]
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["item_id", "text", *CRITERIA]).to_csv(path, index=False, encoding="utf-8-sig")
    return path


def read_sheet(path: Path) -> pd.DataFrame:
    """Lit une fiche CSV enregistrée par Excel FR (séparateur ';', cp1252) ou en UTF-8 ; détecte le séparateur."""
    for enc in ("utf-8-sig", "cp1252"):
        try:
            df = pd.read_csv(path, sep=None, engine="python", encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError(f"Encodage illisible : {path}")
    missing = {"text", *CRITERIA} - set(df.columns)
    if missing:
        raise ValueError(f"Colonnes manquantes dans {path.name} : {sorted(missing)}")
    return df


def import_sheet(path: Path, evaluator: str) -> int:
    """Importe les lignes complètes d'une fiche remplie dans l'historique ; retourne le nombre de notes importées."""
    df = read_sheet(path).dropna(subset=CRITERIA)
    n = 0
    for r in df.itertuples():
        scores = {}
        for c in CRITERIA:
            v = float(getattr(r, c))
            if not v.is_integer() or not 1 <= v <= 5:
                raise ValueError(f"Ligne {r.Index + 2} : {c} = {v} (entier de 1 à 5 attendu)")
            scores[c] = int(v)
        db.save_rating(evaluator, str(r.text), scores)
        n += 1
    return n


# ------------------------------------------------------------------ statistiques
def quadratic_kappa(a: list[int], b: list[int], k: int = 5) -> float:
    """Kappa de Cohen pondéré quadratique (notes ordinales 1..k). NaN si non défini (aucune variabilité)."""
    o = np.zeros((k, k))
    for i, j in zip(a, b):
        o[int(i) - 1, int(j) - 1] += 1
    if o.sum() == 0:
        return float("nan")
    w = np.array([[(i - j) ** 2 / (k - 1) ** 2 for j in range(k)] for i in range(k)])
    e = np.outer(o.sum(1), o.sum(0)) / o.sum()
    return float(1 - (w * o).sum() / (w * e).sum()) if (w * e).sum() > 0 else float("nan")


def _clean(x):
    """NaN -> None pour un JSON valide."""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    return None if isinstance(x, float) and math.isnan(x) else x


def interpret_kappa(k: float | None) -> str:
    if k is None or (isinstance(k, float) and math.isnan(k)):
        return "non défini"
    return ("désaccord" if k < 0 else "faible" if k < 0.4 else "modéré" if k < 0.6 else "bon" if k < 0.8 else "très bon")


def _modes_of(items: list[dict] | None) -> dict[str, list[str]]:
    """Empreinte -> générateurs (d'après les textes d'une exécution, ou de tout l'historique)."""
    if items is not None:
        return {it["empreinte"]: it["modes"] for it in items}
    r = db.reports_table()
    return r.groupby("empreinte")["mode"].agg(lambda s: sorted(set(s))).to_dict()


def means_by_mode(notes: pd.DataFrame, modes: dict[str, list[str]]) -> dict:
    """Notes moyennes par générateur (un texte commun aux deux générateurs compte pour les deux)."""
    rows = [{"mode": m, **{c: getattr(r, c) for c in CRITERIA}} for r in notes.itertuples() for m in modes.get(r.empreinte, [])]
    if not rows:
        return {}
    df = pd.DataFrame(rows)
    out = df.groupby("mode")[CRITERIA].mean().round(2)
    out["n_notes"] = df.groupby("mode").size()
    return {m: {k: (int(v) if k == "n_notes" else float(v)) for k, v in row.items()} for m, row in out.to_dict("index").items()}


def agreement_db(eval_a: str, eval_b: str, run_id: int | None = None) -> dict:
    """Accord entre deux évaluateurs sur les textes notés par les deux (d'une exécution ou de tout l'historique)."""
    items = run_items(run_id)[1] if run_id else None
    a, b = db.ratings(eval_a), db.ratings(eval_b)
    if items is not None:
        keep = {it["empreinte"] for it in items}
        a, b = a[a.empreinte.isin(keep)], b[b.empreinte.isin(keep)]
    m = a.merge(b, on="empreinte", suffixes=("_a", "_b"))
    if len(m) < 2:
        raise ValueError(f"Pas assez de textes notés par {eval_a} ET {eval_b} ({len(m)}) : il en faut au moins 2.")
    kap = {c: round(quadratic_kappa(m[c + "_a"].tolist(), m[c + "_b"].tolist()), 3) for c in CRITERIA}
    both = pd.concat([a[a.empreinte.isin(m.empreinte)], b[b.empreinte.isin(m.empreinte)]])
    return _clean({"evaluateurs": [eval_a, eval_b], "textes_communs": int(len(m)), "kappa_pondere": kap,
                   "interpretation": {c: interpret_kappa(v) for c, v in kap.items()},
                   "accord_exact_pct": {c: round(100 * float((m[c + "_a"] == m[c + "_b"]).mean()), 1) for c in CRITERIA},
                   "notes_moyennes": means_by_mode(both, _modes_of(items))})


def summary(run_id: int | None = None) -> dict:
    """Notes moyennes par générateur et avancement par évaluateur (une exécution ou tout l'historique)."""
    items = run_items(run_id)[1] if run_id else None
    notes = db.ratings()
    if items is not None:
        notes = notes[notes.empreinte.isin({it["empreinte"] for it in items})]
    prog = notes.groupby("evaluateur").size().to_dict()
    return {"run": run_id or "tout l'historique", "textes_a_noter": len(items) if items is not None else None,
            "notes_par_evaluateur": {k: int(v) for k, v in prog.items()},
            "notes_moyennes": means_by_mode(notes, _modes_of(items))}


def agreement(sheet_a: Path, sheet_b: Path, key: Path | None = None) -> dict:
    """Accord entre deux fiches CSV portant sur les mêmes textes (+ notes moyennes si la clé est fournie)."""
    a, b = read_sheet(sheet_a), read_sheet(sheet_b)
    if len(a) != len(b) or not a["text"].astype(str).equals(b["text"].astype(str)):
        raise ValueError("Les deux fiches ne portent pas sur les mêmes textes (exécutions différentes ?).")
    if a[CRITERIA].isna().any().any() or b[CRITERIA].isna().any().any():
        raise ValueError("Fiche incomplète : tous les textes doivent être notés par les deux évaluateurs.")
    kap = {c: round(quadratic_kappa(a[c].tolist(), b[c].tolist()), 3) for c in CRITERIA}
    res: dict = {"kappa_pondere": kap, "interpretation": {c: interpret_kappa(v) for c, v in kap.items()}}
    if key and key.exists():
        mapping = json.loads(key.read_text(encoding="utf-8"))
        modes = {}
        for t, i in zip(a["text"].astype(str), a["item_id"]):
            v = mapping.get(str(i))
            if v is not None:
                modes[db.text_hash(t)] = v["modes"] if isinstance(v, dict) else [v[1]]  # ancien format [periode, mode]
        notes = pd.concat([pd.DataFrame({"empreinte": [db.text_hash(t) for t in s["text"].astype(str)],
                                         **{c: s[c].astype(float) for c in CRITERIA}}) for s in (a, b)])
        res["notes_moyennes"] = means_by_mode(notes, modes)
    return _clean(res)


# ------------------------------------------------------------------ notation dans le terminal
def rate_cli(evaluator: str, run_id: int | None = None, out_dir: Path = EVAL_DIR, redo: bool = False) -> Path:
    """Notation interactive : reprend là où l'on s'est arrêté, réutilise les notes déjà données au même texte.

    Commandes : 1-5 = note, s = passer ce texte, q = quitter (tout est déjà enregistré)."""
    rid, items = run_items(run_id)
    done = {} if redo else ratings_for(evaluator, items)
    sheet = out_dir / f"notes_{safe_name(evaluator)}_run{rid}.csv"
    todo = len(items) - len(done)
    print(f"Notation en aveugle - analyse n°{rid} : {len(items)} texte(s), {len(done)} déjà noté(s) par {evaluator}"
          + (" (notes reprises ou réutilisées)" if done else "") + f", {todo} à noter.")
    if todo:
        print("Vous ne savez pas qui a écrit chaque texte (règles ou IA) : c'est voulu.")
        print("Pour chaque texte, trois notes de 1 à 5 (" + ", ".join(f"{k} = {v}" for k, v in L.ECHELLE.items()) + ").")
        for name, desc in L.CRITERES.values():
            print(f"  - {name} : {desc}")
        print("Tapez s pour passer un texte, q pour arrêter (tout est enregistré au fur et à mesure).")
    for it in items:
        if it["item_id"] in done:
            continue
        print(f"\n{'-' * 20} Texte {it['item_id'] + 1}/{len(items)} {'-' * 20}\n{it['text']}\n")
        vals: dict[str, int] = {}
        for c in CRITERIA:
            while True:
                s = input(f"  {L.CRITERES[c][0]} (1-5) : ").strip().lower()
                if s in ("q", "s"):
                    break
                if len(s) == 1 and s in "12345":
                    vals[c] = int(s)
                    break
                print("  Réponse attendue : un chiffre de 1 à 5, ou s (passer), ou q (arrêter).")
            if s in ("q", "s"):
                break
        if s == "q":
            break
        if len(vals) == len(CRITERIA):
            rate(evaluator, it, vals)
            done[it["item_id"]] = vals
    export_sheet(sheet, items, done)
    print(f"\n{len(done)}/{len(items)} texte(s) noté(s) par {evaluator}. Notes enregistrées dans l'historique "
          f"(copie Excel : {sheet}).")
    if len(done) < len(items):
        print(f"Pour continuer plus tard : la même commande reprend au premier texte non noté.")
    else:
        print("Terminé. Quand l'autre évaluateur a fini : python -m src.evaluation.human_eval --accord A B")
    return sheet


def print_agreement(res: dict) -> None:
    """Affichage lisible du résultat de agreement_db / agreement."""
    if "textes_communs" in res:
        a, b = res["evaluateurs"]
        print(f"Accord entre {a} et {b} sur {res['textes_communs']} texte(s) notés par les deux :\n")
    rows = [{"Critère": L.CRITERES[c][0], "Kappa": res["kappa_pondere"][c], "Interprétation": L.kappa_words(res["kappa_pondere"][c]),
             **({"Notes identiques": f"{res['accord_exact_pct'][c]} %"} if "accord_exact_pct" in res else {})} for c in CRITERIA]
    print(pd.DataFrame(rows).to_string(index=False))
    print("\n" + L.GLOSSAIRE["Kappa"])
    if res.get("notes_moyennes"):
        print("\nNotes moyennes par rédacteur (sur 5) :")
        print(_means_frame(res["notes_moyennes"]).to_string())


def _means_frame(means: dict) -> pd.DataFrame:
    df = pd.DataFrame(means).T
    df.index = [L.GEN.get(i, i) for i in df.index]
    df["n_notes"] = df["n_notes"].astype(int)
    return df.rename(columns={k: v[0] for k, v in L.CRITERES.items()} | {"n_notes": "Notes"})


def print_summary(res: dict) -> None:
    scope = "toutes les analyses" if res["run"] == "tout l'historique" else f"l'analyse n°{res['run']}"
    print(f"Notation humaine - {scope}" + (f" ({res['textes_a_noter']} textes à noter)" if res.get("textes_a_noter") else ""))
    if not res["notes_par_evaluateur"]:
        print("Aucune note pour l'instant : python -m src.evaluation.human_eval --rate VOTRE_NOM")
        return
    for who, n in res["notes_par_evaluateur"].items():
        print(f"  - {who} : {n} texte(s) noté(s)")
    if res["notes_moyennes"]:
        print("\nNotes moyennes par rédacteur (sur 5, tous évaluateurs) :")
        print(_means_frame(res["notes_moyennes"]).to_string())


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m src.evaluation.human_eval",
                                 description="Notation humaine en aveugle des rapports (clarté, exactitude, utilité de 1 à 5) "
                                             "et accord entre deux évaluateurs. Les notes sont conservées dans l'historique.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("Ligne de commande :")[1])
    ap.add_argument("sheets", nargs="*", help="deux fiches CSV remplies pour calculer l'accord")
    ap.add_argument("--rate", metavar="NOM", help="noter dans le terminal en tant que NOM")
    ap.add_argument("--redo", action="store_true", help="avec --rate : renoter aussi les textes déjà notés")
    ap.add_argument("--accord", nargs=2, metavar=("A", "B"), help="accord entre deux évaluateurs (historique)")
    ap.add_argument("--bilan", action="store_true", help="notes moyennes par générateur")
    ap.add_argument("--export", metavar="NOM", help="écrire la fiche CSV de NOM (notes connues pré-remplies)")
    ap.add_argument("--import", dest="import_", metavar="FICHE", help="importer une fiche CSV remplie")
    ap.add_argument("--evaluateur", help="nom de l'évaluateur pour --import")
    ap.add_argument("--run", type=int, metavar="N°", help="numéro d'analyse (défaut : la dernière ; voir python -m src.history runs)")
    ap.add_argument("--tout", action="store_true", help="avec --accord/--bilan : toutes les analyses")
    ap.add_argument("--json", action="store_true", help="avec --accord/--bilan : résultat en JSON")
    ap.add_argument("--dir", default=str(EVAL_DIR), help="dossier des fiches")
    ap.add_argument("--key", help="clé de correspondance pour deux fiches CSV (défaut : <dir>/" + KEY_FILE + ")")
    a = ap.parse_args(argv)
    out_dir = Path(a.dir)
    scope = None if a.tout else (a.run or db.last_run_id())
    try:
        if a.rate:
            rate_cli(a.rate, a.run, out_dir, a.redo)
        elif a.accord:
            res = agreement_db(a.accord[0], a.accord[1], scope)
            print(json.dumps(res, indent=2, ensure_ascii=False)) if a.json else print_agreement(res)
        elif a.bilan:
            res = summary(scope)
            print(json.dumps(res, indent=2, ensure_ascii=False)) if a.json else print_summary(res)
        elif a.export:
            rid, items = run_items(a.run)
            p = export_sheet(out_dir / f"notes_{safe_name(a.export)}_run{rid}.csv", items, ratings_for(a.export, items))
            print(f"Fiche à remplir (Excel) : {p}\nRemplissez clarte, exactitude, utilite (1 à 5), puis : "
                  f"python -m src.evaluation.human_eval --import \"{p}\" --evaluateur {a.export}")
        elif a.import_:
            if not a.evaluateur:
                ap.error("--import exige --evaluateur NOM")
            print(f"{import_sheet(Path(a.import_), a.evaluateur)} note(s) importée(s) pour {a.evaluateur}.")
        elif len(a.sheets) == 2:
            key = Path(a.key) if a.key else out_dir / KEY_FILE
            res = agreement(Path(a.sheets[0]), Path(a.sheets[1]), key)
            print(json.dumps(res, indent=2, ensure_ascii=False)) if a.json else print_agreement(res)
        else:
            ap.error("choisissez --rate, --accord, --bilan, --export, --import, ou donnez deux fiches CSV")
    except (LookupError, ValueError, KeyError) as exc:
        what, todo = L.explain_error(exc)
        raise SystemExit(f"Erreur : {what}\nQue faire : {todo}") from None


if __name__ == "__main__":
    main()
