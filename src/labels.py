"""Vocabulaire commun à l'interface et à la ligne de commande : libellés clairs, explications et mise en forme.

Un seul endroit pour les mots affichés : l'interface, les commandes et l'exécutable disent la même chose."""
from __future__ import annotations

import math

import pandas as pd

APP = "RapportQuotidien"

# ------------------------------------------------------------------ générateurs de texte
GEN = {"baseline": "Modèle à règles", "llm": "Gemini (IA)", "both": "Les deux (comparaison)"}
GEN_DESC = {
    "baseline": "Phrases modèles remplies avec les chiffres calculés. Sans IA, gratuit, toujours exact, mais rigide.",
    "llm": "L'IA Gemini rédige un texte plus naturel à partir des seuls chiffres calculés. Clé API nécessaire ; "
           "chaque chiffre du texte est vérifié et le texte est corrigé ou remplacé en cas d'erreur.",
    "both": "Les deux textes sont produits pour chaque période afin de les comparer (exigence du projet).",
}
# lignes de l'analyse de fiabilité
FIAB = {"baseline": "Modèle à règles", "llm_brut": "Gemini - 1re réponse", "llm_final": "Gemini - après vérification"}
SOURCE = {"github": "GitHub (données réelles)", "demo": "Démo (données fictives)"}

# ------------------------------------------------------------------ indicateurs
KPI_HELP = {
    "commits": "Nombre de modifications du code enregistrées dans le dépôt.",
    "auteurs_actifs": "Nombre de personnes différentes ayant fait au moins un commit (comptées de façon anonyme).",
    "issues_ouvertes": "Nouveaux tickets (bugs, demandes) créés pendant la période.",
    "issues_fermees": "Tickets résolus ou clos pendant la période.",
    "pr_fusionnees": "Propositions de modification (pull requests) acceptées et intégrées au code.",
    "pr_en_attente": "Propositions de modification encore ouvertes en fin de période.",
    "delai_moyen_fermeture": "Temps moyen entre l'ouverture et la fermeture des tickets fermés pendant la période.",
}
GLOSSAIRE = {
    "Période": "Un jour, une semaine ou un mois selon la granularité choisie. Chaque période a son propre rapport.",
    "Variation": "Évolution par rapport à la période précédente (J-1 en mode jour) et à la même période 7 jours avant (J-7).",
    "Anomalie": "Valeur inhabituelle par rapport aux périodes récentes (méthode statistique robuste MAD ou IQR). "
                "Signalée en rouge.",
    "Fiabilité (fidélité numérique)": "Chaque nombre et chaque date du texte est comparé aux indicateurs calculés. "
                                      "Un nombre introuvable est une « hallucination ».",
    "ROUGE": "Mesure de ressemblance (0 à 1) entre le texte généré et un texte de référence écrit à la main.",
    "Kappa": "Accord entre deux évaluateurs humains, corrigé du hasard : < 0,4 faible, 0,4-0,6 modéré, "
             "0,6-0,8 bon, > 0,8 très bon.",
    "Analyse": "Un calcul lancé (par l'interface, la commande, l'exécutable ou la tâche planifiée), "
                 "enregistrée dans l'historique avec un numéro.",
    "Pseudonymisation": "Les noms et e-mails des contributeurs sont remplacés par des codes avant tout calcul (RGPD).",
}

# ------------------------------------------------------------------ notation humaine
CRITERES = {
    "clarte": ("Clarté", "Le texte se lit facilement et est bien construit."),
    "exactitude": ("Exactitude", "Les chiffres et leur interprétation sont justes."),
    "utilite": ("Utilité", "Le texte aide vraiment à comprendre l'activité de la période."),
}
ECHELLE = {1: "très mauvais", 2: "mauvais", 3: "moyen", 4: "bon", 5: "excellent"}

# ------------------------------------------------------------------ colonnes affichées
COLS_RUNS = {"id": "N°", "cree_le": "Lancée le", "repo": "Dépôt", "source": "Données", "debut": "Du", "fin": "Au",
             "granularite": "Granularité", "mode": "Générateur", "n_periodes": "Périodes", "seed": "Graine",
             "modele": "Modèle IA", "dossier": "Dossier des fichiers"}
