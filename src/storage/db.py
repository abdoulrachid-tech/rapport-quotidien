"""Historique persistant (SQLite, bibliothèque standard) : exécutions, KPI, rapports, ROUGE et notes humaines.

Une exécution (« run ») est enregistrée en entier (JSON) pour pouvoir être rechargée et ré-exportée à l'identique,
et ses éléments sont aussi rangés dans des tables pour être consultés (KPI dans le temps, hallucinations, notes).
Les notes humaines sont rattachées à l'EMPREINTE du texte noté : un texte identique produit par un autre run
(la baseline est déterministe) retrouve automatiquement ses notes. Aucune donnée personnelle n'est stockée :
les KPI sont agrégés et les textes ne citent personne.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from src.config import db_path

SCHEMA_VERSION = 1
CRITERIA = ("clarte", "exactitude", "utilite")
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(cle TEXT PRIMARY KEY, valeur TEXT);
CREATE TABLE IF NOT EXISTS runs(
    id INTEGER PRIMARY KEY AUTOINCREMENT, cree_le TEXT NOT NULL, repo TEXT, source TEXT, debut TEXT, fin TEXT,
    granularite TEXT, mode TEXT, seed INTEGER, modele TEXT, n_periodes INTEGER, dossier TEXT, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kpi(
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, repo TEXT, source TEXT, granularite TEXT,
    periode TEXT, debut TEXT, fin TEXT, nom TEXT, valeur REAL, variation_pct REAL, variation_j7_pct REAL,
    anomalie INTEGER, PRIMARY KEY(run_id, periode, nom));
CREATE TABLE IF NOT EXISTS textes(empreinte TEXT PRIMARY KEY, texte TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rapports(
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, periode TEXT, mode TEXT, empreinte TEXT,
    n_nombres INTEGER, n_non_supportes INTEGER, non_supportes TEXT, taux_hallucination REAL, fidele INTEGER,
    essais INTEGER, repli INTEGER, brut_n_nombres INTEGER, brut_n_non_supportes INTEGER, brut_valide INTEGER,
    PRIMARY KEY(run_id, periode, mode));
CREATE TABLE IF NOT EXISTS rouge(
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, mode TEXT, periode TEXT,
    rouge1 REAL, rouge2 REAL, rougeL REAL, PRIMARY KEY(run_id, mode, periode));
CREATE TABLE IF NOT EXISTS notes(
    empreinte TEXT NOT NULL, evaluateur TEXT NOT NULL,
    clarte INTEGER CHECK(clarte BETWEEN 1 AND 5), exactitude INTEGER CHECK(exactitude BETWEEN 1 AND 5),
    utilite INTEGER CHECK(utilite BETWEEN 1 AND 5), note_le TEXT, PRIMARY KEY(empreinte, evaluateur));
CREATE INDEX IF NOT EXISTS ix_kpi ON kpi(repo, granularite, periode, nom);
CREATE INDEX IF NOT EXISTS ix_rapports_emp ON rapports(empreinte);
"""


def text_hash(text: str) -> str:
    """Empreinte stable d'un texte (espaces normalisés) : clé de réutilisation des notes."""
    return hashlib.sha1(" ".join(str(text).split()).encode("utf-8")).hexdigest()[:16]


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    """Ouvre (et crée si besoin) la base de l'historique."""
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    con.execute("INSERT OR IGNORE INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
    con.commit()
    return con


def _q(sql: str, params: Iterable = (), path: Path | str | None = None) -> pd.DataFrame:
    with closing(connect(path)) as con:
        return pd.read_sql_query(sql, con, params=tuple(params))


# ------------------------------------------------------------------ écriture
def save_run(run: dict, folder: Path | str | None = None, rouge: dict[str, pd.DataFrame] | None = None,
             path: Path | str | None = None) -> int:
    """Enregistre une exécution complète ; retourne son identifiant (aussi écrit dans run['meta']['run_id'])."""
    meta, records, results = run["meta"], run["records"], run["results"]
    with closing(connect(path)) as con, con:
        cur = con.execute(
            "INSERT INTO runs(cree_le, repo, source, debut, fin, granularite, mode, seed, modele, n_periodes, dossier, payload)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (datetime.now().isoformat(timespec="seconds"), meta["repo"], meta.get("source", ""), meta["start"], meta["end"],
             meta["freq"], meta["mode"], int(meta["seed"]), meta.get("model", ""), len(records),
             str(folder) if folder else "", json.dumps(run, ensure_ascii=False, default=str)))
        rid = int(cur.lastrowid)
        for rec in records:
            con.executemany("INSERT INTO kpi VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
                (rid, meta["repo"], meta.get("source", ""), meta["freq"], rec["periode"], rec["debut"], rec["fin"], k["nom"],
                 k["valeur"], k["variation_pct"], k["variation_j7_pct"], int(bool(k["anomalie"]))) for k in rec["kpis"]])
        for res in results:
            for mode in ("baseline", "llm"):
                g = res.get(mode)
                if not g:
                    continue
                emp = text_hash(g["text"])
                con.execute("INSERT OR IGNORE INTO textes VALUES (?,?)", (emp, g["text"]))
                f = g["faithfulness"]
                valid = [a for a in g.get("attempts", []) if a.get("faithfulness")]
                first = valid[0]["faithfulness"] if valid else None
                con.execute("INSERT INTO rapports VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    rid, res["periode"], mode, emp, f["n_total"], len(f["unsupported"]),
                    json.dumps(f["unsupported"], ensure_ascii=False), f["hallucination_rate"], int(f["faithful"]),
                    len(g.get("attempts", [])), int(bool(g.get("fallback"))),
                    first["n_total"] if first else None, len(first["unsupported"]) if first else None,
                    int(first is not None) if mode == "llm" else None))
        for mode, df in (rouge or {}).items():
            con.executemany("INSERT OR REPLACE INTO rouge VALUES (?,?,?,?,?,?)",
                            [(rid, mode, r.periode, r.rouge1, r.rouge2, r.rougeL) for r in df.itertuples()])
    meta["run_id"] = rid
    return rid


