# Agent d’ordonnancement de production

Projet du groupe [Projet_iadev-](https://github.com/bouthaina2004/Projet_iadev-).

Application de simulation du **Job-Shop Scheduling Problem (JSSP)**. À partir d’un atelier de référence, l’utilisateur calcule un planning initial, déclare un aléa et compare les horaires révisés. Google OR-Tools CP-SAT calcule les plannings. Un agent local explique en français les écarts à partir des résultats.

[Installation locale](#installation-locale) · [Docker Compose](#docker-compose) · [Tests](#tests-et-résultats) · [Guide détaillé](explanation.md)

## Contexte industriel et objectifs

Un ordre de fabrication suit une gamme imposée. Si une machine tombe en panne, décaler toutes ses opérations peut laisser d’autres machines inutilisées et compromettre des livraisons. À l’inverse, modifier de nombreux horaires pour gagner quelques minutes impose un effort de coordination à l’atelier.

L’objectif est de construire un planning réalisable, d’évaluer le coût d’un événement et de donner au responsable de production les moyens d’arbitrer entre fin de production, respect des échéances et stabilité des horaires.

## Fonctionnalités principales

1. Choisir une instance J2 et une limite de résolution de 1 à 20 secondes par calcul (5 par défaut).
2. Sélectionner un profil d’arbitrage, puis ajuster les trois poids si nécessaire.
3. Déclarer une panne, un ordre urgent ou une rupture de matière.
4. Cliquer sur **Calculer & Replanifier avec l’Agent**. Le planning initial est mis en cache.
5. Comparer les deux diagrammes de Gantt, consulter les indicateurs et filtrer les opérations modifiées par ordre ou machine.
6. Poser une question à l’agent, par exemple « Quelles opérations du job 12 ont changé de créneau ? ».
7. Accepter ou refuser la proposition dans **Validation du planning**. Consulter les décisions et les appels aux outils dans **Historique et audit**.

## Architecture de l’application

Docker Compose définit un seul service, `app`. Le conteneur **jssp-app** exécute Streamlit, le solveur et l’agent. **Ollama s’exécute directement sur Windows** et conserve le modèle sur l’hôte.

```mermaid
flowchart LR
    subgraph host["Windows"]
        browser["Navigateur"]
        data["data/J2.json"]
        ollama["Ollama Windows · qwen2.5:1.5b-instruct"]
        subgraph app["Docker Desktop · jssp-app"]
            ui["Streamlit · 8501"]
            loader["Chargeur J2"]
            solver["OR-Tools CP-SAT"]
            agent["LangGraph et LangChain"]
            tools["Outils d’inspection et de simulation"]
            loader --> ui
            ui <-->|Historique et décisions| audit["Audit SQLite"]
            agent -->|Appels et erreurs| audit
            ui -->|Instance et poids| solver
            solver -->|Plannings et indicateurs| ui
            ui -->|Résultats et question| agent
            agent -->|Explication| ui
            agent <--> tools
            tools -->|Simulation de reprise| solver
        end
        browser <-->|127.0.0.1:8501| ui
        data -->|Montage /app/data| loader
        audit --> db["Windows · data/audit.sqlite3"]
        agent <-->|http://host.docker.internal:11434| ollama
    end
```

La limite du conteneur est de **1 280 Mio (1,25 Gio) et 1,5 CPU**. La mémoire du modèle chargé par Ollama sous Windows est comptabilisée séparément. Les variables de threads OpenMP, OpenBLAS et MKL sont fixées à 1. La replanification CP-SAT utilise deux travailleurs de recherche.

## Technologies utilisées

| Composant | Usage |
|---|---|
| Python 3.11, Docker Desktop et Compose | Exécution locale ou dans une image Python 3.11 slim |
| OR-Tools 9.15.6755 | Modélisation et résolution CP-SAT |
| Streamlit 1.68.0, pandas 3.1.2, Plotly 7.2.0 | Interface, tableaux et diagrammes de Gantt |
| LangGraph 1.3.3, LangChain Core et langchain-ollama 1.2.0 | Orchestration, messages et outils |
| Ollama et Qwen2.5 Instruct 1,5B | Inférence locale sans clé d’API de LLM |
| Hugging Face Hub, python-dotenv | Récupération de J2 si nécessaire et configuration locale |

Les versions des dépendances Python sont fixées dans [requirements.txt](requirements.txt).

## Structure du dépôt

```text
.
├── data/J2.json
├── scripts/                   # benchmark.py, analyze.py, evaluate_agent.py, check_corrected.py
├── results/                   # Première campagne et archives des plannings
│   └── corrected/             # Campagne finale et essais ciblés
├── .github/workflows/ci.yml
├── integration/test_ollama_live.py
├── src/
│   ├── __init__.py
│   ├── data_loader.py
│   ├── audit.py              # Journal SQLite et contrôle des décisions
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── graph.py           # Orchestration LangGraph
│   │   ├── explainer.py       # Client Ollama et génération du bilan
│   │   └── tools.py           # Inspection et simulation
│   ├── solver/
│   │   ├── __init__.py
│   │   ├── model.py           # Planning initial
│   │   └── replanner.py       # Replanification et indicateurs
│   └── ui/app.py              # Interface Streamlit
├── tests/
│   ├── test_agent.py
│   ├── test_audit.py
│   ├── test_data_loader.py
│   ├── test_machine_kpis.py
│   └── test_supply_delay.py
├── .dockerignore
├── .gitignore
├── Dockerfile
├── docker-compose.yml
├── docker-compose.full.yml
├── pyproject.toml
├── requirements-dev.txt
├── requirements.txt
├── explanation.md
└── README.md
```

## Données REALM-Bench J2

Le [chargeur](src/data_loader.py) utilise [data/J2.json](data/J2.json). Si la copie manque, il télécharge `JSSP/J2.json` depuis [GloriaGeng/REALM-Bench](https://huggingface.co/datasets/GloriaGeng/REALM-Bench) et la sauvegarde localement.

Le fichier contient **109 instances, 3 770 ordres et 63 450 opérations**. Chaque instance décrit de 15 à 100 ordres, de 10 à 20 machines et un événement.

| Événement J2 | Nombre | Prise en charge |
|---|---:|---|
| Panne machine (`machine_breakdown`) | 25 | Machine, début et durée |
| Coupure électrique (`power_outage`) | 22 | Pas de scénario multi-machine dédié |
| Rupture de matière (`supply_delay`) | 21 | Début et durée, cible choisie par l’utilisateur |
| Météo (`weather_effect`) | 21 | Pas de modèle météo |
| Arrêt du site (`emergency_shutdown`) | 20 | Pas d’arrêt global |
| **Total** | **109** | |

Le sélecteur permet de simuler les trois scénarios sur chaque atelier. L’ordre urgent est saisi manuellement. Le choix d’une instance ne déclenche pas automatiquement l’événement enregistré.

## Modélisation JSSP et résolution CP-SAT

Chaque opération possède une machine imposée, une durée entière et un numéro dans sa gamme. Les jobs sont indexés à partir de 0. L’interface exprime le temps en minutes.

- **Durée fixe** — CP-SAT crée un intervalle indivisible vérifiant `fin = début + durée`.
- **Précédence** — le début de chaque opération est au moins égal à la fin de la précédente dans le même ordre.
- **Capacité** — `NoOverlap` empêche deux intervalles de se chevaucher sur une même machine.

Le [modèle initial](src/solver/model.py) minimise le makespan, instant de fin de la dernière opération. Le [replanificateur](src/solver/replanner.py) reconstruit ensuite le modèle avec les contraintes de l’aléa et les trois critères pondérés. `OPTIMAL` certifie l’optimalité pour l’objectif choisi. `FEASIBLE` indique une solution réalisable sans preuve d’optimalité. Si le statut est `UNKNOWN`, augmenter la limite de temps avant de tirer des conclusions.

## Les trois aléas

### Panne machine

La panne ajoute un intervalle fixe à la machine concernée. Sur `TA01_disrupted`, la machine 4 est indisponible de 98 à 108 min. Une opération peut finir à 98 ou commencer à 108. Vérifier la machine proposée si l’événement J2 est d’un autre type, car l’interface utilise la machine 4 en l’absence de `machine_id`.

### Ordre urgent

L’utilisateur définit l’arrivée, deux opérations successives (machine et durée) et une échéance. Les choix de machines pour la panne et l’urgence proviennent des opérations de l’instance. Dans J2, ils vont de 1 à N. La première opération attend le plus tardif des deux instants, arrivée et instant courant. Une échéance de 0 active le calcul automatique. Le retard de cet ordre compte double dans l’objectif par défaut. Ce choix favorise la ponctualité sans garantir la livraison à temps.

### Rupture de matière première

La matière redevient disponible à `instant de rupture + durée`. J2 ne relie pas la matière à une opération. L’utilisateur choisit le job et l’opération. Sans événement compatible, les champs proposent 0 et 20 minutes. Les valeurs sont modifiables et mémorisées par instance.

Sur `TA02_disrupted`, les valeurs 22 et 21 donnent un réapprovisionnement à **43 min**. Les remplacer par 30 et 50 repousse la disponibilité à **80 min**. Seule l’opération ciblée doit attendre la matière. Les autres jobs peuvent utiliser sa machine.

Les opérations commencées avant la déclaration restent fixes. Toute autre opération doit commencer au plus tôt à l’instant courant. La déclaration précède les démarrages prévus à la même minute.

## Fonction objectif multicritère et profils d’arbitrage

La replanification minimise la somme suivante, avec des coefficients convertis en entiers à l’échelle 100 pour CP-SAT.

```text
score = w_makespan    × fin du dernier ordre
      + w_tardiness   × somme des retards pondérés
      + w_nervousness × somme des déplacements absolus des débuts
```

Pour chaque ordre, le retard vaut `max(0, fin − échéance)`. L’échéance ordinaire est estimée à 125 % de la somme des durées opératoires, arrondie à la minute. Pour l’ordre urgent, l’échéance automatique tient aussi compte de sa disponibilité. La stabilité se mesure par rapport aux opérations du planning initial. Avancer une tâche de 10 minutes et en retarder une autre de 10 ajoute 20 minutes de déplacement.

| Profil | Makespan | Retard | Nervosité |
|---|---:|---:|---:|
| Équilibré | 1,0 | 1,0 | 0,2 |
| Makespan prioritaire | 3,0 | 0,5 | 0,2 |
| Ponctualité prioritaire | 0,5 | 3,0 | 0,2 |
| Stabilité prioritaire | 0,5 | 0,5 | 2,0 |

La section **Arbitrage Multi-Critères** est l’unique source des poids pour les trois scénarios. Les curseurs vont de 0 à 5 par pas de 0,1. Les modifications manuelles persistent lors des réexécutions jusqu’à la sélection d’un autre profil. Relancer le calcul pour mesurer l’effet des changements.

## Indicateurs de performance

| Indicateur affiché | Lecture |
|---|---|
| Makespan initial et replanifié | Deux valeurs et l’écart entre elles, en minutes |
| Retard total | Cumul des minutes de retard des ordres |
| Jobs en retard | Nombre d’ordres dont la fin dépasse strictement l’échéance utilisée par CP-SAT, ordre urgent compris |
| Tâches modifiées | Opérations existantes dont le créneau a changé |
| Nervosité | Pourcentage de tâches modifiées parmi les tâches du nouveau planning |
| Décalage moyen | Moyenne des écarts absolus de début des seules tâches modifiées |
| Temps solveur | Durée de résolution de la replanification, hors réponse du modèle |

Le pourcentage de nervosité affiché et les minutes de déplacement utilisées dans la fonction objectif décrivent deux aspects différents de la stabilité.

## Agent intelligent, LangGraph, LangChain et Ollama

Le [graphe](src/agent/graph.py) enchaîne `solve_baseline → replan_breakdown → explain`. Streamlit fournit déjà les deux plannings pour le scénario choisi. Les étapes de calcul du graphe réutilisent ces résultats, ce qui évite de recalculer une panne après un ordre urgent ou une rupture.

LangChain relie `ChatOllama` au modèle **`qwen2.5:1.5b-instruct`**. Le contexte est de 4 096 jetons et la température de 0,2. Les [cinq outils](src/agent/tools.py) permettent de consulter les indicateurs, le planning d’une machine, l’impact sur un ordre et les principaux déplacements, ou de simuler une autre heure de remise en service.

Pour les trois aléas, le modèle peut choisir la première rubrique et solliciter les outils. Le bilan initial en français utilise directement les résultats du solveur. Le décalage moyen porte sur les opérations modifiées et le cumul additionne leurs déplacements absolus. Le makespan est contraint par `add_max_equality` à la dernière fin de production, y compris pour une solution réalisable sans preuve d’optimalité. Les questions de suivi en mode panne et urgence conservent le dialogue libre. Vérifier ces réponses avec les horaires affichés.

## Validation humaine et journal local

Chaque lancement reçoit un identifiant unique. Un planning révisé avec des opérations et un statut `FEASIBLE` ou `OPTIMAL` attend une décision humaine. L’utilisateur peut accepter ou refuser la proposition et, en cas de refus, choisir un motif facultatif dans la liste. Une transaction SQLite empêche une deuxième décision sur la même simulation. Pour réexaminer une décision, lancer une nouvelle simulation. Aucune décision ne déclenche d’action en atelier, dans un ERP ou dans un MES.

Les outils consultent le résultat courant ou calculent une hypothèse séparée. Une simulation de redémarrage ne remplace jamais le planning affiché. Si Ollama échoue, les indicateurs, les Gantt et la validation restent accessibles pour le planning calculé.

Ouvrir **Historique et audit** puis cocher **Consulter le journal local**. Filtrer par identifiant complet de simulation ou par type d’événement. Les événements sont présentés par pages de 100, du plus récent au plus ancien, avec un horodatage UTC. Le journal conserve les paramètres numériques, les poids, les résultats synthétiques, les durées, les statuts et les décisions. Les prompts, les réponses du modèle, les sorties brutes des outils et les messages détaillés des exceptions sont exclus.

Le [module d’audit](src/audit.py) crée `data/audit.sqlite3` via la bibliothèque standard Python. Le montage `./data:/app/data` du Compose Windows conserve le fichier entre les reconstructions. Le répertoire doit être accessible en écriture. La base est exclue de Git et du contexte de construction Docker. Protéger le dossier local et prévoir sa sauvegarde si nécessaire. Le journal ne contient ni authentification des personnes ni copie complète des plannings. Une session perdue ne permet pas de reprendre la validation depuis le seul historique.

## Installation locale

Prérequis sous Windows pour les commandes PowerShell ci-dessous : Git, Python 3.11 avec le lanceur `py` et [Ollama pour Windows](https://ollama.com/download/windows). Prévoir une connexion pour la première installation et le téléchargement du modèle.

### Préparer le dépôt et Ollama

```powershell
git clone https://github.com/bouthaina2004/Projet_iadev-.git
Set-Location Projet_iadev-
ollama list
```

Si le serveur Ollama est arrêté, ouvrir l’application Windows ou exécuter `ollama serve` dans un terminal distinct. Télécharger le modèle s’il est absent, puis vérifier le serveur.

```powershell
ollama pull qwen2.5:1.5b-instruct
Invoke-RestMethod http://localhost:11434/api/tags
```

### Lancer Streamlit sans Docker

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run src/ui/app.py
```

Ouvrir [Streamlit](http://localhost:8501). Par défaut, le client utilise `http://localhost:11434`. Les variables `OLLAMA_BASE_URL` et `OLLAMA_MODEL` peuvent être définies dans l’environnement ou un fichier local `.env` exclu du dépôt. Aucun fichier de secrets n’est requis.

## Docker Compose

### Windows avec 8 Go de RAM

Le diagramme ci-dessus correspond à [docker-compose.yml](docker-compose.yml). Ollama reste installé sur Windows. Le conteneur utilise `http://host.docker.internal:11434`. Choisir une seule des deux configurations à la fois sur le port 8501.

Installer Docker Desktop avec les conteneurs Linux et suivre la préparation du dépôt et d’Ollama ci-dessus. L’environnement Python local est facultatif. Libérer le port 8501 avant de démarrer le conteneur.

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose logs --tail 50 app
```

Ouvrir [http://127.0.0.1:8501](http://127.0.0.1:8501). Le fichier [docker-compose.yml](docker-compose.yml) publie le port sur la boucle locale et monte `./data` dans `/app/data`. Le code applicatif est copié dans l’image. Relancer la commande avec `--build` après une modification du code.

Vérifier depuis le conteneur que le serveur Windows répond et que le modèle figure dans la liste.

```powershell
docker compose exec -T app python -c "import requests; print(requests.get('http://host.docker.internal:11434/api/tags', timeout=10).json())"
docker stats --no-stream jssp-app
ollama ps
```

Si la connexion échoue, vérifier le serveur Windows, l’accessibilité du port 11434 depuis Docker Desktop et les règles réseau de l’hôte. Pour arrêter l’application, exécuter `docker compose down`. Ollama reste géré par Windows.

### Docker Full sur une machine disposant de davantage de ressources

Le fichier [docker-compose.full.yml](docker-compose.full.yml) est autonome. Après clonage, depuis la racine, exécuter avec Docker Compose v2 et un accès Internet pour le premier téléchargement.

```sh
docker compose -f docker-compose.full.yml up -d --build
docker compose -f docker-compose.full.yml ps -a
docker compose -f docker-compose.full.yml logs --tail 50 ollama-init app
```

Le service `ollama` démarre avec un contexte de 4 096 jetons. Une fois le serveur disponible, `ollama-init` télécharge `qwen2.5:1.5b-instruct` dans le volume partagé par le serveur via son API. Sa sortie avec le code 0 autorise le démarrage de `app`. L’agent utilise le réseau interne à l’adresse `http://ollama:11434`. Seule [l’interface Streamlit](http://127.0.0.1:8501) est publiée sur la boucle locale. La variable `JSSP_PORT` permet de choisir un autre port.

**Persistance.** Le volume `ollama_data` conserve le modèle. Dans cette variante, le dossier de données de l’application reste dans le conteneur. Pour conserver le journal, exécuter `docker compose -f docker-compose.full.yml cp app:/app/data/audit.sqlite3 ./audit.sqlite3` après la dernière simulation et avant `docker compose -f docker-compose.full.yml down`.

La syntaxe des deux configurations a été validée. **Le démarrage complet de Docker Full reste à tester sur une autre machine**, y compris le téléchargement, l’accès à Ollama et une simulation.

## Tests et résultats

Exécuter la suite depuis la racine avec l’une des commandes suivantes.

```powershell
# Windows avec environnement virtuel
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Conteneur en cours d’exécution
docker compose exec -T app python -m unittest discover -s tests -v
```

### Tests hors ligne et couverture

Les 41 tests de `tests/` couvrent les trois aléas, l’interface Streamlit, le graphe, les outils, les réponses incorrectes et les pannes du modèle, la validation du fichier J2 et les décisions humaines. Les appels Ollama et les téléchargements de test sont simulés. Le fichier `data/J2.json` fourni dans le dépôt est nécessaire. Les journaux SQLite des tests sont temporaires.

Avec Python 3.11, installer les outils de développement en plus des dépendances de production. Le réseau est nécessaire à l’installation initiale des paquets. Les tests suivants peuvent ensuite fonctionner hors ligne, sans GPU ni serveur de modèle.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
$env:HF_HUB_OFFLINE = "1"
$env:LANGSMITH_TRACING = "false"
.\.venv\Scripts\python.exe -m coverage run --branch --source=src -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m coverage report -m --fail-under=80
.\.venv\Scripts\python.exe -m coverage html
.\.venv\Scripts\python.exe -m coverage json -o coverage.json
.\.venv\Scripts\python.exe -m mypy src
```

Ouvrir `htmlcov/index.html` pour examiner les lignes et branches manquantes. Les rapports sont générés localement et ignorés par Git. La [configuration](pyproject.toml) inclut tout `src`. Les imports de pandas et Plotly sans annotations publiées bénéficient d’une exception mypy ciblée.

| Exécution | Tests réussis | Durée unittest |
|---|---:|---:|
| Windows, Python 3.11 avec couverture | 41/41 | 56,604 s |
| Windows, contrôle final sans couverture | 41/41 | 20,334 s |
| Conteneur Linux, 1 280 Mio et 1,5 CPU | 41/41 | 23,331 s |

Sous Windows avec coverage, la couverture combinée atteint **91,48 %**, avec 973 instructions sur 1 047 (92,93 %) et 294 branches sur 338 (86,98 %). Docker a exécuté la suite sans instrumentation. Aucune ligne exclue. Ces durées ne comprennent ni l’installation ni le typage.

Mypy a vérifié les 11 fichiers sources sans erreur. Le test d’intégration Ollama est compté séparément.

### Résultats expérimentaux

La [campagne corrigée](results/corrected/benchmark_report.md) utilise TA01, TA02 et swv05, trois répétitions et trois aléas. Les neuf références sont partagées entre scénarios au sein de chaque répétition. Les résolutions se succèdent dans Docker avec le profil Équilibré, une limite de cinq secondes, la graine de sélection 20261228 et la graine CP-SAT 1.

| Aléa | Réalisables | Makespan moyen révisé (min) | Variation moyenne | Temps moyen (s) |
|---|---:|---:|---:|---:|
| Panne machine | 9/9 | 1 626,56 | +13,72 % | 5,024 |
| Ordre urgent | 9/9 | 1 645,56 | +15,75 % | 4,999 |
| Rupture matière | 9/9 | 1 429,22 | +0,26 % | 4,996 |

Les **27 replanifications sur 27** ont le statut `FEASIBLE`. L’optimalité reste inconnue. Dans la série principale, quatre ruptures sur neuf couvraient le démarrage prévu. Les [trois essais complémentaires](results/corrected/active_supply.csv) imposent tous une attente effective de 20 minutes et respectent les contraintes. Les **39 makespans sur 39** correspondent à la fin maximale des opérations, références et essais complémentaires compris.

Les [six essais Ollama](results/corrected/agent_evaluation.csv) comprennent trois bilans français cohérents avec les KPI et trois consultations de la machine inexistante 999 correctement rejetées. Ces observations ne garantissent pas la fiabilité de tout dialogue libre.

La [première campagne](results/benchmark_report.md) conserve notamment l’écart de 14 minutes observé sur TA01. La contrainte d’égalité corrige cette anomalie. Les neuf références ayant changé avec la recherche limitée en temps, les écarts de performance entre campagnes ne permettent pas de conclure à un effet causal.

Consulter les [mesures individuelles](results/corrected/benchmark_raw.csv) et les [statistiques](results/corrected/benchmark_summary.csv). Pour reproduire les essais, suivre les commandes du rapport corrigé avec un nouveau dossier de sortie afin de préserver les deux archives.

### Intégration facultative avec Ollama

Le test dans `integration/` exige un serveur Ollama local accessible sur le port 11434 et le modèle `qwen2.5:1.5b-instruct` déjà installé. Il émet une requête réelle et vérifie que la réponse contient du texte. Il ne télécharge aucun modèle.

```powershell
$env:RUN_OLLAMA_LIVE = "1"
try {
    .\.venv\Scripts\python.exe -m unittest discover -s integration -v
} finally {
    Remove-Item Env:RUN_OLLAMA_LIVE
}
```

### Intégration continue

**À vérifier après publication** dans [GitHub Actions](https://github.com/bouthaina2004/Projet_iadev-/actions). La création de la pull request doit déclencher la première vérification de cette version si les Actions sont autorisées sur le dépôt. Un simple push sur une branche de publication ne déclenche pas le filtre de push sur `main`.

Le [workflow GitHub Actions](.github/workflows/ci.yml) est prévu pour les push sur `main` et les pull requests. Sous Ubuntu avec Python 3.11, il installe les deux fichiers de dépendances, exécute uniquement `tests/`, impose 80 % de couverture combinée et conserve les rapports HTML et JSON dans l’artefact `couverture-python` pendant 14 jours. Il lance aussi mypy et vérifie les deux fichiers Compose via `config --quiet`. Aucun déploiement ni téléchargement de modèle n’est lancé. Les résultats ci-dessus ont été obtenus en local et dans Docker. L’état du workflow distant se vérifie dans l’onglet Actions après publication.

Les tests automatisés isolent le modèle de langage. Une vérification distincte a confirmé la réponse HTTP de Streamlit et une génération réelle depuis le conteneur via `ChatOllama` sur Windows.

| Mesure de validation | Observation |
|---|---|
| Mémoire du conteneur au repos après les tests | 108,1 Mio sur 1,25 Gio |
| Modèle chargé sur Windows | 1,2 Go, 100 % CPU selon `ollama ps`, contexte de 4 096 jetons |
| Limites vérifiées avec Docker | 1 280 Mio et 1,5 CPU |

Les mesures de ressources ci-dessus proviennent d’une campagne antérieure. Ces mesures ponctuelles au repos ne donnent aucune indication sur le pic mémoire sous charge.

## Limitations et perspectives d’amélioration

- **Exécution en cours.** En mode panne ou ordre urgent, seules les opérations terminées sont figées. Étendre à ces modes la protection des opérations en cours et la borne temporelle utilisées pour la rupture.
- **Échéances.** Les dates des ordres ordinaires sont estimées à partir de `processing_time`. Une évolution possible consiste à intégrer les échéances clients.
- **Disponibilité des ressources.** La rupture concerne une seule opération, sans suivi de stock ni exploitation de `shortage_percentage`. Étendre le modèle aux nomenclatures, ruptures partielles et indisponibilités multiples.
- **Validation industrielle.** Une simulation traite un événement à la fois. Les tests de régression ne constituent pas un benchmark des 109 instances. Mesurer les temps, écarts d’optimalité et pics mémoire sur plusieurs tailles d’atelier avant un déploiement industriel.