COLS_FIAB = {"run_id": "Analyse n°", "mode": "Générateur", "rapports": "Rapports", "nombres": "Nombres vérifiés",
             "non_supportes": "Introuvables", "fautifs": "Rapports avec erreur (nb)", "replis": "Remplacés par les règles",
             "sorties_invalides": "Réponses IA inutilisables", "replis_baseline": "Remplacés par les règles",
             "taux_hallucination_nombres": "Taux d'erreur", "taux_rapports_fautifs": "Rapports avec erreur (%)"}
COLS_ROUGE = {"run_id": "Analyse n°", "mode": "Générateur", "references_": "Références", "rouge1": "ROUGE-1",
              "rouge2": "ROUGE-2", "rougeL": "ROUGE-L"}


def _check_unique(df: pd.DataFrame) -> pd.DataFrame:
    dup = df.columns[df.columns.duplicated()].tolist()
    if dup:
        raise ValueError(f"Colonnes en double dans un tableau affiché : {dup}")
    return df


def pct(x, digits: int = 1) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "-"
    return f"{100 * float(x):.{digits}f} %".replace(".", ",")


def kpi_name(key: str) -> str:
    from src.kpi.compute import KPI_META
    return KPI_META.get(key, (key,))[0]


def runs_table(df: pd.DataFrame, short: bool = False) -> pd.DataFrame:
    """Liste des exécutions avec des en-têtes et des valeurs lisibles."""
    out = df.copy()
    if "cree_le" in out:
        out["cree_le"] = out["cree_le"].astype(str).str.replace("T", " ").str[:16]
    if "mode" in out:
        out["mode"] = out["mode"].map(lambda m: GEN.get(m, m))
    if "source" in out:
        out["source"] = out["source"].map(lambda s: SOURCE.get(s, s.replace("+consolide", " (synthèse)") if s else "-"))
    if "modele" in out:
        out["modele"] = out["modele"].replace("", "-")
    if short:
        out = out.drop(columns=[c for c in ("seed", "modele", "dossier") if c in out])
    return _check_unique(out.rename(columns=COLS_RUNS))


def fiab_table(df: pd.DataFrame, compact: bool = False) -> pd.DataFrame:
    """Tableau de fiabilité (fidélité numérique) avec des en-têtes et des pourcentages lisibles.

    compact : pour la console (moins de colonnes ; « remplacés » seulement s'il y en a)."""
    out = df.copy()
    if compact:
        out = out.drop(columns=[c for c in ("fautifs",) if c in out])
        for c in ("replis", "replis_baseline", "sorties_invalides"):
            if c in out and not out[c].fillna(0).astype(float).any():
                out = out.drop(columns=c)
    if "mode" in out:
        out["mode"] = out["mode"].map(lambda m: FIAB.get(m, m))
    for c in ("taux_hallucination_nombres", "taux_rapports_fautifs"):
        if c in out:
            out[c] = out[c].map(pct)
    return _check_unique(out.rename(columns=COLS_FIAB))


def fiab_summary(summ: dict) -> pd.DataFrame:
    """Résumé de fiabilité d'une exécution (dict renvoyé par faithfulness_summary)."""
    df = pd.DataFrame(summ).T.reset_index().rename(columns={"index": "mode"})
    return fiab_table(df).set_index("Générateur")


def verdict(rate) -> str:
    if rate is None or (isinstance(rate, float) and math.isnan(rate)):
        return "-"
    return "aucune erreur de chiffre" if rate == 0 else f"{pct(rate)} des nombres introuvables dans les données"


