"""Interface RapportQuotidien : python -m streamlit run app.py  (toutes les fonctions existent aussi en ligne de commande).

Chaque analyse est enregistrée dans l'historique (data/historique.db) : elle peut être rouverte, ré-exportée,
comparée aux précédentes, et ses textes notés (les notes sont conservées et réutilisées)."""
from __future__ import annotations

import datetime as dt
import io
import os
import tempfile
import zipfile
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from src import history
from src import labels as L
from src.config import ROOT, load_config
from src.evaluation import human_eval, rouge_eval
from src.evaluation.hallucination_report import write_report
from src.export.bundle import export_all, rouge_scores, safe
from src.export.render import render_html, render_pdf
from src.kpi.compute import FREQ, KPI_META, records_frame
from src.pipeline import faithfulness_summary, run_pipeline
from src.storage import db

cfg = load_config()
EVAL_DIR, REFS_DIR, OUT_DIR = ROOT / "reports" / "evaluation", ROOT / "data" / "references", ROOT / "reports"
st.set_page_config(page_title=L.APP, page_icon="📊", layout="wide")
# Chaque élément coloré à la main fixe SON fond ET SA couleur de texte : lisible même si l'utilisateur
# repasse Streamlit en thème sombre (le thème clair par défaut est dans .streamlit/config.toml).
CSS = """<style>.block-container{padding-top:1.4rem}
div[data-testid="stMetric"]{background:#eef2f8;border-left:5px solid #1f3a5f;padding:12px;border-radius:8px}
div[data-testid="stMetric"] *{color:#1f3a5f !important}
.etape{background:#eef2f8;color:#1c2733;border:1px solid #c9d5e6;border-radius:10px;padding:14px;min-height:130px;margin-bottom:8px}
.etape b{color:#1f3a5f}</style>"""
st.markdown(CSS, unsafe_allow_html=True)
CHART_BLUE, CHART_RED, CHART_GREEN = "#1d5fb4", "#c62828", "#2e7d32"


def show_fig(fig: go.Figure) -> None:
    """Graphique toujours sur fond blanc avec texte foncé (indépendant du thème clair/sombre)."""
    fig.update_layout(template="plotly_white", paper_bgcolor="#ffffff", plot_bgcolor="#ffffff",
                      font=dict(color="#1c2733", size=13), title_font=dict(color="#1f3a5f", size=16))
    st.plotly_chart(fig, use_container_width=True, theme=None)
SOURCES = {"GitHub (API)": "Télécharge l'activité réelle du dépôt (Internet nécessaire ; un token GitHub évite la limite de 60 requêtes/heure).",
           "Cache hors-ligne": "Réutilise les données déjà téléchargées pour cette période (aucune connexion nécessaire).",
           "Démo synthétique": "Données fictives mais réalistes, pour essayer l'application sans Internet ni clé."}
GEN_CHOICES = {"Modèle à règles (sans IA)": "baseline", "Gemini (IA générative)": "llm", "Les deux, pour les comparer": "both"}
HAS_TOKEN, HAS_KEY = bool(os.getenv("GITHUB_TOKEN")), bool(os.getenv("GEMINI_API_KEY"))


def views_of(meta: dict) -> list[str]:
    return ["baseline"] + (["llm"] if meta["mode"] in ("llm", "both") else [])


def open_run(run: dict) -> None:
    st.session_state["run"] = run
    st.session_state.pop("zip", None)


def show_error(exc: BaseException) -> None:
    what, todo = L.explain_error(exc)
    st.error(f"**{what}**\n\n👉 {todo}")


def launch(source: str, repo: str, start, end, gran: str, mode: str, seed: int, refresh: bool = False,
           token: str | None = None, key: str | None = None, model: str | None = None) -> None:
    try:
        with st.status("Analyse en cours...", expanded=True) as status:
            st.write("1/3 · Récupération des données et pseudonymisation des contributeurs...")
            st.write("2/3 · Calcul des indicateurs, des variations et des anomalies...")
            st.write("3/3 · Rédaction des rapports et vérification de chaque chiffre...")
            new = run_pipeline(cfg, repo, start, end, FREQ[gran], mode, seed, token or None,
                               offline=source == "Cache hors-ligne", sample=source == "Démo synthétique",
                               refresh=refresh, model=model or None, api_key=key or None)
            db.save_run(new)
            status.update(label=f"Analyse terminée : exécution n°{new['meta']['run_id']}", state="complete", expanded=False)
        open_run(new)
        n = len(new["results"])
        msg = f"✅ {n} rapport(s) {gran.lower() if gran != 'Jour' else 'quotidien(s)'} produit(s) et enregistré(s) dans l'historique."
        if mode != new["meta"]["mode"]:
            msg += " Pas de clé Gemini : seul le modèle à règles a été utilisé."
        st.success(msg + " Parcourez les onglets ci-dessous, de gauche à droite.")
    except Exception as exc:  # message lisible dans l'interface
        show_error(exc)


