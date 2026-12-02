"""ROUGE-1/2/L (implémentation Unicode-safe) contre des références rédigées à la main."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import pandas as pd


def _tok(t: str) -> list[str]:
    return re.findall(r"\w+", t.lower())


def _f1(p: float, r: float) -> float:
    return 0.0 if p + r == 0 else 2 * p * r / (p + r)


def rouge_n(ref: str, hyp: str, n: int) -> float:
    """F1 ROUGE-N sur n-grammes de mots."""
    def grams(t: list[str]) -> Counter:
        return Counter(tuple(t[i:i + n]) for i in range(len(t) - n + 1))
    r, h = grams(_tok(ref)), grams(_tok(hyp))
    o = sum((r & h).values())
    return _f1(o / max(sum(h.values()), 1), o / max(sum(r.values()), 1))


def rouge_l(ref: str, hyp: str) -> float:
    """F1 ROUGE-L (plus longue sous-séquence commune)."""
    a, b = _tok(ref), _tok(hyp)
    dp = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            dp[i + 1][j + 1] = dp[i][j] + 1 if x == y else max(dp[i][j + 1], dp[i + 1][j])
    return _f1(dp[-1][-1] / max(len(b), 1), dp[-1][-1] / max(len(a), 1))


def ref_path(refs_dir: Path, periode: str) -> Path:
    return refs_dir / (periode.replace("/", "_") + ".txt")


def read_ref(p: Path) -> str:
    """Lit une référence en UTF-8 (avec ou sans BOM) ou, à défaut, cp1252 (Bloc-notes/Windows) ; ignore les lignes '#'."""
    raw = p.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#")).strip()


def evaluate(generated: dict[str, str], refs_dir: Path) -> pd.DataFrame:
    """ROUGE par période pour lesquelles une référence manuscrite existe."""
    rows = []
    for periode, hyp in generated.items():
        p = ref_path(refs_dir, periode)
        ref = read_ref(p) if p.exists() else ""
        if ref:
            rows.append({"periode": periode, "rouge1": rouge_n(ref, hyp, 1), "rouge2": rouge_n(ref, hyp, 2), "rougeL": rouge_l(ref, hyp)})
    return pd.DataFrame(rows, columns=["periode", "rouge1", "rouge2", "rougeL"])


def init_references(records: list[dict], refs_dir: Path) -> None:
    """Crée les fichiers de référence à rédiger À LA MAIN (avec les KPI en commentaire)."""
    refs_dir.mkdir(parents=True, exist_ok=True)
    for r in records:
        p = ref_path(refs_dir, r["periode"])
        if not p.exists():
            p.write_text("# A REDIGER A LA MAIN (supprimer cette ligne et les KPI ci-dessous)\n"
                         + "\n".join("# " + l for l in json.dumps(r, ensure_ascii=False, indent=1).splitlines()), encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    """CLI : --init crée les fichiers de référence à rédiger à la main ; --score recalcule ROUGE d'une exécution."""
    from src.config import ROOT
    from src import labels as L
    ap = argparse.ArgumentParser(prog="python -m src.evaluation.rouge_eval",
                                 description="ROUGE : ressemblance entre les rapports générés et des textes de référence écrits "
                                             "à la main. 1) --init crée un fichier par période à rédiger ; 2) rédigez-les ; "
                                             "3) --score calcule les scores (0 à 1).")
    ap.add_argument("--init", nargs="?", const=str(ROOT / "reports" / "records.json"), metavar="RECORDS_JSON",
                    help="crée un fichier par période (défaut : reports/records.json)")
    ap.add_argument("--score", action="store_true", help="calcule les scores pour une analyse de l'historique")
    ap.add_argument("--run", type=int, metavar="N°", help="numéro d'analyse (défaut : la dernière)")
    ap.add_argument("--refs", default=str(ROOT / "data" / "references"))
    a = ap.parse_args(argv)
    refs = Path(a.refs)
    if a.init is None and not a.score:
        ap.error("donnez --init ou --score")
    if a.init is not None or a.score:
        from src.storage import db
    if a.init is not None:
        if a.run or not Path(a.init).exists():
            rid = a.run or db.last_run_id()
            if rid is None:
                raise SystemExit("Erreur : aucun records.json ni historique ; lancez d'abord une génération.")
            records = db.load_run(rid)["records"]
        else:
            records = json.loads(Path(a.init).read_text(encoding="utf-8"))
        init_references(records, refs)
        print(f"{len(records)} fichier(s) de référence dans {refs} (ceux déjà rédigés ne sont pas modifiés).")
        print("Ouvrez chaque fichier (Bloc-notes), lisez les indicateurs indiqués en commentaire (lignes #), écrivez 3 à 5 "
              "phrases\ncomme si vous rédigiez le rapport vous-même, puis : python -m src.evaluation.rouge_eval --score")
    if a.score:
        from src.export.bundle import rouge_scores
        rid = a.run or db.last_run_id()
        if rid is None:
            raise SystemExit("Erreur : historique vide.")
        run = db.load_run(rid)
        views = ["baseline"] + (["llm"] if run["meta"]["mode"] in ("llm", "both") else [])
        means, frames = rouge_scores(run["results"], views, refs)
        db.save_rouge(rid, frames)
        if not frames:
            print(f"Aucune référence rédigée pour les périodes de l'analyse n°{rid} (fichiers dans {refs}).")
        else:
            print(f"Analyse n°{rid} - ressemblance avec vos références (0 = aucun mot commun, 1 = identique) :")
            for v, sc in means.items():
                print(f"  - {L.GEN.get(v, v):24s}: ROUGE-1 {sc['rouge1']:.3f} · ROUGE-2 {sc['rouge2']:.3f} · "
                      f"ROUGE-L {sc['rougeL']:.3f}  ({len(frames[v])} référence(s))")
            print("ROUGE-1 : mots communs · ROUGE-2 : paires de mots · ROUGE-L : mots dans le même ordre.")


if __name__ == "__main__":
    main()
