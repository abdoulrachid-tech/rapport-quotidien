"""Pseudonymisation (HMAC-SHA256 salé) et détection de données personnelles."""
from __future__ import annotations

import hashlib
import hmac
import os
import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def pseudonymize(value: str, salt: str | None = None) -> str:
    """Remplace un nom/login/email par un pseudonyme stable et non réversible."""
    salt = salt or os.getenv("ANON_SALT", "dev-only-salt")
    digest = hmac.new(salt.encode(), value.strip().lower().encode(), hashlib.sha256).hexdigest()
    return "dev_" + digest[:8]


def scrub_pii(text: str) -> str:
    """Masque les emails d'un texte libre."""
    return EMAIL.sub("[email]", text)


def contains_pii(text: str) -> bool:
    """Vrai si le texte contient un email."""
    return bool(EMAIL.search(text))
