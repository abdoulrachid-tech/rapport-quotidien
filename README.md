# RapportQuotidien - rapports d'activité quotidiens (data-to-text)

Projet 4 du Master 2 DSC.

**Cas A** : dépôt GitHub `scikit-learn/scikit-learn` (commits, issues, PR). Pipeline :
ingestion planifiée -> pseudonymisation -> KPI (J-1, J-7, anomalies) -> rapport **baseline** (templates + règles) et
**Gemini** (JSON de KPI uniquement, sortie validée, régénération puis repli) -> fidélité numérique, ROUGE, notation
humaine -> rapports **PDF/HTML** -> **historique persistant** de toutes les exécutions.

## Correspondance avec le sujet (projet 4)
| Exigence du sujet | Réalisation | Commande |
|---|---|---|
| 1. Ingestion quotidienne planifiée, KPI, variations, anomalies | `src/ingestion`, `src/kpi` (7 KPI, J-1/J-7, MAD ou IQR) ; tâche Windows, cron ou GitHub Actions | `python -m src.run_daily --days 1` |
| 2. Baseline templates + règles | `src/generation/baseline_templates.py` | `--mode baseline` |
| 3. LLM alimenté uniquement par les KPI | `src/generation/llm_generator.py` (Gemini, JSON imposé, température 0, seed) | `--mode both` |
| 4. Fidélité numérique + ROUGE + notation humaine | `src/evaluation/` (contrôle de chaque nombre/date, ROUGE-1/2/L, notation en aveugle + kappa) | voir « Évaluation » |
| 5. Rapport final PDF/HTML | `src/export/` | automatique |
| Livrable : 7 rapports quotidiens sur 7 jours | un PDF/HTML par jour et par générateur + synthèse | `--days 7 --mode both` |
| Livrable : analyse du taux d'hallucination | `reports/evaluation/hallucination.*` + suivi dans l'historique | `python -m src.history hallucination` |
| Transverse : classique vs moderne, anonymisation, reproductibilité, limites | baseline vs Gemini ; HMAC salé ; seed, versions épinglées ; `docs/` | `python -m src.history progres` |

`python -m src.history progres` (ou l'onglet « Avancement » de l'interface) vérifie automatiquement chaque exigence
à partir de l'historique et indique la commande à lancer pour ce qui reste à faire.

