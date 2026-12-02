"""RapportQuotidien - configuration (config.yaml + .env) et seed globale."""
from __future__ import annotations

import os
import random
import sys
from pathlib import Path
from typing import Any

import numpy as np
import yaml

FROZEN = getattr(sys, "frozen", False)  # exécutable PyInstaller
# ROOT = dossier de travail modifiable (.env, config.yaml, reports/, data/) ; BUNDLE = ressources embarquées
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
BUNDLE = Path(getattr(sys, "_MEIPASS", ROOT))


def load_env(path: Path = ROOT / ".env") -> None:
    """Charge un fichier .env minimal sans écraser les variables déjà définies."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def load_config(path: Path | None = None) -> dict[str, Any]:
    """Retourne la configuration YAML (après chargement du .env)."""
    load_env()
    path = path or (ROOT / "config.yaml" if (ROOT / "config.yaml").exists() else BUNDLE / "config.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def db_path(cfg: dict | None = None) -> Path:
    """Base SQLite de l'historique : variable RAPPORT_QUOTIDIEN_DB, sinon storage.db de config.yaml (relatif à ROOT)."""
    env = os.getenv("RAPPORT_QUOTIDIEN_DB") or os.getenv("PROJECT4_DB")  # ancien nom accepté
    if env:
        return Path(env)
    rel = ((cfg or {}).get("storage") or {}).get("db", "data/historique.db")
    p = Path(rel)
    return p if p.is_absolute() else ROOT / p


def set_seed(seed: int) -> None:
    """Fixe la seed globale : random, numpy et torch (si installé)."""
    random.seed(seed)
    np.random.seed(seed)
    os.environ["PYTHONHASHSEED"] = str(seed)
    try:
        import torch  # type: ignore
        torch.manual_seed(seed)
    except ImportError:
        pass