# ------------------------------------------------------------------ barre latérale : les réglages, étape par étape
with st.sidebar:
    st.header("⚙️ Nouvelle analyse")
    st.markdown("**① D'où viennent les données ?**")
    source = st.radio("Source des données", list(SOURCES), label_visibility="collapsed",
                      help="\n\n".join(f"**{k}** : {v}" for k, v in SOURCES.items()))
    st.caption(SOURCES[source])
    repo = st.text_input("Dépôt GitHub (propriétaire/nom)", cfg["repo"], disabled=source == "Démo synthétique",
                         help="Exemple : scikit-learn/scikit-learn")

    st.markdown("**② Quelle période ?**")
    today = dt.date.today()
    start = st.date_input("Premier jour étudié", today - dt.timedelta(days=7), max_value=today, format="DD/MM/YYYY")
    end = st.date_input("Dernier jour étudié", max(start, today - dt.timedelta(days=1)), min_value=start, max_value=today,
                        format="DD/MM/YYYY", help="Par défaut hier : la journée d'aujourd'hui n'est pas encore terminée.")
    gran = st.radio("Un rapport par", list(FREQ), horizontal=True, format_func=lambda g: g.lower(),
                    help="Jour : un rapport par jour (le livrable du projet demande 7 rapports quotidiens).")
    n_days = (end - start).days + 1
    n_per = {"Jour": n_days, "Semaine": -(-n_days // 7), "Mois": -(-n_days // 30)}[gran]
    st.caption(f"→ environ **{n_per} rapport(s)** sur {n_days} jour(s).")

    st.markdown("**③ Qui rédige les textes ?**")
    gen_label = st.radio("Générateur", list(GEN_CHOICES), index=2 if HAS_KEY else 0, label_visibility="collapsed")
    mode = GEN_CHOICES[gen_label]
    st.caption(L.GEN_DESC[mode])
    with st.expander("🔧 Options avancées"):
        token = st.text_input("Token GitHub", type="password",
                              help="Facultatif si GITHUB_TOKEN est dans .env. Évite la limite de 60 requêtes/heure.")
        key = st.text_input("Clé API Gemini", type="password",
                            help="Facultatif si GEMINI_API_KEY est dans .env. Gratuite sur aistudio.google.com.")
        model = st.text_input("Modèle Gemini", os.getenv("GEMINI_MODEL", cfg["generation"]["llm_model"]))
        seed = int(st.number_input("Graine aléatoire (seed)", value=int(cfg["seed"]), step=1,
                                   help="Même graine + mêmes données = mêmes résultats (reproductibilité)."))
        refresh = st.checkbox("Re-télécharger même si les données sont en cache", disabled=source != "GitHub (API)")
    if mode != "baseline" and not (HAS_KEY or key):
        st.warning("Aucune clé Gemini détectée : ajoutez-la dans « Options avancées » ou dans .env, "
                   "sinon l'analyse s'arrêtera avec un message.")
    if source == "GitHub (API)" and not (HAS_TOKEN or token) and n_days > 14:
        st.info("Sans token GitHub, une longue période peut atteindre la limite de 60 requêtes/heure.")
    go_btn = st.button("🚀 Lancer l'analyse", type="primary", use_container_width=True)
    cli = (f"python -m src.run_daily --start {start} --end {end} --freq {gran.lower()} --mode {mode} --seed {seed}"
           + (" --sample" if source == "Démo synthétique" else " --offline" if source == "Cache hors-ligne" else "")
           + (" --refresh" if refresh else "") + (f" --repo {repo}" if source != "Démo synthétique" and repo != cfg["repo"] else ""))
    with st.expander("💻 Même analyse en ligne de commande"):
        st.code(cli, language="bash")
        st.caption("Avec l'exécutable : remplacez « python -m src.run_daily » par « RapportQuotidien.exe run ».")

    runs_df = db.list_runs(200)
    st.divider()
    st.markdown("**📚 Rouvrir une analyse enregistrée**")
    if runs_df.empty:
        st.caption("Aucune pour l'instant : chaque analyse lancée sera conservée ici.")
    else:
        lab = {int(r.id): f"n°{r.id} · {r.debut} → {r.fin} · {L.GEN.get(r.mode, r.mode)}" for r in runs_df.itertuples()}
        pick = st.selectbox("Analyse", list(lab), format_func=lab.get, label_visibility="collapsed")
        if st.button("📂 Ouvrir", use_container_width=True):
            open_run(db.load_run(pick))

st.title(f"📊 {L.APP}")
st.caption("Transforme l'activité d'un dépôt GitHub en rapports écrits, chaque jour, et vérifie que chaque chiffre est exact.")

if go_btn:
    launch(source, repo, start, end, gran, mode, seed, refresh, token, key, model)


# ------------------------------------------------------------------ blocs réutilisables
def help_box(text: str) -> None:
    st.info(text, icon="ℹ️")


def tab_history() -> None:
    help_box("Toutes les analyses déjà lancées (interface, commande, exécutable, tâche planifiée) sont conservées ici. "
             "Vous pouvez en rouvrir une, suivre un indicateur dans le temps ou assembler un rapport de la semaine.")
    runs = db.list_runs(500)
    if runs.empty:
        st.write("L'historique est vide : lancez une première analyse avec la barre latérale.")
        return
    st.subheader(f"Analyses enregistrées ({len(runs)})")
    st.dataframe(L.runs_table(runs, short=True), use_container_width=True, hide_index=True)
    lab = {int(r.id): f"n°{r.id} · {r.debut} → {r.fin} · {r.granularite} · {L.GEN.get(r.mode, r.mode)}" for r in runs.itertuples()}
    c1, c2 = st.columns(2)
    with c1:
        rid = st.selectbox("Choisir une analyse", list(lab), format_func=lab.get, key="h_rid")
        if st.button("📂 Ouvrir cette analyse", key="h_open"):
            open_run(db.load_run(int(rid)))
            st.rerun()
    with c2:
        sure = st.checkbox("Oui, je veux supprimer l'analyse choisie", key="h_sure",
                           help="Les notes des évaluateurs sont conservées : elles sont liées aux textes, pas à l'analyse.")
        if st.button("🗑️ Supprimer", disabled=not sure, key="h_del"):
            db.delete_run(int(rid))
            st.success(f"Analyse n°{rid} supprimée (les notes humaines sont conservées).")
            st.rerun()

    st.subheader("📈 Suivre un indicateur dans le temps")
    st.caption("Pour chaque période, la valeur de l'analyse la plus récente. Points rouges : anomalies.")
    k1, k2, k3, k4 = st.columns(4)
    h_repo = k1.selectbox("Dépôt", sorted(runs.repo.unique()), key="h_repo")
    h_freq = k2.selectbox("Granularité", list(FREQ), key="h_freq")
    names = {v[0]: k for k, v in KPI_META.items()}
    h_kpi = names[k3.selectbox("Indicateur", list(names), key="h_kpi")]
    h_src = k4.selectbox("Données", ["toutes", "github", "demo"], key="h_src",
                         format_func=lambda s: "toutes" if s == "toutes" else L.SOURCE[s])
    kh = db.kpi_history(h_repo, h_freq, h_kpi, None if h_src == "toutes" else h_src)
    if kh.empty:
        st.caption("Aucune valeur pour ces critères.")
    else:
        fig = go.Figure(go.Scatter(x=kh.periode, y=kh.valeur, mode="lines+markers", line=dict(color=CHART_BLUE),
                                   marker=dict(color=[CHART_RED if a else CHART_BLUE for a in kh.anomalie], size=9)))
        fig.update_layout(title=f"{KPI_META[h_kpi][0]} - {h_repo}", height=340, yaxis_title=KPI_META[h_kpi][1])
        show_fig(fig)
        st.caption(L.KPI_HELP[h_kpi])
        allk = db.kpi_history(h_repo, h_freq, None, None if h_src == "toutes" else h_src)
        wide = allk.pivot_table(index="periode", columns="nom", values="valeur", aggfunc="first").reset_index()
        wide = wide.rename(columns={"periode": "Période", **{k: v[0] for k, v in KPI_META.items()}})
        st.download_button("⬇️ Télécharger tous les indicateurs (CSV, ouvrable dans Excel)", wide.to_csv(index=False).encode("utf-8-sig"),
                           f"indicateurs_{h_repo.replace('/', '_')}_{h_freq}.csv", "text/csv")

    st.subheader("✅ Fiabilité des textes, analyse par analyse")
    hh = db.hallucination_history()
    if len(hh):
        st.caption("Taux d'erreur = part des nombres du texte introuvables dans les indicateurs. 0 % = texte entièrement exact.")
        st.dataframe(L.fiab_table(hh), use_container_width=True, hide_index=True)
    rg = db.rouge_history()
    if len(rg):
        st.subheader("📏 Ressemblance avec les références (ROUGE)")
        st.dataframe(L.rouge_table(rg), use_container_width=True, hide_index=True)
    notes = human_eval.summary(None)
    if notes["notes_par_evaluateur"]:
        st.subheader("🧑‍⚖️ Notes humaines (toutes analyses)")
        st.write("Notes saisies : " + ", ".join(f"{k} : {v}" for k, v in notes["notes_par_evaluateur"].items()))
        if notes["notes_moyennes"]:
            st.dataframe(means_table(notes["notes_moyennes"]), use_container_width=True)

    st.subheader("🧩 Rapport de la semaine à partir des analyses quotidiennes")
    st.caption("Assemble, pour chaque période, le résultat le plus récent déjà enregistré (ex. 7 analyses quotidiennes "
               "planifiées → un seul rapport couvrant la semaine). Aucune donnée n'est re-téléchargée.")
    s1, s2, s3 = st.columns(3)
    sd = s1.date_input("Du", today - dt.timedelta(days=7), key="s_d", format="DD/MM/YYYY")
    sf = s2.date_input("Au", max(sd, today - dt.timedelta(days=1)), min_value=sd, key="s_f", format="DD/MM/YYYY")
    sg = s3.selectbox("Granularité ", list(FREQ), key="s_g")
    if st.button("🧩 Assembler et ouvrir"):
        try:
            open_run(history.consolidate(h_repo, sg, sd, sf))
            st.rerun()
        except LookupError as exc:
            st.warning(f"{exc} Lancez d'abord des analyses couvrant ces dates.")


def means_table(means: dict) -> pd.DataFrame:
    df = pd.DataFrame(means).T
    df.index = [L.GEN.get(i, i) for i in df.index]
    return df.rename(columns={k: v[0] + " (/5)" for k, v in L.CRITERES.items()} | {"n_notes": "Nombre de notes"})


def tab_progress() -> None:
    help_box("Vérifie automatiquement, à partir de l'historique et des fichiers, chaque exigence du sujet (projet 4) "
             "et indique ce qu'il reste à faire.")
    items = history.progress()
    done = sum(i["ok"] for i in items)
    st.progress(done / len(items), text=f"{done} exigences sur {len(items)} sont remplies")
    st.dataframe(pd.DataFrame([{"": "✅" if i["ok"] else "⬜", "Exigence": i["etape"], "Constaté": i["detail"],
                                "Comment la remplir": i["action"]} for i in items]), use_container_width=True, hide_index=True)


def glossary() -> None:
    with st.expander("📖 Lexique : les mots utilisés dans l'application"):
        for k, v in L.GLOSSAIRE.items():
            st.markdown(f"**{k}** : {v}")
        st.markdown("**Indicateurs calculés**")
        for k, v in L.KPI_HELP.items():
            st.markdown(f"- **{KPI_META[k][0]}** : {v}")


# ------------------------------------------------------------------ accueil (aucune analyse ouverte)
if "run" not in st.session_state:
    st.subheader("Comment ça marche")
    cols = st.columns(4)
    steps = [("① Données", "L'activité du dépôt (commits, tickets, propositions de code) est récupérée ; les noms des "
                          "contributeurs sont remplacés par des codes."),
             ("② Indicateurs", "7 indicateurs par période, leurs variations (J-1, J-7) et les valeurs inhabituelles."),
             ("③ Textes", "Un rapport écrit par période, par le modèle à règles et/ou par l'IA Gemini (qui ne voit "
                         "que les indicateurs)."),
             ("④ Vérification", "Chaque chiffre des textes est contrôlé ; les rapports sont exportés en PDF/HTML et "
                               "conservés dans l'historique.")]
    for col, (t, d) in zip(cols, steps):
        col.markdown(f"<div class='etape'><b>{t}</b><br>{d}</div>", unsafe_allow_html=True)
    st.write("")
    a, b = st.columns([1, 1])
    with a:
        st.subheader("Démarrer")
        st.markdown("**Premier essai ?** Lancez la démo : 7 rapports quotidiens sur des données fictives, sans Internet "
                    "ni clé, en quelques secondes.")
        if st.button("▶️ Essayer avec la démo", type="primary"):
            demo_end = today - dt.timedelta(days=1)
            launch("Démo synthétique", "", demo_end - dt.timedelta(days=6), demo_end, "Jour", "baseline", int(cfg["seed"]))
            if "run" in st.session_state:
                st.rerun()
        st.markdown("**Données réelles** : réglez la barre latérale de gauche (①, ②, ③) puis cliquez sur « Lancer l'analyse ».")
    with b:
        st.subheader("Configuration détectée")
        st.markdown(("✅" if HAS_TOKEN else "⚪") + " Token GitHub " + ("présent" if HAS_TOKEN else
                    "absent (facultatif : limite de 60 requêtes/heure)"))
        st.markdown(("✅" if HAS_KEY else "⚪") + " Clé Gemini " + ("présente : la comparaison règles / IA est possible"
                    if HAS_KEY else "absente : seul le modèle à règles est disponible"))
        salt = os.getenv("ANON_SALT", "")
        perso = bool(salt) and salt not in ("changez-moi-par-une-valeur-secrete", "dev-only-salt")
        st.markdown(("✅" if perso else "⚠️") + " Clé de pseudonymisation " + ("personnelle" if perso else
                    "par défaut : définissez ANON_SALT dans .env"))
        n_runs = len(db.list_runs(100_000))
        st.markdown(f"📚 {n_runs} analyse(s) dans l'historique")
        st.caption("Les clés se règlent dans le fichier .env (à côté de l'application).")
    glossary()
    h, p = st.tabs(["📚 Historique", "🎯 Avancement du projet"])
    with h:
        tab_history()
    with p:
        tab_progress()
    st.stop()

# ------------------------------------------------------------------ analyse ouverte
run = st.session_state["run"]
meta, records, results = run["meta"], run["records"], run["results"]
run_id = meta.get("run_id")
has_llm = any(r.get("llm") for r in results)
df = records_frame(records)
summ = faithfulness_summary(results)
head = (f"**Analyse n°{run_id}**" if run_id else "**Rapport assemblé depuis l'historique** (non enregistré)")
st.markdown(f"{head} · dépôt **{meta['repo']}** · du **{meta['start']}** au **{meta['end']}** · un rapport par "
            f"**{meta['freq'].lower()}** · {len(results)} rapport(s) · rédaction : **{L.GEN.get(meta['mode'], meta['mode'])}**")
fb = summ.get("baseline", {}).get("taux_hallucination_nombres")
fl = summ.get("llm_final", {}).get("taux_hallucination_nombres")
st.caption("Fiabilité : modèle à règles - " + L.verdict(fb) + (" ; Gemini après vérification - " + L.verdict(fl) if has_llm else ""))
c = st.columns(5)
n_an = int(sum(df[n + "_anomalie"].sum() for n in KPI_META))
c[0].metric("Commits", int(df.commits.sum()), help="Total sur toute la période. " + L.KPI_HELP["commits"])
c[1].metric("Issues fermées", int(df.issues_fermees.sum()), help=L.KPI_HELP["issues_fermees"])
c[2].metric("PR fusionnées", int(df.pr_fusionnees.sum()), help=L.KPI_HELP["pr_fusionnees"])
c[3].metric(f"Commits par {meta['freq'].lower()} (moy.)", round(float(df.commits.mean()), 1))
c[4].metric("Valeurs inhabituelles", n_an, help=L.GLOSSAIRE["Anomalie"])
glossary()

t1, t2, t3, t4, t5, t6, t7 = st.tabs(["① Indicateurs", "② Rapports écrits", "③ Fiabilité des textes", "④ Notation humaine",
                                      "⑤ Télécharger", "📚 Historique", "🎯 Avancement"])

with t1:
    help_box("Les chiffres calculés pour chaque période : c'est la seule matière utilisée pour rédiger les rapports. "
             "Les barres rouges signalent une valeur inhabituelle par rapport aux périodes récentes.")
    names = {v[0]: k for k, v in KPI_META.items()}
    sel = names[st.selectbox("Indicateur à afficher", list(names))]
    st.caption(L.KPI_HELP[sel])
    fig = go.Figure(go.Bar(x=df.periode, y=df[sel], marker_color=[CHART_RED if a else CHART_BLUE for a in df[sel + "_anomalie"]]))
    fig.update_layout(title=f"{KPI_META[sel][0]} par {meta['freq'].lower()}", height=380, yaxis_title=KPI_META[sel][1])
    show_fig(fig)
    show = df[["periode"] + list(KPI_META)].copy()
    show["Valeurs inhabituelles"] = [", ".join(KPI_META[n][0] for n in KPI_META if row[n + "_anomalie"]) or "-"
                                     for _, row in df.iterrows()]
    st.dataframe(show.rename(columns={"periode": "Période", **{k: v[0] for k, v in KPI_META.items()}}),
                 use_container_width=True, hide_index=True)

with t2:
    help_box("Les rapports tels qu'ils apparaîtront dans le PDF. Choisissez quel rédacteur afficher, ou les deux côte à côte, "
             "et toute l'étude ou une seule période.")
    views = ["baseline"] + (["llm", "both"] if has_llm else [])
    v = st.radio("Texte affiché", views, format_func=lambda x: L.GEN[x], horizontal=True)
    scope = st.selectbox("Période", ["Toute l'étude"] + [r["periode"] for r in results][::-1])
    idx = [i for i, r in enumerate(results) if scope in ("Toute l'étude", r["periode"])]
    m = dict(meta)
    if scope != "Toute l'étude":
        m = {**meta, "start": records[idx[0]]["debut"], "end": records[idx[0]]["fin"]}
    components.html(render_html(m, [records[i] for i in idx], [results[i] for i in idx], summ if scope == "Toute l'étude" else None, v),
                    height=900, scrolling=True)

with t3:
    help_box("Chaque nombre et chaque date écrits dans un rapport sont comparés aux indicateurs calculés. "
             "Un nombre introuvable est une erreur (« hallucination »). Pour Gemini, on mesure la 1re réponse puis le texte "
             "final : en cas d'erreur, l'IA doit réécrire, et après deux échecs le texte à règles la remplace.")
    st.subheader("Résultat global")
    st.dataframe(L.fiab_summary(summ), use_container_width=True)
    rates = {L.FIAB.get(m, m): 100 * float(v["taux_hallucination_nombres"]) for m, v in summ.items()}
    fig = go.Figure(go.Bar(x=list(rates), y=list(rates.values()), text=[f"{v:.1f} %".replace(".", ",") for v in rates.values()],
                           textposition="outside", marker_color=[CHART_GREEN if v == 0 else CHART_RED for v in rates.values()]))
    fig.update_layout(title="Part des nombres introuvables dans les données (0 % = texte exact)", height=320,
                      yaxis_title="% de nombres introuvables", yaxis_range=[0, max(5, *rates.values()) * 1.25])
    show_fig(fig)
    st.subheader("Détail par période")
    rows = []
    for r in results:
        row = {"Période": r["periode"], "Modèle à règles": "✔ exact" if r["baseline"]["faithfulness"]["faithful"] else "✘ erreur"}
        if r.get("llm"):
            first = next((a for a in r["llm"]["attempts"] if a.get("faithfulness")), None)
            row["Gemini - 1re réponse"] = ("✘ inutilisable" if first is None else
                                           "✔ exact" if first["faithfulness"]["faithful"] else
                                           "✘ " + ", ".join(first["faithfulness"]["unsupported"][:3]))
            row["Essais de Gemini"] = len(r["llm"]["attempts"])
            row["Texte final"] = "remplacé par les règles" if r["llm"]["fallback"] else "Gemini"
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    if st.button("💾 Enregistrer l'analyse d'erreurs (tableau, graphique, exemples) dans reports/evaluation"):
        write_report(results, EVAL_DIR)
        st.success(f"Fichiers écrits dans {EVAL_DIR} : hallucination.md (à joindre au rapport), .csv et .png.")
    if (EVAL_DIR / "hallucination_taux.png").exists() and (EVAL_DIR / "hallucination.md").exists():
        st.image(str(EVAL_DIR / "hallucination_taux.png"))
        st.download_button("⬇️ hallucination.md", (EVAL_DIR / "hallucination.md").read_bytes(), "hallucination.md", "text/markdown")

    st.divider()
    st.subheader("📏 Ressemblance avec un texte de référence (ROUGE)")
    st.markdown("Le sujet demande de comparer les textes à des **références écrites à la main**. Pour chaque période :\n"
                "1. choisissez la période et consultez ses indicateurs ;\n"
                "2. écrivez 3 à 5 phrases comme vous rédigeriez le rapport vous-même, avec uniquement ces chiffres ;\n"
                "3. enregistrez : le score se met à jour ci-dessous (0 = aucun mot commun, 1 = texte identique).")
    rp = st.selectbox("Période de la référence", [r["periode"] for r in results], key="refp")
    rf = rouge_eval.ref_path(REFS_DIR, rp)
    rec = next(r for r in records if r["periode"] == rp)
    st.dataframe(pd.DataFrame([{"Indicateur": k["libelle"], "Valeur": k["valeur"], "Unité": k["unite"],
                                "Variation (%)": k["variation_pct"], "Inhabituel": "oui" if k["anomalie"] else ""}
                               for k in rec["kpis"]]), use_container_width=True, hide_index=True)
    existing = rouge_eval.read_ref(rf) if rf.exists() else ""
    txt = st.text_area("Votre texte de référence", existing, height=140, key=f"ref_{rp}",
                       placeholder="Ex. : Le 13/11, 7 commits ont été enregistrés par 6 contributeurs, en baisse de 30 %...")
    if st.button("💾 Enregistrer la référence"):
        if not txt.strip():
            st.warning("La référence est vide.")
        else:
            REFS_DIR.mkdir(parents=True, exist_ok=True)
            rf.write_text(txt.strip() + "\n", encoding="utf-8")
            st.success("Référence enregistrée (data/references/).")
            st.rerun()
    means, frames = rouge_scores(results, views_of(meta), REFS_DIR)
    if run_id and frames:
        db.save_rouge(run_id, frames)  # l'historique garde les scores à jour
    n_ref = max((len(f) for f in frames.values()), default=0)
    st.write(f"Références rédigées pour cette analyse : **{n_ref} / {len(results)}**")
    if means:
        st.dataframe(pd.DataFrame(means).T.rename(index=L.GEN, columns={"rouge1": "ROUGE-1 (mots)", "rouge2": "ROUGE-2 (paires de mots)",
                                                                        "rougeL": "ROUGE-L (ordre des mots)"}), use_container_width=True)

with t4:
    help_box("Deux personnes notent chaque texte de 1 à 5, sans savoir qui l'a écrit (règles ou IA). Les notes sont "
             "enregistrées au fur et à mesure : vous pouvez vous arrêter et reprendre. Un texte déjà noté dans une autre "
             "analyse garde sa note.")
    items = human_eval.build_items(results, int(meta["seed"]))
    known = db.evaluators()
    who = st.text_input("Votre nom ou initiale d'évaluateur", key="who",
                        help="Utilisez toujours le même nom pour retrouver vos notes. Déjà utilisés : " + (", ".join(known) or "aucun")).strip()
    if not who:
        st.write("👉 Saisissez votre nom pour commencer. Chaque évaluateur note seul, sans regarder les notes de l'autre.")
    else:
        ratings = human_eval.ratings_for(who, items)
        st.progress(len(ratings) / len(items), text=f"{who} : {len(ratings)} texte(s) noté(s) sur {len(items)}")
        todo = [it["item_id"] for it in items if it["item_id"] not in ratings]
        if not todo:
            st.success("Tous les textes de cette analyse sont notés. Vous pouvez encore corriger une note.")
        default = (todo[0] + 1) if todo else 1
        n = int(st.number_input("Texte n°", 1, len(items), default, step=1, key=f"num_{who}_{len(ratings)}",
                                help="Le premier texte non noté est proposé automatiquement."))
        it = items[n - 1]
        st.markdown(f"**Texte {n} / {len(items)}**")
        st.text(it["text"])
        cur = ratings.get(it["item_id"], {})
        if cur:
            st.caption("✔ Déjà noté : modifiez puis enregistrez pour corriger.")
        st.caption("Échelle : " + " · ".join(f"{k} = {v}" for k, v in L.ECHELLE.items()))
        with st.form(f"form_{who}_{it['empreinte']}"):
            vals = {k: st.radio(f"{name} : {desc}", [1, 2, 3, 4, 5], index=cur[k] - 1 if k in cur else None, horizontal=True,
                                format_func=lambda x: f"{x} - {L.ECHELLE[x]}", key=f"{k}_{who}_{it['empreinte']}")
                    for k, (name, desc) in L.CRITERES.items()}
            if st.form_submit_button("💾 Enregistrer et passer au suivant", type="primary"):
                if None in vals.values():
                    st.warning("Donnez une note aux trois critères avant d'enregistrer.")
                else:
                    human_eval.rate(who, it, vals)
                    st.rerun()
        with st.expander("📄 Noter sur papier ou dans Excel plutôt qu'ici"):
            st.markdown("1. Téléchargez votre fiche ; 2. remplissez les colonnes clarte, exactitude, utilite (1 à 5) ; "
                        "3. importez-la ci-dessous. Les notes déjà saisies sont pré-remplies.")
            st.download_button("⬇️ Ma fiche (CSV)", human_eval.export_sheet(Path(tempfile.gettempdir()) / f"fiche_{human_eval.safe_name(who)}.csv",
                                                                           items, ratings).read_bytes(),
                               f"notes_{human_eval.safe_name(who)}_analyse{run_id or 'assemblee'}.csv", "text/csv")
            up = st.file_uploader("Fiche remplie (CSV, séparateur ; ou ,)", type=["csv"], key="up")
            if up is not None and st.button(f"Importer pour {who}"):
                tmp = Path(tempfile.gettempdir()) / f"import_{human_eval.safe_name(who)}.csv"
                tmp.write_bytes(up.getvalue())
                try:
                    st.success(f"{human_eval.import_sheet(tmp, who)} note(s) importée(s).")
                except ValueError as exc:
                    st.error(f"Fiche refusée : {exc}")
    st.divider()
    st.subheader("Résultats : accord entre évaluateurs et notes moyennes")
    known = db.evaluators()
    if len(known) < 2:
        st.caption("Disponible quand deux évaluateurs ont saisi des notes. "
                   "Le résultat révèle quel rédacteur a écrit quoi : consultez-le une fois toutes les notes saisies.")
    else:
        a1, a2, a3 = st.columns(3)
        ea = a1.selectbox("Évaluateur 1", known, index=0, key="ea")
        eb = a2.selectbox("Évaluateur 2", known, index=1, key="eb")
        portee = a3.radio("Sur quels textes ?", ["Cette analyse", "Toutes les analyses"], key="portee", disabled=not run_id)
        if st.button("📊 Calculer"):
            try:
                res = human_eval.agreement_db(ea, eb, run_id if (run_id and portee == "Cette analyse") else None)
                st.write(f"**{res['textes_communs']} texte(s)** notés par {ea} et {eb}.")
                st.dataframe(pd.DataFrame({
                    "Critère": [L.CRITERES[c][0] for c in human_eval.CRITERIA],
                    "Kappa": [res["kappa_pondere"][c] for c in human_eval.CRITERIA],
                    "Interprétation": [L.kappa_words(res["kappa_pondere"][c]) for c in human_eval.CRITERIA],
                    "Notes identiques (%)": [res["accord_exact_pct"][c] for c in human_eval.CRITERIA]}),
                    use_container_width=True, hide_index=True)
                if res["notes_moyennes"]:
                    st.write("**Notes moyennes par rédacteur** (sur 5) :")
                    st.dataframe(means_table(res["notes_moyennes"]), use_container_width=True)
                st.caption(L.GLOSSAIRE["Kappa"])
            except (ValueError, LookupError) as exc:
                show_error(exc)

with t5:
    help_box("Téléchargez les rapports à joindre au projet. Le PDF complet contient la synthèse, les graphiques, "
             "le tableau des indicateurs, un texte par période et la fiabilité des textes.")
    stem = f"rapport_{meta['repo'].replace('/', '_')}_{meta['start']}_{meta['end']}"
    ev = st.radio("Textes à inclure", ["baseline"] + (["llm", "both"] if has_llm else []), horizontal=True, key="expv",
                  format_func=lambda x: L.GEN[x])
    d1, d2, d3 = st.columns(3)
    buf = io.BytesIO()
    render_pdf(buf, meta, records, results, summ, ev)
    d1.download_button("⬇️ Rapport complet (PDF)", buf.getvalue(), stem + ".pdf", "application/pdf", type="primary",
                       use_container_width=True)
    d2.download_button("⬇️ Rapport complet (page web HTML)", render_html(meta, records, results, summ, ev).encode("utf-8"),
                       stem + ".html", "text/html", use_container_width=True)
    d3.download_button("⬇️ Indicateurs (CSV pour Excel)", df.to_csv(index=False).encode("utf-8-sig"), stem + ".csv", "text/csv",
                       use_container_width=True)
    one = st.selectbox("Ou le rapport d'une seule période", [r["periode"] for r in results][::-1])
    i = next(k for k, r in enumerate(results) if r["periode"] == one)
    mm = {**meta, "start": records[i]["debut"], "end": records[i]["fin"]}
    b1 = io.BytesIO()
    render_pdf(b1, mm, [records[i]], [results[i]], None, ev)
    st.download_button(f"⬇️ PDF de la période {one}", b1.getvalue(), f"rapport_{safe(one)}_{ev}.pdf", "application/pdf")
    st.divider()
    st.subheader("📦 Tous les livrables d'un coup")
    st.markdown(f"Écrit dans le dossier `{OUT_DIR}` (comme la ligne de commande) :\n"
                "- un PDF et une page HTML **par période et par rédacteur** (ex. les 7 rapports quotidiens) ;\n"
                "- `rapport_synthese.pdf/.html` : toute l'étude ;\n"
                "- `evaluation/` : analyse des erreurs de chiffres, scores ROUGE, fiche de notation humaine ;\n"
                "- `records.json` : les indicateurs bruts.")
    if st.button("📦 Générer tous les fichiers"):
        with st.spinner("Génération des PDF et des pages web..."):
            out = export_all(run, OUT_DIR)
            if run_id:
                db.set_folder(run_id, OUT_DIR)
                db.save_rouge(run_id, out["rouge_frames"])
        zb = io.BytesIO()
        with zipfile.ZipFile(zb, "w", zipfile.ZIP_DEFLATED) as z:
            for f in out["files"]:
                z.write(f, f.relative_to(OUT_DIR))
        st.session_state["zip"] = (zb.getvalue(), len(out["files"]))
    if "zip" in st.session_state:
        data, nfiles = st.session_state["zip"]
        st.success(f"{nfiles} fichiers écrits dans {OUT_DIR}")
        st.download_button("⬇️ Tout télécharger (ZIP)", data, stem + ".zip", "application/zip")

with t6:
    tab_history()

with t7:
    tab_progress()
