"""Schéma de sortie imposé aux générateurs (baseline et LLM) et validation."""
from __future__ import annotations

from typing import Any

OUTPUT_SCHEMA = {"resume": "str", "points_cles": "list[str]", "alertes": "list[str]"}


def validate_output(obj: Any) -> dict:
    """Valide la sortie : exactement resume (str), points_cles et alertes (listes de str)."""
    if not isinstance(obj, dict) or set(obj) != set(OUTPUT_SCHEMA):
        raise ValueError(f"Clés attendues : {sorted(OUTPUT_SCHEMA)}")
    if not isinstance(obj["resume"], str) or not obj["resume"].strip():
        raise ValueError("resume doit être une chaîne non vide")
    for key in ("points_cles", "alertes"):
        if not isinstance(obj[key], list) or not all(isinstance(x, str) for x in obj[key]):
            raise ValueError(f"{key} doit être une liste de chaînes")
    return obj


def to_text(obj: dict) -> str:
    """Texte lisible d'une sortie validée (utilisé pour l'évaluation et l'export)."""
    lines = [obj["resume"]] + [f"- {p}" for p in obj["points_cles"]]
    if obj["alertes"]:
        lines += ["Alertes :"] + [f"- {a}" for a in obj["alertes"]]
    return "\n".join(lines)
