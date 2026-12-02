"""Export HTML (Jinja2) et PDF (reportlab) : cartes d'indicateurs, alertes, synthèses et fiabilité lisibles."""
from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from jinja2 import Environment, FileSystemLoader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.kpi.compute import KPI_META

PRIMARY, ACCENT, GOOD, BAD, WARN, MUTED, LIGHT, LINE = "#1f3a5f", "#1d5fb4", "#2e7d32", "#c62828", "#b45309", "#5b6b7b", "#f2f5fa", "#d5deea"
TONE = {"good": GOOD, "bad": BAD, "neutral": MUTED, "alert": BAD}
GOOD_UP = {"commits", "auteurs_actifs", "issues_fermees", "pr_fusionnees"}
BAD_UP = {"pr_en_attente", "delai_moyen_fermeture"}
MODE_LABEL = {"baseline": "Modèle à règles (baseline)", "llm_brut": "Gemini (IA) - 1re réponse",
              "llm_final": "Gemini (IA) - après vérification"}
LEGEND = [
    "Les cartes résument la période ; les variations comparent à la période précédente (J-1 en mode jour) et à J-7.",
    "Vert : évolution favorable. Rouge : évolution défavorable ou anomalie statistique (valeur très éloignée de la normale récente).",
    "Fiabilité : chaque nombre et chaque date du texte est comparé aux indicateurs calculés ; tout élément introuvable est signalé.",
    "« PR en attente » est un minorant : l'API ne renvoie que les tickets mis à jour depuis la date de début.",
]
_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=True)


def fr(v: Any) -> str:
    """Nombre au format français (virgule décimale)."""
    if v is None:
        return "-"
    f = float(v)
    return str(int(f)) if f.is_integer() else f"{f:.1f}".replace(".", ",")


def fmt_var(v: float | None) -> str:
    return "n/d" if v is None else f"{'+' if v > 0 else ''}{fr(v)} %"


def tone(name: str, v: float | None) -> str:
    """good/bad/neutral selon le sens de la variation et la nature du KPI."""
    if v is None or v == 0:
        return "neutral"
    if name in GOOD_UP:
        return "good" if v > 0 else "bad"
    if name in BAD_UP:
        return "bad" if v > 0 else "good"
    return "neutral"


def _chart(records: list[dict]) -> bytes:
    labels, x = [r["periode"][:10] for r in records], list(range(len(records)))
    get = lambda n: [next(k for k in r["kpis"] if k["nom"] == n) for r in records]
    com = get("commits")
    fig, ax = plt.subplots(figsize=(9, 3.2))
    ax.bar(x, [k["valeur"] for k in com], color=[BAD if k["anomalie"] else ACCENT for k in com], width=0.7, label="Commits (rouge = anomalie)")
    ax.plot(x, [k["valeur"] for k in get("pr_fusionnees")], color=GOOD, marker="o", ms=3, lw=1.6, label="PR fusionnées")
    ax.plot(x, [k["valeur"] for k in get("issues_fermees")], color=WARN, marker="s", ms=3, lw=1.6, label="Issues fermées")
    step = max(1, -(-len(x) // 15))
    ax.set_xticks(x[::step])
    ax.set_xticklabels(labels[::step], rotation=45, ha="right", fontsize=7.5)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="y", alpha=0.25)
    ax.set_ylabel("Nombre", fontsize=8)
    ax.tick_params(axis="y", labelsize=8)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, fontsize=8, frameon=False)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=170)
    plt.close(fig)
    return buf.getvalue()


