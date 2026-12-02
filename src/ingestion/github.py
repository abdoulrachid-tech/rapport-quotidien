"""Ingestion GitHub : pagination, rate limit, retry, cache brut horodaté, idempotence, mode offline."""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from src.anonymize.pseudonymize import pseudonymize
from src.config import ROOT

API = "https://api.github.com"
log = logging.getLogger(__name__)


class RateLimitError(RuntimeError):
    """Limite de l'API GitHub atteinte."""


def _get(url: str, params: dict, token: str | None, ic: dict) -> Any:
    """GET avec retry exponentiel, gestion du rate limit et des erreurs réseau."""
    headers = {"Accept": "application/vnd.github+json"}
    token = token or os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    err: Exception | None = None
    for attempt in range(ic["retries"] + 1):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=ic["timeout_s"])
        except requests.RequestException as exc:
            err = exc
        else:
            if r.status_code == 403 and r.headers.get("X-RateLimit-Remaining") == "0":
                wait = int(r.headers.get("X-RateLimit-Reset", "0")) - time.time()
                if 0 < wait <= ic["max_rate_wait_s"]:
                    log.warning("Rate limit : pause de %.0fs", wait)
                    time.sleep(wait + 1)
                    continue
                raise RateLimitError("Limite de l'API GitHub atteinte : définissez GITHUB_TOKEN.")
            if r.status_code >= 500:
                err = RuntimeError(f"HTTP {r.status_code}")
            else:
                r.raise_for_status()
                return r.json()
        time.sleep(ic["backoff_s"] * 2 ** attempt)
    raise ConnectionError(f"Échec réseau après {ic['retries']} essais : {err}")


def _paginate(url: str, params: dict, token: str | None, ic: dict) -> list[dict]:
    out: list[dict] = []
    for page in range(1, ic["max_pages"] + 1):
        data = _get(url, {**params, "per_page": ic["per_page"], "page": page}, token, ic)
        out += data
        if len(data) < ic["per_page"]:
            break
    return out


def _download(repo: str, start: date, end: date, token: str | None, ic: dict) -> dict:
    s, e = f"{start}T00:00:00Z", f"{end + timedelta(days=1)}T00:00:00Z"
    commits = _paginate(f"{API}/repos/{repo}/commits", {"since": s, "until": e}, token, ic)
    issues = _paginate(f"{API}/repos/{repo}/issues", {"state": "all", "since": s, "sort": "updated"}, token, ic)
    return {
        "repo": repo, "start": str(start), "end": str(end),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        # Minimisation RGPD : seul un pseudonyme est écrit sur disque.
        "commits": {c["sha"]: {"sha": c["sha"], "ts": c["commit"]["author"]["date"],
                               "author": pseudonymize(c["commit"]["author"]["name"])} for c in commits}.values(),
        "issues": {i["number"]: {"number": i["number"], "created": i["created_at"], "closed": i["closed_at"],
                                 "pr": "pull_request" in i,
                                 "merged": (i.get("pull_request") or {}).get("merged_at")} for i in issues}.values(),
    }


def _cache_dir(cfg: dict, repo: str) -> Path:
    return ROOT / cfg["ingestion"]["cache_dir"] / repo.replace("/", "__")


def _find_cache(cdir: Path, start: date, end: date) -> dict | None:
    best: tuple[int, Path] | None = None
    for f in cdir.glob("*_*.json") if cdir.exists() else []:
        try:
            a, b = (date.fromisoformat(x) for x in f.stem.split("_"))
        except ValueError:
            continue
        if a <= start and b >= end and (best is None or (b - a).days < best[0]):
            best = ((b - a).days, f)
    if best is None:
        return None
    try:
        return json.loads(best[1].read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        log.warning("Fichier de cache illisible ignoré : %s", best[1])
        return None


def purge_old_cache(cfg: dict, repo: str) -> int:
    """Supprime les fichiers bruts plus vieux que privacy.retention_days (durée de conservation)."""
    n, limit = 0, datetime.now(timezone.utc) - timedelta(days=cfg["privacy"]["retention_days"])
    for f in _cache_dir(cfg, repo).glob("*_*.json"):
        try:
            fetched = datetime.fromisoformat(json.loads(f.read_text(encoding="utf-8"))["fetched_at"])
        except (json.JSONDecodeError, UnicodeDecodeError, KeyError, ValueError, OSError):
            fetched = datetime.min.replace(tzinfo=timezone.utc)  # fichier corrompu : purgé
        if fetched < limit:
            f.unlink(missing_ok=True)
            n += 1
    return n


def fetch_window(cfg: dict, repo: str, start: date, end: date, token: str | None = None,
                 offline: bool = False, refresh: bool = False) -> dict:
    """Retourne les données brutes (pseudonymisées) de [start, end].

    Idempotent : une même fenêtre écrase le même fichier (pas de doublons, clés sha/number).
    Offline : uniquement le cache. Échec réseau : repli sur le cache s'il existe.
    """
    cdir = _cache_dir(cfg, repo)
    hit = _find_cache(cdir, start, end)
    if hit is not None and not refresh:
        age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(hit["fetched_at"])).total_seconds() / 3600
        if offline or end < date.today() or age_h < cfg["ingestion"]["cache_ttl_hours"]:
            log.info("Cache utilisé (%s -> %s)", hit["start"], hit["end"])
            return hit
    if offline:
        raise FileNotFoundError(f"Mode offline : aucune donnée en cache pour {repo} {start} -> {end}")
    try:
        raw = _download(repo, start, end, token, cfg["ingestion"])
    except (ConnectionError, RateLimitError) as exc:
        if hit is not None:
            log.warning("%s -> repli sur le cache", exc)
            return hit
        raise
    raw["commits"], raw["issues"] = list(raw["commits"]), list(raw["issues"])
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / f"{start}_{end}.json").write_text(json.dumps(raw), encoding="utf-8")
    with (cdir / "fetch_log.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": raw["fetched_at"], "start": raw["start"], "end": raw["end"],
                             "commits": len(raw["commits"]), "issues": len(raw["issues"])}) + "\n")
    return raw


def to_frames(raw: dict, start: date, end: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convertit le brut en DataFrames (UTC naïf) filtrés sur [start, end]."""
    def ts(s: pd.Series) -> pd.Series:
        return pd.to_datetime(s, utc=True).dt.tz_localize(None)

    c = pd.DataFrame(list(raw["commits"]), columns=["sha", "ts", "author"])
    c["ts"] = ts(c["ts"])
    i = pd.DataFrame(list(raw["issues"]), columns=["number", "created", "closed", "pr", "merged"])
    for col in ("created", "closed", "merged"):
        i[col] = ts(i[col])
    i["pr"] = i["pr"].astype(bool)
    lo, hi = pd.Timestamp(start), pd.Timestamp(end) + pd.Timedelta(days=1)
    return c[(c.ts >= lo) & (c.ts < hi)].reset_index(drop=True), i
