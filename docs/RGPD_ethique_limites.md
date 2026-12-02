# RGPD, éthique et limites

## 1. Traitement des données personnelles
| Élément | Choix |
|---|---|
| Données collectées | Horodatages de commits, pseudonymes d'auteurs, dates de création/fermeture/fusion des issues et PR d'un dépôt **public** |
| Base légale (à justifier) | Intérêt légitime / finalité pédagogique ; données publiques mais personnelles (nom d'auteur Git) |
| Minimisation | Aucun nom, login, email, titre ou texte libre n'est stocké : l'auteur est remplacé **dès l'ingestion** par un pseudonyme HMAC-SHA256 salé (`ANON_SALT`) ; le cache brut ne contient que ces pseudonymes |
| Envoi à un LLM externe | Uniquement un JSON de KPI agrégés. Un contrôle (`contains_pii`) bloque l'envoi si un email est détecté. Aucun pseudonyme n'est envoyé |
| Conservation | Cache brut (pseudonymisé) purgé automatiquement après `privacy.retention_days` (30 j par défaut). Historique `data/historique.db` : KPI agrégés, textes générés et notes des évaluateurs (identifiés par un prénom/initiale choisi) ; aucune donnée personnelle des contributeurs. À supprimer en fin de module (`python -m src.history supprimer ID` ou suppression du fichier) |
| Secrets | `.env` non commité, `.env.example` fourni |
| Palier gratuit Gemini | Les données envoyées peuvent servir à l'amélioration des modèles : acceptable ici car seuls des KPI agrégés sont transmis |

Limite : un pseudonyme salé reste une donnée **pseudonymisée** (pas anonyme) tant que le sel existe ; ne jamais commiter le sel.

## 2. Limites à discuter en soutenance
- **Hallucinations** : la vérification porte sur la *valeur* des nombres (un nombre faux mais présent ailleurs dans les KPI passe) ; elle ne détecte pas les erreurs de raisonnement (« en hausse » à tort), ni les mauvaises associations nombre/KPI.
- **Tolérance d'arrondi** : `tol_abs`/`tol_rel` acceptent des arrondis ; un entier peut valider un décimal voisin.
- **Qualité des données** : l'API ne renvoie que les issues/PR *mises à jour* depuis la date de début ; « PR en attente » est donc un minorant. Fuseau UTC. Semaine lundi-dimanche.
- **Anomalies** : z-score robuste sensible au faible nombre de points (minimum 7) ; un pic peut être légitime (release).
- **Biais** : les commits mesurent mal la contribution (petits commits, squash) ; ne pas utiliser pour évaluer des personnes.
- **Dépendance au LLM** : quotas gratuits, changements de modèle, non-déterminisme résiduel malgré température 0 et seed. Le repli baseline garantit un rapport valide.
- **Coût/robustesse** : un appel par période ; en cas d'échec, régénération (max 2) puis repli.
- **Historique** : une période recalculée plus tard (données GitHub mises à jour entre-temps) peut différer ; la série temporelle retient l'exécution la plus récente, les anciennes restent consultables (`history show`).
- **Évaluation** : ROUGE contre des références manuscrites mesure la ressemblance, pas la vérité ; l'évaluation humaine (2 annotateurs, kappa) est indispensable.
