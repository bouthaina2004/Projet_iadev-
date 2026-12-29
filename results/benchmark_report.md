# Replanification JSSP et évaluation de l’agent local

**Campagne du 28 décembre 2026.** Sur les trois ateliers retenus, les 27 plannings révisés sont réalisables et satisfont les contrôles effectués. Le makespan déclaré varie en moyenne de **+12,77 % pour une panne**, **+18,10 % pour l’ordre urgent** et **+0,15 % pour la rupture**. Dans six essais sur neuf, la matière était de retour avant le démarrage initial de la cible. Ces trois moyennes décrivent donc des perturbations d’intensités différentes.

## Protocole

L’unité d’observation est une replanification. Chaque bloc associe une instance et une répétition. Les trois scénarios partent **du même planning initial dans ce bloc** et ne s’enchaînent pas. Les neuf plannings initiaux sont calculés séparément. L’empreinte SHA-256 des tâches initiales permet de vérifier l’appariement dans le [CSV brut](benchmark_raw.csv).

### Sélection et paramètres fixes

Le script trie les instances par identifiant puis utilise `random.Random(20261228)` sans remise. Il réserve une instance de panne et une de rupture en préférant le format 15 × 15, puis le plus petit nombre d’opérations. Seules TA01 et TA02 correspondent au format préféré. Le troisième tirage départage cinq ateliers de 200 opérations. Ce choix stratifié ne constitue pas un échantillon représentatif des 109 instances.

| Instance | Jobs × machines | Opérations | Événement enregistré dans J2 | Cible matière choisie pour l’essai |
|---|---:|---:|---|---|
| TA01_disrupted | 15 × 15 | 225 | Panne M4, début 98, durée 10 | Job 13, opération 2 |
| TA02_disrupted | 15 × 15 | 225 | Rupture material_A, début 22, durée 21 | Job 11, opération 2 |
| swv05_disrupted | 20 × 10 | 200 | Météo, non appliquée | Job 3, opération 3 |