def save_rouge(run_id: int, rouge: dict[str, pd.DataFrame], path: Path | str | None = None) -> None:
    """(Re)calcule les scores ROUGE d'une exécution (ex. après rédaction des références)."""
    with closing(connect(path)) as con, con:
        con.execute("DELETE FROM rouge WHERE run_id = ?", (run_id,))
        for mode, df in rouge.items():
            con.executemany("INSERT INTO rouge VALUES (?,?,?,?,?,?)",
                            [(run_id, mode, r.periode, r.rouge1, r.rouge2, r.rougeL) for r in df.itertuples()])


def set_folder(run_id: int, folder: Path | str, path: Path | str | None = None) -> None:
    with closing(connect(path)) as con, con:
        con.execute("UPDATE runs SET dossier = ? WHERE id = ?", (str(folder), run_id))


def delete_run(run_id: int, path: Path | str | None = None) -> bool:
    """Supprime une exécution (les notes humaines, liées aux textes, sont conservées)."""
    with closing(connect(path)) as con, con:
        return con.execute("DELETE FROM runs WHERE id = ?", (run_id,)).rowcount > 0


def save_rating(evaluator: str, text: str, scores: dict[str, int], path: Path | str | None = None) -> str:
    """Enregistre (ou remplace) la note d'un évaluateur pour un texte ; retourne l'empreinte du texte."""
    evaluator = evaluator.strip()
    if not evaluator:
        raise ValueError("Nom d'évaluateur vide.")
    vals = []
    for c in CRITERIA:
        v = int(scores[c])
        if not 1 <= v <= 5:
            raise ValueError(f"{c} doit être un entier de 1 à 5 (reçu {v}).")
        vals.append(v)
    emp = text_hash(text)
    with closing(connect(path)) as con, con:
        con.execute("INSERT OR IGNORE INTO textes VALUES (?,?)", (emp, text))
        con.execute("INSERT OR REPLACE INTO notes VALUES (?,?,?,?,?,?)",
                    (emp, evaluator, *vals, datetime.now().isoformat(timespec="seconds")))
    return emp


def delete_rating(evaluator: str, text: str, path: Path | str | None = None) -> None:
    with closing(connect(path)) as con, con:
        con.execute("DELETE FROM notes WHERE empreinte = ? AND evaluateur = ?", (text_hash(text), evaluator.strip()))


# ------------------------------------------------------------------ lecture
def list_runs(limit: int = 50, repo: str | None = None, path: Path | str | None = None) -> pd.DataFrame:
    """Dernières exécutions (sans le JSON complet)."""
    where, params = ("WHERE repo = ?", [repo]) if repo else ("", [])
    return _q(f"SELECT id, cree_le, repo, source, debut, fin, granularite, mode, n_periodes, seed, modele, dossier "
              f"FROM runs {where} ORDER BY id DESC LIMIT ?", [*params, int(limit)], path)


def last_run_id(path: Path | str | None = None) -> int | None:
    with closing(connect(path)) as con:
        row = con.execute("SELECT MAX(id) FROM runs").fetchone()
    return int(row[0]) if row and row[0] is not None else None


def load_run(run_id: int, path: Path | str | None = None) -> dict:
    """Recharge une exécution complète (mêmes structures que run_pipeline)."""
    with closing(connect(path)) as con:
        row = con.execute("SELECT payload FROM runs WHERE id = ?", (int(run_id),)).fetchone()
    if row is None:
        raise KeyError(f"Analyse n°{run_id} introuvable dans l'historique.")
    run = json.loads(row["payload"])
    run["meta"]["run_id"] = int(run_id)
    return run


