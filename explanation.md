# Agent d’ordonnancement de production

L’application aide un chef d’atelier à répondre à une question concrète. Après une panne ou l’arrivée d’une commande urgente, quelles opérations faut-il déplacer et avec quelles conséquences sur les délais ?

**Google OR-Tools CP-SAT calcule les horaires.** L’interface Streamlit compare les deux plannings. **Ollama exécute localement Qwen2.5 Instruct, modèle de 1,5 milliard de paramètres** (`qwen2.5:1.5b-instruct`), pour expliquer les résultats en français et répondre aux questions.

## Combien d’aléas avons-nous étudiés ?

Le fichier [J2.json](data/J2.json) contient **109 instances et 109 aléas**, soit un événement par instance. On y trouve **5 types d’aléas**. L’application permet de simuler **3 scénarios**, dont deux présents dans J2 (panne machine et rupture de matière).

| Événement dans J2 | Identifiant | Nombre | Traitement dans l’application |
|---|---|---:|---|
| Panne d’une machine | `machine_breakdown` | 25 | Blocage d’une machine pendant la panne |
| Coupure électrique | `power_outage` | 22 | Pas de blocage simultané de plusieurs machines |
| Retard d’approvisionnement | `supply_delay` | 21 | Disponibilité de la matière pour une opération |
| Perturbation météorologique | `weather_effect` | 21 | Pas de modèle météo |
| Arrêt d’urgence du site | `emergency_shutdown` | 20 | Pas d’arrêt global de l’atelier |
| **Total** | | **109** | |

Le deuxième scénario de l’interface, **l’ordre urgent** (`rush order`), est saisi par l’utilisateur. Il y en a **0** dans le fichier J2.

**En mode panne machine**, l’interface lit le premier événement pour préremplir les champs de panne sans vérifier son type. Si le champ `machine_id` manque, elle propose la machine 4. Pour les 84 événements autres qu’une panne, lancer ce scénario revient donc à simuler une panne hypothétique sur les données de l’atelier sélectionné.

## Données et problème industriel

[Le chargeur](src/data_loader.py) lit la copie locale. Si elle manque ou si le téléchargement est forcé, il récupère `JSSP/J2.json` dans le jeu de données Hugging Face `GloriaGeng/REALM-Bench`, puis enregistre une copie locale.

Les 109 ateliers de référence représentent au total **3 770 ordres de fabrication et 63 450 opérations**. Une instance contient de 15 à 100 ordres et de 10 à 20 machines. Chaque simulation porte sur une seule instance.

Dans le *Job-Shop Scheduling Problem* (JSSP), chaque ordre, ou *job*, suit une gamme d’opérations. La gamme fixe leur ordre, leur machine et leur durée. Le solveur choisit leurs heures de début. L’interface exprime le temps en minutes.

Par exemple, dans `TA01_disrupted`, le premier ordre commence par 94 minutes sur la machine 7 puis 66 minutes sur la machine 13. Si la première opération débute à 0, la deuxième peut commencer au plus tôt à 94. Si la machine 13 est occupée jusqu’à 110, cet ordre attend 16 minutes.

## Du planning initial au planning révisé

1. **Calcul initial.** [model.py](src/solver/model.py) crée un intervalle par opération avec début, durée et fin. Chaque opération attend la fin de la précédente. La contrainte `NoOverlap` empêche une machine de traiter deux opérations simultanément. Le solveur minimise la fin de la dernière opération de l’atelier, appelée *makespan*.
2. **Choix de l’aléa.** [app.py](src/ui/app.py) conserve le planning initial en cache et transmet les paramètres du scénario au [replanificateur](src/solver/replanner.py).
3. **Recalcul.** Les opérations terminées à l’instant courant restent à leurs horaires initiaux. Le solveur réorganise les autres opérations en tenant compte de l’aléa et des trois critères ci-dessous.
4. **Comparaison.** L’interface affiche les indicateurs, les diagrammes de Gantt initial et révisé et les changements filtrables par ordre ou machine. L’agent reçoit les résultats et la question de l’utilisateur.

