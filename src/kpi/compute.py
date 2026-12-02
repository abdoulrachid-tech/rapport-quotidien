"""KPI par période (jour/semaine/mois), variations, anomalies (z-score robuste MAD ou IQR)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

KPI_META: dict[str, tuple[str, str]] = {
    "commits": ("Commits", "commits"),
    "auteurs_actifs": ("Contributeurs actifs", "contributeur(s)"),
    "issues_ouvertes": ("Issues ouvertes", "issue(s)"),
    "issues_fermees": ("Issues fermées", "issue(s)"),
    "pr_fusionnees": ("PR fusionnées", "PR"),
    "pr_en_attente": ("PR en attente", "PR"),
    "delai_moyen_fermeture": ("Délai moyen de fermeture des issues", "jour(s)"),
}
FREQ = {"Jour": "D", "Semaine": "W", "Mois": "M"}
FREQ_LABEL = {v: k for k, v in FREQ.items()}


@dataclass
class KPITable:
    """Valeurs, variations (vs période précédente et J-7) et drapeaux d'anomalie."""
    values: pd.DataFrame
    var: pd.DataFrame
    var7: pd.DataFrame
    anom: pd.DataFrame
    freq: str


def detect_anomalies(s: pd.Series, method: str = "mad", z: float = 3.5, k: float = 1.5, min_points: int = 7) -> pd.Series:
    """Drapeaux d'anomalie : z-score robuste (MAD, Iglewicz-Hoaglin) ou règle IQR."""
    x = s.astype(float)
    out = pd.Series(False, index=s.index)
    v = x.dropna()
    if len(v) < min_points:
        return out
    if method == "iqr":
        q1, q3 = v.quantile(0.25), v.quantile(0.75)
        iqr = q3 - q1
        return ((x < q1 - k * iqr) | (x > q3 + k * iqr)).fillna(False)
    med = v.median()
    mad = (v - med).abs().median()
    if mad == 0:
        mean_ad = (v - med).abs().mean()
        if mean_ad == 0:
            return out
        score = (x - med) / (1.253314 * mean_ad)
    else:
        score = 0.6745 * (x - med) / mad
    return (score.abs() > z).fillna(False)


def _count(df: pd.DataFrame, col: str, idx: pd.PeriodIndex, freq: str, mask: pd.Series | None = None) -> pd.Series:
    d = df if mask is None else df[mask]
    return d[col].dropna().dt.to_period(freq).value_counts().reindex(idx, fill_value=0).astype(float)


def compute_table(commits: pd.DataFrame, issues: pd.DataFrame, start: date, end: date, freq: str = "D",
                  kcfg: dict | None = None) -> KPITable:
    """Calcule tous les KPI sur [start, end] (incluant la fenêtre d'historique pour variations/anomalies)."""
    kcfg = kcfg or {}
    idx = pd.period_range(pd.Period(start, freq), pd.Period(end, freq), freq=freq)
    t = pd.DataFrame(index=idx, columns=list(KPI_META), dtype=float)
    t["commits"] = _count(commits, "ts", idx, freq)
    t["auteurs_actifs"] = commits.groupby(commits.ts.dt.to_period(freq)).author.nunique().reindex(idx, fill_value=0).astype(float)
    t["issues_ouvertes"] = _count(issues, "created", idx, freq, ~issues.pr)
    t["issues_fermees"] = _count(issues, "closed", idx, freq, ~issues.pr)
    t["pr_fusionnees"] = _count(issues, "merged", idx, freq, issues.pr)
    prs = issues[issues.pr]
    t["pr_en_attente"] = [float(((prs.created <= p.end_time) & (prs.closed.isna() | (prs.closed > p.end_time)) & (prs.merged.isna() | (prs.merged > p.end_time))).sum()) for p in idx]
    closed = issues[(~issues.pr) & issues.closed.notna()]
    delay = (closed.closed - closed.created).dt.total_seconds() / 86400
    t["delai_moyen_fermeture"] = delay.groupby(closed.closed.dt.to_period(freq)).mean().reindex(idx)
    prev = t.shift(1)
    var = ((t - prev) / prev.replace(0, np.nan) * 100).round(1)
    prev7 = t.shift(7) if freq == "D" else prev * np.nan
    var7 = ((t - prev7) / prev7.replace(0, np.nan) * 100).round(1)
    anom = t.apply(lambda s: detect_anomalies(s, kcfg.get("anomaly_method", "mad"), kcfg.get("z_threshold", 3.5),
                                              kcfg.get("iqr_k", 1.5), kcfg.get("min_points", 7)))
    return KPITable(t, var, var7, anom, freq)


def _num(v: Any) -> float | None:
    return None if pd.isna(v) else float(v)


def to_records(kt: KPITable, start: date, end: date) -> list[dict]:
    """Un dictionnaire JSON par période de [start, end] : valeur, unité, période, variation %, anomalie."""
    ps, pe = pd.Period(start, kt.freq), pd.Period(end, kt.freq)
    recs = []
    for p in kt.values.index[(kt.values.index >= ps) & (kt.values.index <= pe)]:
        kpis = []
        for name, (label, unit) in KPI_META.items():
            v = _num(kt.values.at[p, name])
            if v is not None:
                v = round(v, 1) if name == "delai_moyen_fermeture" else int(v)
            kpis.append({"nom": name, "libelle": label, "valeur": v, "unite": unit,
                         "variation_pct": _num(kt.var.at[p, name]), "variation_j7_pct": _num(kt.var7.at[p, name]),
                         "anomalie": bool(kt.anom.at[p, name])})
        d0, d1 = p.start_time.date(), p.end_time.date()
        rec = {"periode": str(p), "granularite": FREQ_LABEL[kt.freq], "debut": d0.isoformat(), "fin": d1.isoformat(),
               "kpis": kpis}
        if kt.freq == "D":
            rec["dates_reference"] = {"j-1": (d0 - timedelta(days=1)).isoformat(), "j-7": (d0 - timedelta(days=7)).isoformat()}
        recs.append(rec)
    return recs


def kmap(record: dict) -> dict[str, dict]:
    """Accès par nom aux KPI d'un enregistrement."""
    return {k["nom"]: k for k in record["kpis"]}


def records_frame(records: list[dict]) -> pd.DataFrame:
    """Tableau (période x KPI) + colonnes d'anomalie, pour graphiques et exports."""
    rows = []
    for r in records:
        row: dict[str, Any] = {"periode": r["periode"]}
        for k in r["kpis"]:
            row[k["nom"]] = k["valeur"]
            row[k["nom"] + "_anomalie"] = k["anomalie"]
            row[k["nom"] + "_var"] = k["variation_pct"]
        rows.append(row)
    return pd.DataFrame(rows)
