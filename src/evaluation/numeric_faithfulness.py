"""Fidélité numérique : tout nombre, pourcentage ou date du texte doit être supporté par les KPI."""
from __future__ import annotations

import re
from datetime import date, timedelta

MONTHS = {"janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
          "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12}
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b")
FR = re.compile(r"\b(\d{1,2})(?:er)?\s+(" + "|".join(MONTHS) + r")\s+(\d{4})\b", re.I)
YM = re.compile(r"\b(\d{4})-(\d{2})\b")
JREF = re.compile(r"\bJ-\d+\b", re.I)
NUM = re.compile(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?!\d)(?:[.,]\d+)?|\d+(?:[.,]\d+)?")


def candidates(token: str) -> list[float]:
    """Interprétations possibles d'un nombre (formats FR/EN : '1 234,5', '1,234.5', '1.234', '12,5')."""
    t = token.replace("\u00a0", " ").replace("\u202f", " ")
    spaced = " " in t
    t = t.replace(" ", "")
    if "," in t and "." in t:
        dec = "," if t.rfind(",") > t.rfind(".") else "."
        th = "." if dec == "," else ","
        return [float(t.replace(th, "").replace(dec, "."))]
    for sep in ",.":
        if sep in t:
            parts = t.split(sep)
            if len(parts) > 2:
                return [float("".join(parts))]
            if len(parts[1]) == 3 and not spaced and 1 <= len(parts[0]) <= 3:
                return [float(parts[0] + "." + parts[1]), float(parts[0] + parts[1])]  # ambigu
            return [float(parts[0] + "." + parts[1])]
    return [float(t)]


def _extract_dates(text: str) -> tuple[list[tuple[str, object]], str]:
    """Extrait les dates (ISO, JJ/MM/AAAA, '13 novembre 2026', AAAA-MM) et les retire du texte."""
    found: list[tuple[str, object]] = []

    def grab(pat: re.Pattern, build, text: str) -> str:
        def rep(m: re.Match) -> str:
            try:
                found.append((m.group(), build(m)))
            except ValueError:
                found.append((m.group(), None))  # date impossible = non supportée
            return " "
        return pat.sub(rep, text)

    text = grab(ISO, lambda m: date(int(m[1]), int(m[2]), int(m[3])), text)
    text = grab(SLASH, lambda m: date(int(m[3]) + (2000 if int(m[3]) < 100 else 0), int(m[2]), int(m[1])), text)
    text = grab(FR, lambda m: date(int(m[3]), MONTHS[m[2].lower()], int(m[1])), text)
    text = grab(YM, lambda m: (int(m[1]), int(m[2])) if 1 <= int(m[2]) <= 12 else (_ for _ in ()).throw(ValueError()), text)
    return found, text


def allowed_numbers(record: dict) -> tuple[set[float], set[float]]:
    """(valeurs de KPI, variations en %) autorisées, en valeur absolue."""
    values, variations = set(), set()
    for k in record["kpis"]:
        if k["valeur"] is not None:
            values.add(abs(float(k["valeur"])))
        for key in ("variation_pct", "variation_j7_pct"):
            if k[key] is not None:
                variations.add(abs(float(k[key])))
    return values, variations


def _close(c: float, targets: set[float], e: dict) -> bool:
    return any(abs(c - t) <= max(e["tol_abs"], e["tol_rel"] * abs(t)) or c in (round(t), round(t, 1)) for t in targets)


def _date_ok(val: object, lo: date, hi: date) -> bool:
    if val is None:
        return False
    if isinstance(val, date):
        return lo <= val <= hi
    months, d = set(), lo
    while d <= hi:
        months.add((d.year, d.month))
        d += timedelta(days=1)
    return val in months


def check_report(text: str, record: dict, cfg: dict) -> dict:
    """Rapproche chaque nombre/pourcentage/date du texte des KPI (tolérance configurable)."""
    e = cfg["evaluation"]
    lo, hi = date.fromisoformat(record["debut"]) - timedelta(days=7), date.fromisoformat(record["fin"])
    values, variations = allowed_numbers(record)
    ctx = {float(x) for x in e.get("context_numbers", [])}
    bad: list[str] = []
    total = ok = 0
    dates, rest = _extract_dates(text)
    for raw, val in dates:
        total += 1
        if _date_ok(val, lo, hi):
            ok += 1
        else:
            bad.append(raw)
    rest = JREF.sub(" ", rest)
    for m in NUM.finditer(rest):
        pct = bool(re.match(r"\s?%", rest[m.end(): m.end() + 3]))
        targets = variations if pct else values | variations | ctx
        total += 1
        if any(_close(c, targets, e) for c in candidates(m.group())):
            ok += 1
        else:
            bad.append(m.group() + (" %" if pct else ""))
    return {"n_total": total, "n_verified": ok, "pct_verified": round(100 * ok / total, 1) if total else 100.0,
            "unsupported": bad, "hallucination_rate": round(len(bad) / total, 4) if total else 0.0, "faithful": not bad}