### Scénario 1 — Panne machine

Le solveur ajoute un intervalle fixe d’indisponibilité sur la machine concernée. Dans `TA01_disrupted`, la machine 4 tombe en panne à 98 pendant 10 minutes. Une opération peut finir à 98 ou commencer à 108. Elle ne peut pas traverser la panne. Un déplacement sur cette machine peut ensuite retarder les opérations du même ordre sur d’autres machines.

### Scénario 2 — Ordre urgent

L’interface ajoute deux opérations successives, par défaut 15 minutes sur la machine 1 puis 20 sur la machine 2 dans J2. Le nouvel ordre devient disponible au plus tardif des deux instants, arrivée et instant courant. Une échéance saisie à 0 active le calcul automatique. Le retard de cet ordre compte double dans l’objectif par défaut. Les indicateurs comptent cet ordre une seule fois et utilisent son retard réel en minutes.

### Scénario 3 — Rupture de matière première

Les 21 événements `supply_delay` indiquent `type`, `resource`, `start_time`, `duration`, `shortage_percentage` et `impact`. L’interface reprend le début et la durée et affiche la ressource. Le lien entre matière et opération manque dans J2. L’utilisateur choisit donc le job et l’opération. Sans événement compatible, les valeurs initiales sont 0 et 20 minutes, modifiables. Le taux de pénurie ne sert pas à calculer un stock.

Pour une rupture à 22 min pendant 21 min, la matière revient à 43 min. Une opération prévue à 22 min doit attendre 43 min. Sa machine peut servir un autre ordre pendant ce délai. Toute opération commencée avant 22 min conserve ses horaires, même si elle est encore en cours. Les autres opérations ne peuvent plus être placées avant 22 min. Les précédences restent applicables.

## Comment le solveur arbitre-t-il ?

Le planning révisé minimise une somme pondérée. Avec les réglages par défaut, elle vaut **1 × makespan + 1 × retard pondéré + 0,2 × somme des déplacements absolus**.

| Critère | Calcul | Effet d’un poids plus élevé |
|---|---|---|
| Makespan | Heure de fin du dernier ordre | Finir la production plus tôt |
| Retard (*tardiness*) | Somme des `max(0, fin − échéance)`, avec le multiplicateur de l’ordre urgent | Réduire les minutes de retard |
| Nervosité | Somme des écarts absolus entre débuts révisés et initiaux des opérations existantes | Limiter les changements d’horaires |

Les échéances ordinaires sont estimées en multipliant la durée totale de travail de chaque ordre par 1,25, puis en arrondissant. Pour l’ordre urgent, le calcul automatique ajoute cette marge de 25 % au travail à partir de sa disponibilité. Ces échéances sont des hypothèses de simulation. Le nombre d’ordres en retard et le cumul de minutes de retard mesurent deux choses différentes.

Par exemple, avancer une opération de 10 minutes et en repousser une autre de 10 ajoute 20 minutes de nervosité, soit 4 points au poids par défaut. Si cela réduit le makespan de 5 minutes sans modifier les retards, le score baisse de 1 point.

Les quatre profils de la section « Arbitrage Multi-Critères » initialisent les trois curseurs. Les ajustements manuels sont conservés jusqu’au changement de profil et alimentent directement les trois scénarios.

## Agent conversationnel et Ollama

[LangGraph](src/agent/graph.py) organise trois étapes, `solve_baseline → replan_breakdown → explain`. Quand Streamlit fournit déjà les deux plannings, le graphe saute les calculs et passe à l’explication. C’est aussi ainsi qu’il accepte un ordre urgent, calculé dans l’interface avant l’appel au graphe.

[L’explicateur](src/agent/explainer.py) utilise LangChain et `ChatOllama`. Le modèle configuré dans Python et Docker Compose est **`qwen2.5:1.5b-instruct`**. Le paquet Python `ollama==0.6.5` est le client. Ollama fonctionne sur Windows. Pour les trois aléas, le modèle peut choisir la rubrique prioritaire et appeler les outils. Le bilan initial provient des horaires et des KPI du solveur.

