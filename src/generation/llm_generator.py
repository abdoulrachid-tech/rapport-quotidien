"""Générateur moderne : Gemini, JSON de KPI en entrée, sortie validée, régénération puis repli baseline."""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from src.anonymize.pseudonymize import contains_pii
from src.evaluation.numeric_faithfulness import check_report
from src.generation.baseline_templates import generate_baseline
from src.generation.schema import to_text, validate_output

log = logging.getLogger(__name__)
SYSTEM = (Path(__file__).parent / "prompts" / "system.txt").read_text(encoding="utf-8")
LLMFn = Callable[[str, str], str]  # (system, user) -> texte JSON


@dataclass
class GenResult:
    """Résultat d'une génération LLM, avec traçabilité des essais et du repli."""
    output: dict
    text: str
    attempts: list[dict] = field(default_factory=list)  # {text, faithfulness, error}
    fallback: bool = False

    @property
    def faithfulness(self) -> dict:
        return self.attempts[-1]["faithfulness"] if self.attempts and not self.fallback else {}


class LLMUnavailable(RuntimeError):
    """Le LLM ne peut pas être utilisé (clé absente, bibliothèque manquante, clé refusée)."""


def _transient(exc: Exception) -> bool:
    """Erreurs temporaires (quota, surcharge, réseau) : on réessaie ; les autres (clé, modèle inconnu) : non."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        return code == 429 or code >= 500
    msg = str(exc).lower()
    return any(s in msg for s in ("429", "resource_exhausted", "unavailable", "timeout", "timed out", "connection", "503", "500"))


def make_gemini_fn(model: str, seed: int, temperature: float, api_key: str | None = None) -> LLMFn:
    """Appel Gemini (palier gratuit), JSON imposé, température 0, seed ; réessais uniquement sur erreurs temporaires.

    Vérifie dès la création que la clé et la bibliothèque sont disponibles (échec immédiat et explicite)."""
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        raise LLMUnavailable("Mode LLM demandé mais aucune clé GEMINI_API_KEY (fichier .env, --api-key ou interface). "
                             "Utilisez --mode baseline, ou --mode auto qui passe en baseline sans clé.")
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise LLMUnavailable("Bibliothèque google-genai absente : pip install google-genai") from exc
    client = genai.Client(api_key=key)

    def call(system: str, user: str) -> str:
        c = types.GenerateContentConfig(system_instruction=system, temperature=temperature, seed=seed,
                                        response_mime_type="application/json", max_output_tokens=2048)
        for i in range(3):
            try:
                r = client.models.generate_content(model=model, contents=user, config=c)
                if not r.text:
                    raise RuntimeError("Réponse vide du LLM")
                return r.text
            except Exception as exc:
                if not _transient(exc):
                    code = getattr(exc, "code", None)
                    if code in (400, 401, 403, 404):
                        raise LLMUnavailable(f"Gemini refuse la requête ({code}) : clé ou modèle « {model} » invalide. {exc}") from exc
                    raise
                if i == 2:
                    raise
                time.sleep(8 * (i + 1))  # quota gratuit : pause puis nouvel essai
        raise RuntimeError("inatteignable")
    return call


def _parse(raw: str) -> dict:
    return validate_output(json.loads(re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()))


def generate_llm(record: dict, cfg: dict, llm_fn: LLMFn) -> GenResult:
    """Génère, vérifie la fidélité numérique, régénère (max_attempts) puis repli automatique sur la baseline."""
    payload = json.dumps(record, ensure_ascii=False)
    if contains_pii(payload):
        raise ValueError("PII détectée dans le JSON : envoi au LLM interdit")
    user, attempts = f"KPI :\n{payload}", []
    for n in range(cfg["generation"]["max_attempts"]):
        try:
            out = _parse(llm_fn(SYSTEM, user))
            text = to_text(out)
            fid = check_report(text, record, cfg)
            attempts.append({"text": text, "faithfulness": fid, "error": None})
            if fid["faithful"]:
                return GenResult(out, text, attempts)
            user = (f"KPI :\n{payload}\n\nTa réponse précédente contenait des nombres ou dates non présents dans le JSON : "
                    f"{fid['unsupported']}. Régénère en n'utilisant que les valeurs fournies.")
        except LLMUnavailable:
            raise  # clé/modèle refusé : inutile de continuer période après période
        except Exception as exc:  # JSON invalide, schéma, erreur réseau/API
            log.warning("Essai %d en échec : %s", n + 1, exc)
            attempts.append({"text": "", "faithfulness": {}, "error": str(exc)})
    base = generate_baseline(record, cfg)
    return GenResult(base, to_text(base), attempts, fallback=True)
