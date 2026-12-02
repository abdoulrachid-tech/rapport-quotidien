import pytest

from src.evaluation.numeric_faithfulness import candidates, check_report


def rec():
    return {"periode": "2026-11-13", "debut": "2026-11-13", "fin": "2026-11-13",
            "kpis": [{"nom": "commits", "libelle": "Commits", "valeur": 16, "unite": "commit(s)", "variation_pct": 23.1,
                      "variation_j7_pct": None, "anomalie": False},
                     {"nom": "delai", "libelle": "D", "valeur": 1234.5, "unite": "j", "variation_pct": None,
                      "variation_j7_pct": None, "anomalie": False}]}


@pytest.mark.parametrize("tok,expected", [("12,5", 12.5), ("1 234,5", 1234.5), ("1,234.5", 1234.5), ("1.234,5", 1234.5), ("42", 42)])
def test_number_formats(tok, expected):
    assert expected in candidates(tok)


def test_ambiguous_thousand_or_decimal():
    assert set(candidates("1,234")) == {1.234, 1234.0}


def test_faithful_text(cfg):
    r = check_report("Le 13 novembre 2026, 16 commits (+23,1 %) ; délai 1 234,5 jours, 1234.5 aussi, J-7 ok.", rec(), cfg)
    assert r["faithful"] and r["pct_verified"] == 100.0


def test_detects_invented_numbers_and_percent(cfg):
    r = check_report("47 commits, hausse de 80 %.", rec(), cfg)
    assert r["unsupported"] == ["47", "80 %"] and r["hallucination_rate"] == 1.0


def test_detects_wrong_dates(cfg):
    r = check_report("Le 2026-11-30, et le 31/02/2026.", rec(), cfg)
    assert len(r["unsupported"]) == 2


def test_percent_must_be_a_variation(cfg):
    assert not check_report("16 %", rec(), cfg)["faithful"]  # 16 est une valeur, pas une variation