| Paramètre | Valeur configurée |
|---|---|
| Modèle et serveur | `OLLAMA_MODEL` et `OLLAMA_BASE_URL`, configurables via l’environnement ou `.env` en local |
| Adresse locale / réseau Docker | `http://localhost:11434` / `http://host.docker.internal:11434` |
| Température | 0,2 |
| Contexte / génération maximale | 4 096 / 900 jetons (100 pour un bilan structuré) |
| Délai demandé au client | 60 secondes |
| Tours d’appels aux outils | 4 maximum en dialogue libre, un tour pour un bilan structuré |

L’agent dispose de [cinq outils](src/agent/tools.py).

| Outil | Question possible |
|---|---|
| `get_replan_kpis` | De combien la fin de production a-t-elle changé ? |
| `get_machine_schedule` | Quelles opérations passent sur la machine 4 ? |
| `get_job_impact` | Quelles opérations de cet ordre ont changé ? |
| `list_top_shifts` | Quels sont les dix plus grands déplacements ? |
| `simulate_machine_restart` | Que se passerait-il si la machine redémarrait plus tôt ? |

La simulation de redémarrage appelle le solveur pour explorer une hypothèse. Pour vérifier une explication du modèle, comparer les chiffres aux résultats du solveur et aux diagrammes de Gantt.

## Technologies et exécution

Les versions Python sont fixées dans [requirements.txt](requirements.txt). Les principales bibliothèques sont OR-Tools 9.15.6755, Streamlit 1.68.0, pandas 3.1.2 pour les tableaux, Plotly 7.2.0 pour les graphiques, LangGraph 1.3.3 et langchain-ollama 1.2.0. Le chargeur utilise Hugging Face Hub et la configuration locale utilise python-dotenv.

Depuis la racine du projet, avec Docker Compose disponible, lancer

```powershell
docker compose up --build
```

Le [Dockerfile](Dockerfile) utilise Python 3.11 slim. [Compose](docker-compose.yml) lance uniquement `jssp-app` et monte `./data` dans `/app/data`. Démarrer Ollama sous Windows et télécharger le modèle avant le lancement. [Instructions détaillées](README.md).

Pour une exécution locale sous Windows avec Python et Ollama déjà installés et le serveur Ollama actif, lancer depuis la racine

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen2.5:1.5b-instruct
.\.venv\Scripts\python.exe -m streamlit run src/ui/app.py
```

## Vérification et limites

Un essai direct de CP-SAT sur `TA01_disrupted` (15 ordres, 15 machines, instant courant 0, limite de 2 secondes par calcul) a donné les résultats suivants.

| Calcul | Opérations planifiées | Statut |
|---|---:|---|
| Initial | 225 | FEASIBLE |
| Panne de la machine 4 de 98 à 108 | 225 | FEASIBLE |
| Ordre urgent de deux opérations ajouté au planning initial | 227 | FEASIBLE |

Le contrôle a confirmé qu’aucune opération de la machine 4 ne chevauchait la panne. Les deux scénarios ont été testés séparément. Cet essai couvre le solveur seul.

- **Qualité de solution.** `FEASIBLE` indique un planning réalisable. `OPTIMAL` indique que le solveur a prouvé son optimalité. L’interface accorde de 1 à 20 secondes par calcul, avec 5 secondes par défaut. Les horaires peuvent varier entre exécutions.
- **Instant courant en mode panne et ordre urgent.** Seules les opérations déjà terminées sont figées. Le modèle peut déplacer une opération en cours ou replacer une opération existante avant l’instant courant. Il faut donc vérifier ces horaires avant toute application en atelier.
- **Périmètre.** L’interface étudie un scénario à la fois. Les résultats de cet essai ne mesurent pas la performance sur les 109 instances.