def kpi_history(repo: str | None = None, freq: str = "Jour", nom: str | None = None, source: str | None = None,
                path: Path | str | None = None) -> pd.DataFrame:
    """Série temporelle des KPI : pour chaque période, la valeur de l'exécution la plus récente."""
    cond, params = ["granularite = ?"], [freq]
    for col, v in (("repo", repo), ("nom", nom), ("source", source)):
        if v:
            cond.append(f"{col} = ?")
            params.append(v)
    sql = (f"SELECT k.* FROM kpi k JOIN (SELECT repo AS r, periode AS p, nom AS n, MAX(run_id) AS m FROM kpi "
           f"WHERE {' AND '.join(cond)} GROUP BY repo, periode, nom) d ON k.repo = d.r AND k.periode = d.p "
           f"AND k.nom = d.n AND k.run_id = d.m ORDER BY k.repo, k.periode, k.nom")
    df = _q(sql, params, path)
    df["anomalie"] = df["anomalie"].astype(bool)
    return df


def reports_table(run_id: int | None = None, path: Path | str | None = None) -> pd.DataFrame:
    where, params = ("WHERE r.run_id = ?", [run_id]) if run_id else ("", [])
    return _q(f"SELECT r.*, u.repo, u.source, u.granularite FROM rapports r JOIN runs u ON u.id = r.run_id {where} "
              f"ORDER BY r.run_id, r.periode, r.mode", params, path)


def hallucination_history(path: Path | str | None = None) -> pd.DataFrame:
    """Taux d'hallucination par exécution et par mode (baseline, llm_brut = 1re réponse, llm_final)."""
    r = reports_table(path=path)
    rows = []
    for (rid, mode), g in r.groupby(["run_id", "mode"]):
        if mode == "baseline":
            rows.append({"run_id": rid, "mode": "baseline", "rapports": len(g), "nombres": g.n_nombres.sum(),
                         "non_supportes": g.n_non_supportes.sum(), "fautifs": int((g.n_non_supportes > 0).sum()), "replis": 0})
            continue
        brut_ok = g[g.brut_valide == 1]
        rows.append({"run_id": rid, "mode": "llm_brut", "rapports": len(g), "nombres": brut_ok.brut_n_nombres.sum(),
                     "non_supportes": brut_ok.brut_n_non_supportes.sum(),
                     "fautifs": int((brut_ok.brut_n_non_supportes > 0).sum() + (g.brut_valide != 1).sum()),
                     "replis": int(g.repli.sum())})
        rows.append({"run_id": rid, "mode": "llm_final", "rapports": len(g), "nombres": g.n_nombres.sum(),
                     "non_supportes": g.n_non_supportes.sum(), "fautifs": int((g.n_non_supportes > 0).sum()),
                     "replis": int(g.repli.sum())})
    df = pd.DataFrame(rows, columns=["run_id", "mode", "rapports", "nombres", "non_supportes", "fautifs", "replis"])
    if len(df):
        for c in ("rapports", "nombres", "non_supportes", "fautifs", "replis"):
            df[c] = df[c].fillna(0).astype(int)
        df["taux_hallucination_nombres"] = (df.non_supportes / df.nombres.where(df.nombres > 0)).fillna(0).round(4)
        df["taux_rapports_fautifs"] = (df.fautifs / df.rapports).round(4)
    return df


def rouge_history(path: Path | str | None = None) -> pd.DataFrame:
    return _q("SELECT run_id, mode, COUNT(*) AS references_, AVG(rouge1) AS rouge1, AVG(rouge2) AS rouge2, "
              "AVG(rougeL) AS rougeL FROM rouge GROUP BY run_id, mode ORDER BY run_id, mode", path=path)


def ratings(evaluator: str | None = None, path: Path | str | None = None) -> pd.DataFrame:
    """Toutes les notes (avec le texte noté)."""
    where, params = ("WHERE n.evaluateur = ?", [evaluator.strip()]) if evaluator else ("", [])
    return _q(f"SELECT n.*, t.texte FROM notes n JOIN textes t USING(empreinte) {where} ORDER BY n.note_le", params, path)


def ratings_by_hash(evaluator: str, hashes: Iterable[str], path: Path | str | None = None) -> dict[str, dict[str, int]]:
    hs = list(hashes)
    if not hs:
        return {}
    df = _q(f"SELECT * FROM notes WHERE evaluateur = ? AND empreinte IN ({','.join('?' * len(hs))})",
            [evaluator.strip(), *hs], path)
    return {r.empreinte: {c: int(getattr(r, c)) for c in CRITERIA} for r in df.itertuples()}


def evaluators(path: Path | str | None = None) -> list[str]:
    return _q("SELECT DISTINCT evaluateur FROM notes ORDER BY evaluateur", path=path).evaluateur.tolist()


def stats(path: Path | str | None = None) -> dict[str, Any]:
    """Volumes de l'historique (pour l'écran de progression)."""
    with closing(connect(path)) as con:
        one = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
        return {"runs": one("SELECT COUNT(*) FROM runs"), "kpi": one("SELECT COUNT(*) FROM kpi"),
                "rapports": one("SELECT COUNT(*) FROM rapports"), "notes": one("SELECT COUNT(*) FROM notes"),
                "rouge": one("SELECT COUNT(*) FROM rouge")}
