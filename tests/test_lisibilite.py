"""Lisibilité : chaque texte doit contraster avec son fond (norme WCAG AA : >= 4,5:1 pour du texte normal),
dans l'interface (y compris si l'utilisateur passe Streamlit en thème sombre), le rapport HTML et le PDF."""
import re

import pytest

from src.config import ROOT


def lum(h: str) -> float:
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def ratio(a: str, b: str) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_ratio_formula():
    assert ratio("#000000", "#ffffff") == pytest.approx(21) and ratio("#777777", "#777777") == pytest.approx(1)


def test_streamlit_theme_is_light_and_contrasted():
    toml = (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    val = dict(re.findall(r'(\w+)\s*=\s*"([^"]+)"', toml))
    assert val["base"] == "light"
    for bg in (val["backgroundColor"], val["secondaryBackgroundColor"]):
        assert ratio(val["textColor"], bg) >= 7
    assert ratio("#ffffff", val["primaryColor"]) >= 4.5  # texte blanc des boutons principaux
    launcher = (ROOT / "launcher.py").read_text(encoding="utf-8")
    assert "--theme.base=light" in launcher and f"--theme.textColor={val['textColor']}" in launcher  # exe et lanceur


def test_app_custom_css_sets_both_background_and_text_color():
    """Un élément qui fixe un fond doit fixer sa couleur de texte (sinon blanc sur clair en thème sombre)."""
    code = (ROOT / "app.py").read_text(encoding="utf-8")
    css = re.search(r'CSS = """(.*?)"""', code, re.S).group(1)
    rules = dict(re.findall(r"([^{}]+)\{([^}]*)\}", css))
    for sel, body in rules.items():
        if "background" in body:
            # la couleur doit s'appliquer à TOUT le texte de l'élément : règle elle-même, ou « élément * »
            text = [b for s2, b in rules.items() if s2.strip() in (sel.strip(), sel.strip() + " *")]
            colors_ = re.findall(r"(?<!-)color:(#[0-9a-fA-F]{6})", " ".join(text))
            bg = re.search(r"background:(#[0-9a-fA-F]{6})", body).group(1)
            assert colors_, f"{sel.strip()} : fond {bg} sans couleur de texte"
            for c in colors_:
                assert ratio(c, bg) >= 4.5, f"{sel.strip()} : {c} sur {bg} = {ratio(c, bg):.2f}:1"
    assert "theme=None" in code and 'template="plotly_white"' in code  # graphiques toujours sur fond blanc
    blue, red, green = re.search(r'CHART_BLUE, CHART_RED, CHART_GREEN = "(#\w+)", "(#\w+)", "(#\w+)"', code).groups()
    for c in (blue, red, green):
        assert ratio(c, "#ffffff") >= 4.5


def test_html_report_colors():
    tpl = (ROOT / "src" / "export" / "templates" / "report.html.j2").read_text(encoding="utf-8")
    assert re.search(r"html\{background:#fff", tpl) and re.search(r"body\{background:#fff", tpl)  # pas de fond transparent
    v = dict(re.findall(r"--(\w+):(#[0-9a-fA-F]{6})", tpl))
    text_colors = {k: v[k] for k in ("p", "a", "g", "b", "w", "m")}
    for name, c in text_colors.items():
        for bg in ("#ffffff", v["l"]):
            assert ratio(c, bg) >= 4.5, f"--{name} {c} sur {bg} : {ratio(c, bg):.2f}:1"
    assert ratio(v["b"], "#fde8e8") >= 4.5          # alertes
    assert ratio("#ffffff", v["p"]) >= 7            # en-têtes de tableau, bandeau
    assert ratio("#cfe0f5", v["p"]) >= 4.5          # sous-titre du bandeau
    assert ratio("#1c2733", "#ffffff") >= 7         # texte courant


def test_pdf_colors():
    from src.export import render
    for c in (render.PRIMARY, render.ACCENT, render.GOOD, render.BAD, render.WARN, render.MUTED):
        for bg in ("#ffffff", render.LIGHT):
            assert ratio(c, bg) >= 4.5, f"{c} sur {bg} : {ratio(c, bg):.2f}:1"
    assert ratio(render.BAD, "#fde8e8") >= 4.5
