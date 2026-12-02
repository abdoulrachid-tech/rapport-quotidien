import pytest

from src.anonymize.pseudonymize import contains_pii, pseudonymize, scrub_pii
from src.generation.baseline_templates import generate_baseline
from src.generation.schema import to_text, validate_output
from src.evaluation.numeric_faithfulness import check_report


def test_schema_ok_and_ko():
    ok = {"resume": "x", "points_cles": ["a"], "alertes": []}
    assert validate_output(ok) == ok
    for bad in ({"resume": "x"}, {"resume": "", "points_cles": [], "alertes": []},
                {"resume": "x", "points_cles": [1], "alertes": []}, "texte"):
        with pytest.raises(ValueError):
            validate_output(bad)


def test_baseline_is_always_faithful(records, cfg):
    for r in records:
        assert check_report(to_text(generate_baseline(r, cfg)), r, cfg)["faithful"]


def test_pseudonym_stable_and_anonymous():
    a = pseudonymize("Jean Dupont", "s")
    assert a == pseudonymize(" jean dupont ", "s") and "jean" not in a.lower() and a != pseudonymize("Jean Dupont", "autre")


def test_pii_detection():
    assert contains_pii("a@b.fr") and scrub_pii("a@b.fr x") == "[email] x" and not contains_pii("rien")