def _prepare(meta: dict, records: list[dict], results: list[dict], summary: dict | None, view: str) -> dict:
    """Modèle de vue commun au HTML et au PDF."""
    single = len(records) == 1
    kp = lambda r, n: next(k for k in r["kpis"] if k["nom"] == n)
    anomalies = [(r["periode"], k) for r in records for k in r["kpis"] if k["anomalie"] and k["valeur"] is not None]
    cards, table, detail = [], None, []
    if single:
        r = records[0]
        for n, lab in [("commits", "Commits"), ("auteurs_actifs", "Contributeurs"), ("issues_fermees", "Issues fermées"), ("pr_fusionnees", "PR fusionnées")]:
            k = kp(r, n)
            lines = [(fmt_var(k[key]) + sfx, tone(n, k[key])) for key, sfx in (("variation_pct", " vs préc."), ("variation_j7_pct", " vs J-7")) if k[key] is not None]
            if k["anomalie"]:
                lines.append(("Anomalie", "alert"))
            cards.append({"label": lab, "value": fr(k["valeur"]), "lines": lines or [("-", "neutral")], "alert": k["anomalie"]})
        for k in r["kpis"]:
            detail.append({"label": k["libelle"], "value": "n/d" if k["valeur"] is None else f"{fr(k['valeur'])} {k['unite']}",
                           "var": fmt_var(k["variation_pct"]), "var_tone": tone(k["nom"], k["variation_pct"]),
                           "var7": fmt_var(k["variation_j7_pct"]), "var7_tone": tone(k["nom"], k["variation_j7_pct"]),
                           "status": "Anomalie" if k["anomalie"] else "Normal", "alert": k["anomalie"]})
        period = r["periode"]
    else:
        tot = lambda n: sum(kp(r, n)["valeur"] or 0 for r in records)
        cards = [{"label": "Commits (total)", "value": fr(tot("commits")), "lines": [(f"{len(records)} périodes", "neutral")], "alert": False},
                 {"label": "Issues fermées", "value": fr(tot("issues_fermees")), "lines": [("total", "neutral")], "alert": False},
                 {"label": "PR fusionnées", "value": fr(tot("pr_fusionnees")), "lines": [("total", "neutral")], "alert": False},
                 {"label": "Anomalies", "value": str(len(anomalies)), "lines": [("détectées", "bad" if anomalies else "good")], "alert": bool(anomalies)}]
        head = ["Période", "Commits", "Contrib.", "Iss. ouv.", "Iss. ferm.", "PR fus.", "PR att.", "Délai (j)"]
        order = ["commits", "auteurs_actifs", "issues_ouvertes", "issues_fermees", "pr_fusionnees", "pr_en_attente", "delai_moyen_fermeture"]
        rows = [{"cells": [r["periode"]] + [fr(kp(r, n)["valeur"]) if kp(r, n)["valeur"] is not None else "-" for n in order],
                 "anom": [False] + [kp(r, n)["anomalie"] for n in order]} for r in records]
        table = {"head": head, "rows": rows}
        period = f"{meta['start']} au {meta['end']}"
    sections = []
    for res in results:
        blocks = []
        modes = [m for m in ("baseline", "llm") if view in (m, "both") and res.get(m)] or ["baseline"]
        for m in modes:
            out, f = res[m]["output"], res[m]["faithfulness"]
            blocks.append({"titre": "Modèle à règles (baseline)" if m == "baseline" else "Gemini (IA)", "resume": out["resume"],
                           "points": out["points_cles"], "alertes": out["alertes"],
                           "note": "Texte de Gemini remplacé par celui du modèle à règles : ses chiffres n'ont pas passé la vérification." if m == "llm" and res["llm"]["fallback"] else "",
                           "pct": fr(f["pct_verified"]), "n": f["n_total"], "unsupported": f["unsupported"], "ok": f["faithful"], "kind": m})
        sections.append({"periode": res["periode"], "blocks": blocks})
    reliability = [{"mode": MODE_LABEL.get(k, k), "n": int(v["nombres"]), "bad": int(v["non_supportes"]),
                    "taux": fr(round(100 * v["taux_hallucination_nombres"], 1)) + " %", "fautifs": fr(round(100 * v["taux_rapports_fautifs"], 1)) + " %"}
                   for k, v in (summary or {}).items() if "nombres" in v]
    return {"title": "Rapport d'activité", "repo": meta["repo"], "period": period, "single": single, "cards": cards, "table": table,
            "detail": detail, "alerts": [f"{p} : {k['libelle']} - valeur inhabituelle ({fr(k['valeur'])} {k['unite']}) par rapport à la normale récente" for p, k in anomalies],
            "sections": sections, "reliability": reliability, "legend": LEGEND, "meta": meta,
            "footer": f"RapportQuotidien · généré le {meta['generated_at']} · Source : {meta['repo']} · Granularité : {meta['freq']} · Seed {meta['seed']}"
                      + (f" · Analyse n°{meta['run_id']}" if meta.get("run_id") else ""),
            "chart": None if single else _chart(records)}


def render_html(meta: dict, records: list[dict], results: list[dict], summary: dict | None = None, view: str = "both") -> str:
    """Rapport HTML autonome (graphique intégré), imprimable en A4."""
    vm = _prepare(meta, records, results, summary, view)
    vm["chart_b64"] = base64.b64encode(vm["chart"]).decode() if vm["chart"] else None
    return _env.get_template("report.html.j2").render(vm=vm, tone_color=TONE)