## Installation (Anaconda)
Windows : double-cliquez sur **`Installer.bat`** (crée l'environnement conda `rapport-quotidien`, copie `.env`, lance les tests
et l'autotest). Équivalent manuel, depuis *Anaconda Prompt* :
```bash
conda env create -f environment.yml        # ou : conda env update -n rapport-quotidien -f environment.yml --prune
conda activate rapport-quotidien
copy .env.example .env                     # Mac/Linux : cp ; renseigner GITHUB_TOKEN, GEMINI_API_KEY, ANON_SALT
python -m pytest -q tests                  # 67 tests
python launcher.py --selftest              # chaîne complète hors-ligne
```
Ensuite : `Lancer_application.bat` (interface), `Ligne_de_commande.bat` (invite de commandes avec l'environnement activé).

## Prise en main
- **Interface** : l'écran d'accueil explique les 4 étapes (données, indicateurs, textes, vérification), indique les clés
  détectées et propose **« Essayer avec la démo »** (aucune clé ni Internet). La barre latérale guide les réglages en
  trois questions (① d'où viennent les données, ② quelle période, ③ qui rédige) ; chaque onglet commence par une phrase
  qui dit à quoi il sert ; un **lexique** explique les termes (anomalie, fiabilité, ROUGE, kappa...).
- **Ligne de commande** : aide entièrement en français (`--help` sur chaque commande), résumé lisible à la fin de
  chaque génération (`--json` pour un script), et en cas d'erreur un message « Erreur : ... / Que faire : ... ».
- **Lisibilité** : thème clair imposé (`.streamlit/config.toml`, aussi pour l'exécutable), même si Windows est en mode
  sombre ; graphiques et aperçu du rapport toujours sur fond blanc ; contrastes vérifiés par `tests/test_lisibilite.py`
  (norme WCAG AA, au moins 4,5:1).
- Le même vocabulaire est utilisé partout (interface, commandes, PDF) : « analyse n°N », « modèle à règles »,
  « Gemini (IA) », « taux d'erreur ».

## Trois façons de l'utiliser (mêmes fonctions partout)
| Fonction | Interface (`app.py`) | Ligne de commande | Exécutable |
|---|---|---|---|
| Générer des rapports | barre latérale > Lancer | `python -m src.run_daily ...` | `RapportQuotidien.exe run ...` |
| Consulter l'historique | onglet Historique / barre latérale | `python -m src.history runs\|show\|kpi\|hallucination\|rouge\|notes` | `RapportQuotidien.exe hist ...` |
| Rouvrir / ré-exporter une exécution passée | « Ouvrir cette exécution », Export | `python -m src.history export ID` | `RapportQuotidien.exe hist export ID` |
| Synthèse de plusieurs exécutions quotidiennes | Historique > Synthèse consolidée | `python -m src.history synthese --days 7` | `RapportQuotidien.exe hist synthese --days 7` |
| Notation humaine en aveugle | onglet Évaluation humaine | `python -m src.evaluation.human_eval --rate A` | `RapportQuotidien.exe eval --rate A` |
| Accord inter-évaluateurs, notes moyennes | Évaluation humaine > accord | `... human_eval --accord A B` / `--bilan` | `RapportQuotidien.exe eval --accord A B` |
| Références et scores ROUGE | Fidélité & ROUGE | `python -m src.evaluation.rouge_eval --init` puis `--score` | `RapportQuotidien.exe refs --init` |
| Avancement du projet | onglet Avancement | `python -m src.history progres` | `RapportQuotidien.exe progres` |

Options de génération : `--start/--end` ou `--end --days N`, `--freq jour|semaine|mois`,
`--mode baseline|llm|both|auto` (auto = Gemini si une clé existe), `--sample` (démo hors-ligne), `--offline` (cache),
`--refresh`, `--seed`, `--model`, `--api-key`, `--token`, `--out`, `-q`. L'interface affiche la commande équivalente.

```bash
python -m src.run_daily --sample --days 7 --mode baseline                 # démo hors-ligne
python -m src.run_daily --end 2026-11-13 --days 7 --mode both --seed 42   # 7 rapports quotidiens réels
python -m src.run_daily --start 2026-10-01 --end 2026-11-15 --freq semaine
python -m src.history show 3 --texte                                      # détail + textes d'une exécution
python -m src.history kpi --nom commits --csv                             # série temporelle -> reports/kpi_historique.csv
```
En cas d'erreur (clé absente, date invalide, réseau), la commande affiche un message clair et sort avec le code 1.

## Historique persistant (`data/historique.db`)
Base SQLite (bibliothèque standard, aucun serveur) remplie à **chaque** exécution, depuis la ligne de commande,
l'interface, l'exécutable ou la tâche planifiée :
- **exécutions** complètes (rechargeables et ré-exportables à l'identique) ;
- **KPI** par période (série temporelle : pour chaque période, la valeur de l'exécution la plus récente) ;
- **rapports** : fidélité numérique, essais et repli du LLM, par période et par générateur ;
- **ROUGE** par exécution ; **notes humaines** par évaluateur.

Les notes sont rattachées à l'**empreinte du texte** : on peut s'arrêter et reprendre à tout moment, et un texte
identique produit par une autre exécution (la baseline est déterministe) garde sa note, sans double saisie.
Supprimer une exécution conserve les notes. Emplacement modifiable : `storage.db` (config.yaml) ou `RAPPORT_QUOTIDIEN_DB`.
Les KPI sont agrégés et les textes ne citent personne : la base ne contient aucune donnée personnelle.

## Planification quotidienne
- **Windows** : `Planifier_rapport_quotidien.bat [HH:MM]` crée la tâche `RapportQuotidien_Tache` (7h00 par défaut)
  qui lance `Rapport_quotidien.bat` (exécutable s'il est présent, sinon environnement conda) ; journal : `logs/quotidien.log`.
- **Cron** : `0 6 * * * cd /chemin/rapport_quotidien && conda run -n rapport-quotidien python -m src.run_daily --days 1 -q >> logs/quotidien.log 2>&1`
- **GitHub Actions** : `.github/workflows/daily.yml` (6h UTC ; historique conservé par cache ; secrets `GEMINI_API_KEY`, `ANON_SALT`).

Après 7 jours d'exécutions quotidiennes : `python -m src.history synthese --days 7 --source github`.

## Exécutable (.exe)
`Construire_exe.bat` (Windows) ou `python build_exe.py` produit `dist/RapportQuotidien/RapportQuotidien.exe` puis lance son
autotest. Copiez le **dossier entier** `dist/RapportQuotidien/`, renseignez `.env` à côté de l'exe et double-cliquez :
l'interface s'ouvre dans le navigateur. Rapports dans `reports/`, historique dans `data/historique.db`, à côté de l'exe.
La construction doit être faite **sous Windows** pour obtenir un `.exe` Windows. `RapportQuotidien.exe --help` liste les
commandes (identiques à la ligne de commande ci-dessus).

## Évaluation (à réaliser pour la note)
1. Générer les 7 jours : `python -m src.run_daily --days 7 --mode both`, puis `python -m src.history hallucination`.
2. Rédiger **à la main** les 7 références ROUGE : `python -m src.evaluation.rouge_eval --init`, éditer
   `data/references/*.txt` (lignes `#` ignorées ; UTF-8 ou Bloc-notes), puis `python -m src.evaluation.rouge_eval --score`.
3. Deux évaluateurs notent en aveugle : `--rate A` et `--rate B` (ou l'interface, ou une fiche CSV
   `--export A` remplie dans Excel puis `--import fiche.csv --evaluateur A`) ; puis `--accord A B`.
4. Rédiger le rapport comparatif et compléter `docs/RGPD_ethique_limites.md`. Vérifier avec `python -m src.history progres`.

## Architecture
```
src/ingestion/   github.py (pagination, rate limit, retry, cache brut horodaté, idempotent, offline, purge) · sample.py
src/anonymize/   pseudonymize.py (HMAC-SHA256 salé, détection d'emails)
src/kpi/         compute.py (7 KPI, variations, anomalies MAD ou IQR)
src/generation/  baseline_templates.py · llm_generator.py (échec immédiat sans clé, réessais sur quota, repli) · schema.py · prompts/
src/evaluation/  numeric_faithfulness.py · rouge_eval.py · human_eval.py · hallucination_report.py
src/export/      render.py (PDF/HTML) · bundle.py (export complet, commun CLI/interface)
src/storage/     db.py (historique SQLite)        src/history.py (consultation, synthèse, avancement)
src/labels.py    vocabulaire commun (libellés, explications, messages d'erreur, aide en français)
src/pipeline.py  orchestration · src/run_daily.py CLI · app.py interface · launcher.py / build_exe.py exécutable
*.bat            Installer, Lancer_application, Ligne_de_commande, Construire_exe, Rapport_quotidien, Planifier_rapport_quotidien
```
Config : `config.yaml` ; secrets : `.env` (jamais commité). Documentation : `docs/`.

## Choix et limites
- PDF avec **reportlab**, HTML autonome via Jinja2 ; LLM : Gemini (palier gratuit), `gemini-3.5-flash` par défaut (`GEMINI_MODEL`).
- Reproductibilité : seed globale, `temperature=0` + seed Gemini, versions épinglées, cache des données, historique.
- Une sortie LLM invalide (JSON, erreur API) compte comme rapport fautif dans l'analyse ; le texte final bascule sur la baseline.
- Références ROUGE et notes humaines **non fournies** : à produire par le binôme. Voir `docs/RGPD_ethique_limites.md`.
