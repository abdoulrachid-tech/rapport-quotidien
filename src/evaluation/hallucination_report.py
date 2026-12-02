"""Analyse du taux d'hallucination : tableau, graphiques, exemples d'erreurs."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd


def build_table(results: list[dict]) -> pd.DataFrame:
    """Une ligne par (période, mode). Pour le LLM : 1er essai (brut) et sortie finale (après garde-fou)."""
    rows = []
    for r in results:
        f = r["baseline"]["faithfulness"]
        rows.append({"periode": r["periode"], "mode": "baseline", "n_total": f["n_total"], "n_non_supportes": len(f["unsupported"]),
                     "taux": f["hallucination_rate"], "essais": 0, "repli": False, "invalide": False, "non_supportes": f["unsupported"]})
        if r.get("llm"):
            att = [a for a in r["llm"]["attempts"] if a.get("faithfulness")]
            # 1re réponse exploitable du LLM ; si aucune (JSON invalide, erreur API), la sortie brute est « invalide »
            first = att[0]["faithfulness"] if att else {"n_total": 0, "unsupported": [], "hallucination_rate": 0.0}
            errs = [a["error"] for a in r["llm"]["attempts"] if a.get("error")]
            rows.append({"periode": r["periode"], "mode": "llm_brut", "n_total": first["n_total"], "n_non_supportes": len(first["unsupported"]),
                         "taux": first["hallucination_rate"], "essais": len(r["llm"]["attempts"]), "repli": r["llm"]["fallback"],
                         "invalide": not att, "non_supportes": first["unsupported"] or (["sortie invalide : " + errs[0][:80]] if not att and errs else [])})
            fin = r["llm"]["faithfulness"] or r["baseline"]["faithfulness"]
            rows.append({"periode": r["periode"], "mode": "llm_final", "n_total": fin["n_total"], "n_non_supportes": len(fin["unsupported"]),
                         "taux": fin["hallucination_rate"], "essais": len(r["llm"]["attempts"]), "repli": r["llm"]["fallback"],
                         "invalide": False, "non_supportes": fin["unsupported"]})
    return pd.DataFrame(rows, columns=["periode", "mode", "n_total", "n_non_supportes", "taux", "essais", "repli", "invalide",
                                       "non_supportes"])


def summarize(table: pd.DataFrame) -> pd.DataFrame:
    """Taux global de nombres non supportés et part de rapports fautifs, par mode."""
    g = table.groupby("mode")
    faulty = (table.n_non_supportes > 0) | table.invalide.astype(bool)
    s = pd.DataFrame({"nombres": g.n_total.sum(), "non_supportes": g.n_non_supportes.sum(),
                      "rapports": g.size(), "rapports_fautifs": faulty.groupby(table["mode"]).sum().astype(int),
                      "sorties_invalides": table.invalide.astype(bool).groupby(table["mode"]).sum().astype(int),
                      "replis_baseline": table.repli.astype(bool).groupby(table["mode"]).sum().astype(int)})
    s["taux_hallucination_nombres"] = (s.non_supportes / s.nombres.where(s.nombres > 0)).fillna(0).round(4)
    s["taux_rapports_fautifs"] = (s.rapports_fautifs / s.rapports).round(4)
    return s


def write_report(results: list[dict], out_dir: Path) -> dict:
    """Écrit CSV, graphique PNG et rapport Markdown (tableau + exemples d'erreurs)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    table = build_table(results)
    summ = summarize(table)
    table.drop(columns="non_supportes").to_csv(out_dir / "hallucination_par_rapport.csv", index=False)
    summ.to_csv(out_dir / "hallucination_resume.csv")
    fig, ax = plt.subplots(figsize=(6, 3))
    summ[["taux_hallucination_nombres", "taux_rapports_fautifs"]].plot.bar(ax=ax, color=["#1f3a5f", "#d62728"])
    ax.set_title("Hallucinations numériques par mode"); ax.set_ylim(0, 1); ax.tick_params(axis="x", rotation=0)
    fig.tight_layout(); fig.savefig(out_dir / "hallucination_taux.png", dpi=150); plt.close(fig)
    ex = table[(table.n_non_supportes > 0) | table.invalide.astype(bool)]
    lines = ["# Analyse du taux d'hallucination", "", summ.to_markdown() if _has_tabulate() else summ.to_string(), "",
             "- `taux_hallucination_nombres` : nombres/dates du texte absents des KPI / nombres contrôlés.",
             "- `taux_rapports_fautifs` : part des rapports contenant au moins une erreur (ou une sortie LLM invalide).",
             "- `llm_brut` : 1re réponse du LLM ; `llm_final` : après régénération et repli éventuel sur la baseline.",
             "- `sorties_invalides` : réponses LLM inexploitables (JSON invalide, erreur API) ; `replis_baseline` : rapports",
             "  pour lesquels le texte final est celui de la baseline.", "",
             "## Exemples d'erreurs (nombres/dates non supportés par les KPI)", ""]
    lines += [f"- {r.periode} [{r.mode}] : {r.non_supportes}" for r in ex.head(15).itertuples()] or ["- Aucune erreur détectée."]
    (out_dir / "hallucination.md").write_text("\n".join(lines), encoding="utf-8")
    return summ.to_dict("index")


def _has_tabulate() -> bool:
    try:
        import tabulate  # noqa: F401
        return True
    except ImportError:
        return False