# ------------------------------------------------------------------ PDF
def _styles() -> dict[str, ParagraphStyle]:
    b = dict(fontName="Helvetica", textColor=colors.HexColor("#1c2733"))
    return {"title": ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=colors.white),
            "sub": ParagraphStyle("s", fontName="Helvetica", fontSize=11, leading=14, textColor=colors.HexColor("#cfe0f5")),
            "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=colors.HexColor(PRIMARY), spaceBefore=10, spaceAfter=5, keepWithNext=1),
            "h3": ParagraphStyle("h3", fontName="Helvetica-Bold", fontSize=10.5, leading=13, textColor=colors.HexColor(ACCENT), spaceBefore=6, spaceAfter=2, keepWithNext=1),
            "body": ParagraphStyle("b", fontSize=9.5, leading=13.5, **b), "small": ParagraphStyle("sm", fontSize=8, leading=11, **{**b, "textColor": colors.HexColor(MUTED)}),
            "card": ParagraphStyle("c", fontSize=8, leading=11, autoLeading="max", **b), "cell": ParagraphStyle("ce", fontSize=8.5, leading=11, **b)}


def _cards(cards: list[dict], S: dict, W: float) -> Table:
    n, gap = len(cards), 0.35 * cm
    cw = (W - gap * (n - 1)) / n
    row, widths, style = [], [], [("VALIGN", (0, 0), (-1, -1), "TOP")]
    for i, c in enumerate(cards):
        col = len(row)
        lines = "".join(f'<br/><font size="7.5" color="{TONE[t]}">{escape(tx)}</font>' for tx, t in c["lines"])
        row.append(Paragraph(f'<font size="7.5" color="{MUTED}">{escape(c["label"].upper())}</font><br/>'
                             f'<font size="23" color="{BAD if c["alert"] else PRIMARY}"><b>{escape(c["value"])}</b></font>{lines}', S["card"]))
        widths.append(cw)
        style += [("BACKGROUND", (col, 0), (col, 0), colors.HexColor("#fde8e8" if c["alert"] else LIGHT)),
                  ("BOX", (col, 0), (col, 0), 0.8, colors.HexColor(BAD if c["alert"] else LINE)),
                  ("TOPPADDING", (col, 0), (col, 0), 8), ("BOTTOMPADDING", (col, 0), (col, 0), 8),
                  ("LEFTPADDING", (col, 0), (col, 0), 9), ("RIGHTPADDING", (col, 0), (col, 0), 6)]
        if i < n - 1:
            row.append("")
            widths.append(gap)
    t = Table([row], colWidths=widths)
    t.setStyle(TableStyle(style))
    return t


def _box(flowables: list, W: float, bar: str, bg: str) -> Table:
    t = Table([[flowables]], colWidths=[W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)), ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor(bar)),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


def _table(vm: dict, S: dict, W: float) -> Table:
    hdr = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(PRIMARY)), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor(LINE)),
           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(LIGHT)]), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
           ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    if vm["single"]:
        P = lambda txt, c=None, bold=False: Paragraph((f'<font color="{c}">' if c else "") + ("<b>" if bold else "") + escape(txt) + ("</b>" if bold else "") + ("</font>" if c else ""), S["cell"])
        rows = [["Indicateur", "Valeur", "vs période préc.", "vs J-7", "Statut"]]
        for d in vm["detail"]:
            rows.append([P(d["label"]), P(d["value"], bold=True), P(d["var"], TONE[d["var_tone"]]), P(d["var7"], TONE[d["var7_tone"]]),
                         P(d["status"], BAD if d["alert"] else GOOD, True)])
        t = Table(rows, colWidths=[W * f for f in (0.38, 0.2, 0.17, 0.12, 0.13)], repeatRows=1)
        t.setStyle(TableStyle(hdr + [("FONTSIZE", (0, 0), (-1, 0), 8.5)] + [("BACKGROUND", (0, i + 1), (-1, i + 1), colors.HexColor("#fde8e8")) for i, d in enumerate(vm["detail"]) if d["alert"]]))
        return t
    tb = vm["table"]
    rows = [tb["head"]] + [r["cells"] for r in tb["rows"]]
    style = hdr + [("FONTSIZE", (0, 0), (-1, -1), 7.5), ("ALIGN", (1, 0), (-1, -1), "CENTER")]
    for i, r in enumerate(tb["rows"], 1):
        style += [s for j, a in enumerate(r["anom"]) if a for s in (("BACKGROUND", (j, i), (j, i), colors.HexColor("#fde8e8")),
                                                                     ("TEXTCOLOR", (j, i), (j, i), colors.HexColor(BAD)), ("FONTNAME", (j, i), (j, i), "Helvetica-Bold"))]
    t = Table(rows, colWidths=[W * 0.2] + [W * 0.8 / 7] * 7, repeatRows=1)
    t.setStyle(TableStyle(style))
    return t


