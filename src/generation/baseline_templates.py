"""Baseline classique : templates Jinja2 + règles (seuils, formulations conditionnelles)."""
from __future__ import annotations

from jinja2 import Environment, StrictUndefined

from src.generation.schema import validate_output
from src.kpi.compute import kmap


def _fr(v: float | int) -> str:
    """Format français : entiers tels quels, décimaux avec virgule."""
    return str(int(v)) if float(v).is_integer() else f"{v:.1f}".replace(".", ",")


env = Environment(undefined=StrictUndefined, autoescape=False)
env.filters["fr"] = _fr
env.filters["absfr"] = lambda v: _fr(abs(v))

T = {
    "resume": env.from_string("Sur la période {{ r.periode }}, le dépôt compte {{ c.valeur|fr }} commit(s) de {{ a.valeur|fr }} contributeur(s) actif(s)."),
    "stable": env.from_string("L'activité est stable ({{ v|fr }} %) par rapport à la période précédente."),
    "hausse": env.from_string("L'activité est en hausse de {{ v|absfr }} % par rapport à la période précédente."),
    "forte_hausse": env.from_string("L'activité est en nette hausse de {{ v|absfr }} % par rapport à la période précédente."),
    "baisse": env.from_string("L'activité est en baisse de {{ v|absfr }} % par rapport à la période précédente."),
    "forte_baisse": env.from_string("L'activité est en nette baisse de {{ v|absfr }} % par rapport à la période précédente."),
    "point": env.from_string("{{ k.libelle }} : {{ k.valeur|fr }} {{ k.unite }}{% if k.variation_pct is not none %} ({{ '+' if k.variation_pct > 0 else '' }}{{ k.variation_pct|fr }} % vs période précédente{% if k.variation_j7_pct is not none %}, {{ '+' if k.variation_j7_pct > 0 else '' }}{{ k.variation_j7_pct|fr }} % vs J-7{% endif %}){% endif %}."),
    "sans_valeur": env.from_string("{{ k.libelle }} : non calculable (aucune donnée sur la période)."),
    "alerte": env.from_string("Anomalie : {{ k.libelle|lower }} inhabituel ({{ k.valeur|fr }} {{ k.unite }})."),
}


def _trend_key(v: float, kcfg: dict) -> str:
    """Règle de seuils : stable / hausse / forte hausse (et symétriquement)."""
    if abs(v) < kcfg["stable_pct"]:
        return "stable"
    base = "hausse" if v > 0 else "baisse"
    return f"forte_{base}" if abs(v) >= kcfg["strong_pct"] else base


def generate_baseline(record: dict, cfg: dict) -> dict:
    """Génère {resume, points_cles, alertes} à partir du seul enregistrement de KPI."""
    k = kmap(record)
    resume = T["resume"].render(r=record, c=k["commits"], a=k["auteurs_actifs"])
    v = k["commits"]["variation_pct"]
    if v is not None:
        resume += " " + T[_trend_key(v, cfg["kpi"])].render(v=v)
    points = [T["point" if x["valeur"] is not None else "sans_valeur"].render(k=x) for x in record["kpis"]]
    alertes = [T["alerte"].render(k=x) for x in record["kpis"] if x["anomalie"] and x["valeur"] is not None]
    return validate_output({"resume": resume, "points_cles": points, "alertes": alertes})