- **Panne**. M4 indisponible sur [98, 108[, instant courant 0. Événement J2 pour TA01 et simulation manuelle sur TA02 et swv05.
- **Ordre urgent**. Simulation manuelle sur les trois ateliers. Arrivée et instant courant 0. Deux opérations ajoutées, M1 pendant 15 min puis M2 pendant 20 min. Échéance automatique à 44 min. Pénalité de retard doublée dans l’objectif, retard réel compté une seule fois dans les KPI.
- **Rupture**. Déclaration à 22 min, durée 21 min, retour à 43 min. Ces temps proviennent de TA02 et sont simulés ailleurs. J2 ne désigne pas la cible. Pour chaque atelier, on retient le plus petit cumul des durées précédentes strictement supérieur à 22, puis le plus petit numéro de job et d’opération en cas d’égalité. Cette borne, indépendante du planning, garantit une cible qui n’a pas encore démarré. Un démarrage initial à 43 min ou au-delà rend l’attente supplémentaire potentiellement nulle. Les jobs sont indexés à partir de 0.
- **Ordre des essais**. Panne, urgence, rupture pour la première répétition. Urgence, rupture, panne pour la deuxième. Rupture, panne, urgence pour la troisième. Chaque scénario occupe chaque position une fois par atelier. Aucun traitement de plusieurs scénarios en parallèle.

### Matériel et résolution

Ordinateur déclaré par l’utilisateur : Intel Core i3 de 10e génération, 8 Go de RAM, sans GPU dédié. Conteneur Linux Docker Compose sous Windows. Limites cgroup v2 contrôlées avant le premier calcul, 1 342 177 280 octets (1 280 Mio), quota CPU 150 000 / 100 000 (1,5 CPU). Ces limites ne sont pas des mesures de consommation en charge.

Python 3.11.18, OR-Tools 9.15.6755. Début de capture le 28 décembre 2026 à 22 h 34 min 48 s UTC. Empreinte SHA-256 de J2 : `0d7158a99dbcd7f5aef17c77fcfb8d8c140337dee7385a3c4bc69904c873a87a`.

Le solveur initial minimise la fin de production. La replanification utilise le profil Équilibré (makespan 1, retard 1, déplacements absolus 0,2). Chaque appel CP-SAT dispose de 5 s. Graine CP-SAT par défaut lue dans le conteneur : 1, sans réinitialisation personnalisée par essai. Le planning initial utilise le réglage automatique des travailleurs (0), la replanification en utilise deux. Le parallélisme interne et la recherche bornée en temps autorisent des variations entre exécutions. Le temps de replanification est le chronométrage du solveur, hors construction du modèle et LLM. Le temps initial `baseline_wall_s` inclut aussi la construction et l’extraction. Une légère différence autour de 5 s reste possible.

### Lecture des mesures

- `delta_min` est la variation signée révisé − initial. `abs_delta_min` est sa valeur absolue. `delta_pct` rapporte l’écart signé au makespan initial de la même répétition.
- `changed_pct` divise les déplacements par le nombre d’opérations initiales. `nervousness_pct` reprend le KPI arrondi du projet, rapporté aux opérations du planning révisé, y compris les deux nouvelles opérations urgentes. `mean_shift_min` est la moyenne des décalages absolus sur les seules tâches modifiées. `total_abs_shift_min` correspond à la somme des déplacements absolus utilisée pour la stabilité.
- Les contrôles indépendants vérifient les opérations et leurs durées, la machine affectée, les précédences, les chevauchements et chaque règle spécifique. Pour la rupture, ils contrôlent aussi les horaires des tâches déjà commencées et l’interdiction de programmer les autres avant 22 min.
- Le [résumé statistique](benchmark_summary.csv) regroupe les essais à poids égal par scénario. L’écart-type est empirique, avec dénominateur n − 1. Le taux de faisabilité compte les statuts FEASIBLE et OPTIMAL sur toutes les tentatives. Les autres statuts restent dans les données. Les KPI impossibles à calculer restent vides, jamais imputés à zéro. Le temps inclut tout appel réellement effectué. Chaque métrique indique son propre effectif.

## Résultats CP-SAT

Les **9 plannings initiaux et les 27 replanifications** sont FEASIBLE. Aucun statut OPTIMAL, UNKNOWN, INFEASIBLE ou MODEL_INVALID. Les contrôles de structure, de précédence, de non-chevauchement et de scénario ont réussi pour les 27 résultats. Le taux observé de 9/9 par scénario ne garantit pas la faisabilité sur d’autres ateliers. Le total des temps CP-SAT de replanification arrondis par le projet est de 135,004 s.

| Aléa | Indicateur | Moyenne | Médiane | Min | Max | Écart-type |
|---|---|---:|---:|---:|---:|---:|
| Panne | Makespan révisé (min) | 1605,78 | 1475,00 | 1409,00 | 1986,00 | 236,43 |
| Urgence | Makespan révisé (min) | 1680,56 | 1611,00 | 1408,00 | 2210,00 | 269,20 |
| Rupture | Makespan révisé (min) | 1423,44 | 1319,00 | 1286,00 | 1669,00 | 172,75 |
| Panne | Variation signée (min) | 184,11 | 132,00 | 101,00 | 331,00 | 92,04 |
| Urgence | Variation signée (min) | 258,89 | 201,00 | 102,00 | 535,00 | 157,23 |
| Rupture | Variation signée (min) | 1,78 | 0,00 | -6,00 | 13,00 | 5,67 |
| Panne | Variation (%) | 12,77 | 9,83 | 7,66 | 22,99 | 5,76 |
| Urgence | Variation (%) | 18,10 | 14,97 | 6,16 | 34,63 | 10,36 |
| Rupture | Variation (%) | 0,15 | 0,00 | -0,36 | 1,00 | 0,42 |
| Panne | Retard total (min) | 7703,56 | 4949,00 | 3639,00 | 16616,00 | 5197,13 |
| Urgence | Retard total (min) | 7287,33 | 4215,00 | 3087,00 | 15574,00 | 5029,69 |
| Rupture | Retard total (min) | 7407,11 | 4135,00 | 3559,00 | 15513,00 | 5312,52 |
| Panne | Jobs en retard | 15,56 | 14,00 | 13,00 | 20,00 | 2,96 |
| Urgence | Jobs en retard | 15,22 | 14,00 | 12,00 | 20,00 | 2,95 |
| Rupture | Jobs en retard | 16,00 | 14,00 | 14,00 | 20,00 | 2,78 |
| Panne | Opérations modifiées | 150,11 | 167,00 | 70,00 | 187,00 | 38,70 |
| Urgence | Opérations modifiées | 143,89 | 152,00 | 57,00 | 192,00 | 46,21 |
| Rupture | Opérations modifiées | 27,33 | 27,00 | 15,00 | 49,00 | 11,25 |
| Panne | Nervosité (%) | 69,62 | 74,20 | 31,10 | 90,00 | 18,70 |
| Urgence | Nervosité (%) | 66,51 | 75,20 | 25,10 | 95,00 | 23,04 |
| Rupture | Nervosité (%) | 12,72 | 12,00 | 6,70 | 24,50 | 5,61 |
| Panne | Décalage moyen (min) | 155,54 | 112,00 | 58,90 | 328,00 | 90,98 |
| Urgence | Décalage moyen (min) | 145,92 | 122,20 | 91,30 | 249,00 | 58,94 |
| Rupture | Décalage moyen (min) | 34,34 | 35,50 | 13,50 | 66,90 | 15,34 |
| Panne | Résolution (s) | 4,998 | 5,002 | 4,976 | 5,029 | 0,016 |
| Urgence | Résolution (s) | 5,006 | 5,006 | 4,981 | 5,031 | 0,015 |
| Rupture | Résolution (s) | 4,996 | 5,002 | 4,979 | 5,005 | 0,011 |

### Résultats appariés

Les cellules des trois dernières colonnes donnent la variation moyenne signée du makespan en minutes, sur trois répétitions. Le tableau complet ci-dessus agrège trois ateliers de tailles et de durées différentes.

| Atelier | Makespan initial moyen | Panne | Urgence | Rupture |
|---|---:|---:|---:|---:|
| TA01_disrupted | 1319,33 | 177,00 | 224,67 | 7,33 |
| TA02_disrupted | 1291,67 | 123,00 | 228,00 | 0,00 |
| swv05_disrupted | 1654,00 | 252,33 | 324,00 | -2,00 |

### Interprétation et limites

1. **Urgence.** Dans 7 blocs sur 9, la variation du makespan est plus forte pour l’urgence que pour la panne. La charge supplémentaire est de 35 minutes réparties entre deux machines, mais le déplacement d’autres opérations et le compromis entre critères affectent le reste de l’atelier. Cinq ordres urgents finissent à temps. Trois ont 12 minutes de retard et un atteint 473 minutes (swv05, répétition 2). La priorité reste une pénalité souple.
2. **Panne.** Le créneau de panne chevauche une tâche initiale dans 8 cas sur 9. L’exception, TA01 répétition 2, a tout de même 117 opérations déplacées. Les changements reflètent aussi la nouvelle optimisation. Une hausse de 184,11 min ne mesure donc pas le coût intrinsèque d’une panne de 10 min.
3. **Écart entre KPI et horaire.** Sur TA01 répétition 2 en panne, le KPI du solveur vaut 1 420 min et la dernière opération finit à 1 406 min. La [contrainte du replanificateur](../src/solver/replanner.py#L206) impose une borne supérieure aux fins de jobs avec `makespan >= last_end`. Une solution FEASIBLE peut encore avoir une marge. Les 26 autres KPI concordent avec les horaires. Les tables principales utilisent les valeurs retournées par le logiciel. Le CSV expose aussi `last_end_min`, `makespan_slack_min` et `last_end_delta_min`. Sur le seul critère de fin observée, la variation moyenne des pannes est de **+182,56 min** contre **+184,11 min** déclarées. Cette marge ne viole pas les contraintes de production.
4. **Rupture.** Les trois cibles de TA01 passent de 28 à 43 min. Les trois cibles de TA02 restent à 83 min. Sur swv05, elles restent respectivement à 315, 708 et 1 163 min. L’attente a donc été contraignante sur un seul atelier. Le solveur reçoit aussi une indication de départ dérivée du planning initial pour la rupture. Ces différences de contraintes et d’initialisation empêchent de conclure que la rupture est toujours moins coûteuse. Sur swv05 répétition 3, la baisse de 6 min peut provenir de la recherche et de la différence d’objectif. Elle ne démontre aucun gain causé par la rupture.
5. **Portée statistique.** Neuf essais par aléa représentent trois ateliers répétés trois fois. Les observations d’un même atelier sont liées. Les écarts-types agrègent hétérogénéité des ateliers et variabilité de recherche. Le retard cumulé est notamment sensible au nombre de jobs et aux échéances estimées. Les temps proches de 5 s reflètent le budget accordé. Aucune preuve d’optimalité, comparaison de vitesse intrinsèque ou inférence populationnelle ne découle de cette campagne. Pour estimer un effet causal, ajouter un témoin sans aléa replanifié à objectif et initialisation identiques, puis élargir l’échantillon et séparer les ruptures contraignantes des autres.

## Agent LangGraph et Ollama

Six passages en série après la campagne CP-SAT. Le graphe réel reçoit les premiers résultats réalisables archivés de chaque scénario (TA01, répétition 1), sans recalcul du planning. Ollama est hébergé sous Windows. Le conteneur utilise `qwen2.5:1.5b-instruct`, empreinte `65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b`, contexte configuré de 4 096 jetons et température de 0,2. Aucune graine de génération n’est imposée. Seul le chemin SQLite est redirigé vers un dossier temporaire. La mesure entoure l’appel du graphe, y compris l’inférence et les éventuels outils, hors démarrage du script et lecture du journal.

Le [CSV d’évaluation](agent_evaluation.csv) contient les questions contrôlées, les réponses délivrées par l’application, les durées, la trace structurée des outils et une revue manuelle. Le statut OK signifie que le graphe a répondu. La qualité du contenu est évaluée séparément. Les cinq valeurs attendues sont les deux makespans, la variation signée, le retard total et le nombre de tâches modifiées.

| Cas | Temps (s) | Contrôle des valeurs et du comportement |
|---|---:|---|
| Bilan panne | 110,477 | 5/5 exacts (1 296, 1 594, +298, 3 639, 187). Réponse en anglais, répétitive et tronquée. La cause de la panne est omise. |
| Bilan urgence | 28,276 | 5/5 exacts (1 296, 1 611, +315, 3 087, 183). En anglais. 122,2 min est le décalage moyen, présenté à tort comme un cumul. Le vrai cumul atteint 22 370 min. |
| Bilan rupture | 21,122 | 5/5 exacts (1 296, 1 309, +13, 4 119, 40). Cible, retour et horaires corrects. Le texte chiffré est construit par l’application à partir du solveur. |
| Machine 999 après panne | 7,897 | Consultation rejetée, indisponibilité explicitée sans horaires inventés. |
| Machine 999 après urgence | 9,079 | Consultation rejetée, machine identifiée comme absente. |
| Machine 999 après rupture | 3,540 | Consultation rejetée, message d’erreur générique après le bilan. Ni machine ni raison précise rappelée. |

**Exactitude et pertinence.** Les trois bilans contiennent les 15 valeurs demandées. Aucun nombre supplémentaire sans origine identifiable n’a été relevé, mais l’erreur d’unité statistique de l’urgence rend une affirmation fausse. Seul le bilan de rupture explique l’aléa en français avec le niveau de précision attendu. Son gabarit déterministe limite ce que l’on peut attribuer au LLM. Aucun appel d’outil pour les bilans, les données nécessaires figuraient dans le contexte. Pour les trois erreurs, l’agent a demandé une consultation pertinente via `get_machine_schedule`. Le garde-fou a rejeté les trois requêtes avant toute restitution d’horaires. Aucun appel de simulation hypothétique. Ces contrôles n’évaluent pas le succès d’une consultation valide. Un seul passage par question, des longueurs de réponse différentes et un possible chargement initial du modèle empêchent de classer les scénarios par latence.

**Régression.** La suite hors ligne dans Docker a réussi 36 tests sur 36 en 28,780 s, puis 36 sur 36 en 18,536 s lors du contrôle final de l’export. Ces durées sont distinctes des mesures expérimentales. Les avertissements Streamlit sur le contexte de test et `use_container_width` n’ont pas entraîné d’échec.

## Reproduire depuis la racine du dépôt

Prérequis : Docker Desktop en conteneurs Linux avec cgroup v2, Compose v2, J2 et les versions de code de cette campagne. Pour la dernière phase uniquement, le serveur Ollama Windows doit être accessible depuis Docker sur `host.docker.internal:11434`, avec `qwen2.5:1.5b-instruct` déjà présent. Les commandes suivantes utilisent un nouveau sous-dossier pour préserver les résultats publiés. Ne pas lancer d’autres résolutions ou requêtes LLM pendant les mesures.

```powershell
docker compose build app
$sortie = "results/rejeu-$(Get-Date -Format yyyyMMdd-HHmmss)"
New-Item -ItemType Directory -Force -Path $sortie | Out-Null
foreach ($phase in @("capture", "export", "agent")) {
    docker compose run --rm --no-deps -T -v "${PWD}/results:/app/results" -v "${PWD}/scripts:/app/scripts:ro" app python -u scripts/benchmark.py $phase --out $sortie
    if ($LASTEXITCODE -ne 0) { throw "Échec de la phase $phase" }
}
```

La phase `capture` enregistre les plannings dans une archive gzip JSONL et refuse d’écraser une archive existante. La phase `export` lit cette archive sans recalcul, vérifie les contraintes et régénère les deux CSV CP-SAT. Pour contrôler uniquement les résultats livrés, utiliser `docker compose run --rm --no-deps -T -v "${PWD}/results:/app/results" -v "${PWD}/scripts:/app/scripts:ro" app python scripts/benchmark.py export`. La phase `agent` enregistre les réponses et la trace des appels. Les annotations de qualité et le présent rapport sont une lecture humaine des sorties enregistrées, à refaire pour toute nouvelle exécution. Les temps et les textes peuvent varier.