def _section(sec: dict, S: dict, W: float, single: bool) -> KeepTogether:
    items: list = [] if single else [Paragraph(escape(sec["periode"]), S["h3"])]
    for b in sec["blocks"]:
        bar = GOOD if b["kind"] == "baseline" else ACCENT
        inner: list = [Paragraph(f'<font color="{bar}"><b>{escape(b["titre"].upper())}</b></font>', S["small"]), Spacer(1, 2),
                       Paragraph(escape(b["resume"]), S["body"])]
        inner += [Paragraph(escape(p), S["body"], bulletText="•") for p in b["points"]]
        inner += [Paragraph(f'<font color="{WARN}"><b>Attention :</b></font> ' + escape(a.replace("Anomalie : ", "")), S["body"]) for a in b["alertes"]]
        if b["note"]:
            inner.append(Paragraph(f'<font color="{WARN}">{escape(b["note"])}</font>', S["small"]))
        badge = (f'<font color="{GOOD}">Nombres vérifiés : {b["pct"]} % ({b["n"]} contrôlés)</font>' if b["ok"] else
                 f'<font color="{BAD}">Nombres non supportés : {escape(", ".join(b["unsupported"]))}</font>')
        inner += [Spacer(1, 3), Paragraph(badge, S["small"])]
        items += [_box(inner, W, bar, LIGHT), Spacer(1, 5)]
    return KeepTogether(items)


def render_pdf(target: str | Path | io.BytesIO, meta: dict, records: list[dict], results: list[dict],
               summary: dict | None = None, view: str = "both") -> None:
    """Rapport PDF A4 : bandeau, cartes, alertes, graphique, détail, synthèses, fiabilité, légende."""
    vm = _prepare(meta, records, results, summary, view)
    S, W = _styles(), A4[0] - 3.6 * cm
    band = Table([[Paragraph(vm["title"], S["title"])], [Paragraph(f'{escape(vm["repo"])} · {escape(vm["period"])}', S["sub"])]], colWidths=[W])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(PRIMARY)), ("LEFTPADDING", (0, 0), (-1, -1), 16),
                              ("TOPPADDING", (0, 0), (0, 0), 14), ("BOTTOMPADDING", (0, -1), (-1, -1), 14)]))
    story: list = [band, Spacer(1, 12), _cards(vm["cards"], S, W), Spacer(1, 10)]
    if vm["alerts"]:
        story += [_box([Paragraph(f'<font color="{BAD}"><b>Points d\'attention</b></font>', S["body"])] +
                       [Paragraph(escape(a), S["body"], bulletText="•") for a in vm["alerts"][:12]], W, BAD, "#fde8e8"), Spacer(1, 10)]
    if vm["chart"]:
        story += [Paragraph("Évolution", S["h2"]), Image(io.BytesIO(vm["chart"]), width=W, height=W * 3.2 / 9), Spacer(1, 6)]
    story += [Paragraph("Détail des indicateurs", S["h2"]), _table(vm, S, W), Paragraph("Synthèse rédigée", S["h2"])]
    story += [_section(s, S, W, vm["single"]) for s in vm["sections"]]
    if vm["reliability"]:
        rows = [["Générateur", "Nombres vérifiés", "Introuvables", "Taux d'erreur", "Rapports avec erreur"]] + \
               [[r["mode"], r["n"], r["bad"], r["taux"], r["fautifs"]] for r in vm["reliability"]]
        t = Table(rows, colWidths=[W * 0.34] + [W * 0.165] * 4)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(PRIMARY)), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor(LINE)), ("ALIGN", (1, 0), (-1, -1), "CENTER")]))
        story += [Paragraph("Fiabilité des chiffres", S["h2"]), Paragraph("Chaque nombre du texte est comparé aux indicateurs calculés ; un faible taux d'erreur signifie un texte fiable.", S["small"]), Spacer(1, 4), t]
    story += [Paragraph("Comment lire ce rapport", S["h2"])] + [Paragraph(escape(x), S["small"], bulletText="•") for x in vm["legend"]]

    def footer(canv, doc):
        canv.saveState()
        canv.setStrokeColor(colors.HexColor(LINE))
        canv.line(1.8 * cm, 1.4 * cm, A4[0] - 1.8 * cm, 1.4 * cm)
        canv.setFont("Helvetica", 7.5)
        canv.setFillColor(colors.HexColor(MUTED))
        canv.drawString(1.8 * cm, 0.95 * cm, vm["footer"])
        canv.drawRightString(A4[0] - 1.8 * cm, 0.95 * cm, f"Page {doc.page}")
        canv.restoreState()

    SimpleDocTemplate(str(target) if isinstance(target, Path) else target, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm,
                      topMargin=1.5 * cm, bottomMargin=1.9 * cm, title=vm["title"]).build(story, onFirstPage=footer, onLaterPages=footer)