def rouge_table(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "mode" in out:
        out["mode"] = out["mode"].map(lambda m: GEN.get(m, m))
    return _check_unique(out.round(3).rename(columns=COLS_ROUGE))


def kappa_words(k) -> str:
    if k is None or (isinstance(k, float) and math.isnan(k)):
        return "non calculable (notes identiques partout)"
    return ("désaccord" if k < 0 else "accord faible" if k < 0.4 else "accord modéré" if k < 0.6
            else "bon accord" if k < 0.8 else "très bon accord")


def explain_error(exc: BaseException) -> tuple[str, str]:
    """(ce qui s'est passé, que faire) en langage courant, pour l'interface et la ligne de commande."""
    msg = str(exc)
    name = type(exc).__name__
    low = msg.lower()
    if name == "LLMUnavailable" or "gemini_api_key" in low:
        if "aucune clé" in low or ("gemini_api_key" in low and "refuse" not in low):
            return ("Gemini a été choisi, mais aucune clé API Gemini n'est configurée.",
                    "Ajoutez GEMINI_API_KEY dans le fichier .env (clé gratuite sur aistudio.google.com) ou dans "
                    "« Options avancées » de l'interface, ou choisissez le générateur « Modèle à règles ».")
        if "google-genai" in low:
            return ("La bibliothèque Gemini n'est pas installée.", "Relancez Installer.bat (ou pip install google-genai).")
        return ("Gemini a refusé la demande (clé invalide ou modèle inconnu).",
                "Vérifiez la clé GEMINI_API_KEY et le nom du modèle (par défaut gemini-3.5-flash). Détail : " + msg)
    if name == "RateLimitError":
        return ("GitHub limite le nombre de requêtes sans identification (60 par heure).",
                "Ajoutez un token GitHub (GITHUB_TOKEN dans .env ou « Options avancées » de l'interface), ou réessayez dans une heure, "
                "ou utilisez la source « Cache hors-ligne » si cette période a déjà été téléchargée.")
    if isinstance(exc, FileNotFoundError) and "cache" in low:
        return ("Cette période n'a jamais été téléchargée : rien n'est disponible en cache.",
                "Choisissez la source « GitHub (API) » pour télécharger les données, ou « Démo » pour un essai sans réseau.")
    if isinstance(exc, ConnectionError) or "réseau" in low or "connection" in low:
        return ("Impossible de joindre GitHub (problème de connexion).",
                "Vérifiez la connexion Internet, ou utilisez « Cache hors-ligne » ou « Démo ». Détail : " + msg)
    if isinstance(exc, (KeyError, LookupError)):
        return (msg.strip("'\""), "Consultez la liste des analyses : python -m src.history runs (ou l'onglet Historique).")
    if isinstance(exc, ValueError):
        return (msg, "Corrigez le paramètre indiqué puis relancez.")
    return (f"Erreur inattendue ({name}) : {msg}", "Relancez ; si le problème persiste, lancez l'autotest "
            "(python launcher.py --selftest) et transmettez le message.")


# ------------------------------------------------------------------ aide des commandes en français
_ARGPARSE_FR = {
    "usage: ": "utilisation : ", "positional arguments": "arguments", "options": "options",
    "optional arguments": "options", "show this help message and exit": "afficher cette aide et quitter",
    "%(prog)s: error: %(message)s\n": "%(prog)s : erreur : %(message)s\n(aide : ajoutez --help)\n",
    "the following arguments are required: %s": "arguments obligatoires manquants : %s",
    "invalid choice: %(value)r (choose from %(choices)s)": "choix invalide : %(value)r (possibles : %(choices)s)",
    "unrecognized arguments: %s": "arguments non reconnus : %s",
    "expected one argument": "une valeur est attendue",
    "expected at least one argument": "au moins une valeur est attendue",
    "expected at most one argument": "au plus une valeur est attendue",
    "invalid %(type)s value: %(value)r": "valeur invalide : %(value)r",
    "argument %(argument_name)s: %(message)s": "option %(argument_name)s : %(message)s",
    "ambiguous option: %(option)s could match %(matches)s": "option ambiguë : %(option)s (possibles : %(matches)s)",
    "not allowed with argument %s": "incompatible avec %s",
    "one of the arguments %s is required": "l'une de ces options est obligatoire : %s",
    " (default: %(default)s)": " (par défaut : %(default)s)",
}


def french_argparse() -> None:
    """Traduit les messages d'argparse (« usage », « options », erreurs) : aide entièrement en français."""
    import argparse
    import gettext
    if getattr(argparse, "_rq_fr", False):
        return
    argparse._ = lambda s: _ARGPARSE_FR.get(s, gettext.gettext(s))  # type: ignore[attr-defined]
    argparse._rq_fr = True  # type: ignore[attr-defined]


french_argparse()
