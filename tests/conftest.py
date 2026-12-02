import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import load_config  # noqa: E402
from src.ingestion.github import to_frames  # noqa: E402
from src.ingestion.sample import make_sample  # noqa: E402
from src.kpi.compute import compute_table, to_records  # noqa: E402


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def records(cfg):
    lo, start, end = date(2026, 10, 10), date(2026, 11, 7), date(2026, 11, 13)
    c, i = to_frames(make_sample(lo, end, 42), lo, end)
    return to_records(compute_table(c, i, lo, end, "D", cfg["kpi"]), start, end)


@pytest.fixture(autouse=True)
def isolated_history(tmp_path, monkeypatch):
    """Chaque test utilise sa propre base d'historique (jamais data/historique.db de l'utilisateur)."""
    monkeypatch.setenv("RAPPORT_QUOTIDIEN_DB", str(tmp_path / "historique_test.db"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    yield
