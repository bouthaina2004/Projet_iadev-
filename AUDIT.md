# Audit de conformité — Agent d’ordonnancement de production

Révision locale examinée : `a9ec473`, branche `main`. Les verdicts portent sur les dix critères communiqués. Aucun seuil ni barème chiffré du professeur n’a été fourni. L’audit distingue les mécanismes présents dans le dépôt des vérifications réalisées ponctuellement.

## Grille de conformité

| Critère | Verdict | Éléments vérifiés et limites | Recommandation |
|---|---|---|---|
| 1. Tests unitaires et d’intégration | Conforme | [tests/test_supply_delay.py](tests/test_supply_delay.py) contient 5 tests directs du replanificateur et 4 tests Streamlit AppTest. CP-SAT est réel. Les tests concernés remplacent le modèle ou l’explication par un double. | Isoler les tests des outils, du chargement et des erreurs réseau. Ajouter un essai Ollama facultatif. |
| 2. Couverture | Partiellement conforme | 75 % combinés mesurés pendant cet audit. Ni configuration de couverture, ni rapport automatique, ni seuil dans le dépôt. | Ajouter coverage aux dépendances de développement, publier le rapport par module en CI et définir un seuil avec le professeur. |
| 3. Typage Python | Partiellement conforme | Dataclasses dans [model.py](src/solver/model.py) et [replanner.py](src/solver/replanner.py), TypedDict dans [graph.py](src/agent/graph.py). Analyse AST de src avec fonctions imbriquées incluses : 23 signatures sur 27 ont tous leurs paramètres et leur retour annotés. Usage de Any, notamment dans [tools.py](src/agent/tools.py). Aucun contrôle statique automatisé. | Typer build_scheduling_agent, lateness, plot_gantt et apply_arbitration_profile. Déclarer les champs propres à la panne facultatifs dans AgentState. Ajouter mypy ou Pyright. |
| 4. Erreurs et garde-fous | Partiellement conforme | [replanner.py](src/solver/replanner.py) valide la rupture. [app.py](src/ui/app.py) arrête ce scénario si le planning est vide. [explainer.py](src/agent/explainer.py) limite les tours d’outils. Les exceptions du client LLM peuvent interrompre l’affichage. Certaines erreurs d’outils en mode rupture sont ignorées. | Valider les machines et les intervalles, refuser trois poids nuls, traiter les statuts sans solution dans les trois modes et permettre l’affichage du planning si Ollama échoue. |
| 5. Journalisation | Non conforme | Les appels dans [explainer.py](src/agent/explainer.py) et [tools.py](src/agent/tools.py) ne produisent pas de journal d’audit. Les ToolMessage restent dans la conversation en mémoire. LANGSMITH_TRACING est désactivé dans [Compose](docker-compose.yml). | Journaliser localement identifiant de simulation, horodatage, outil, paramètres filtrés, durée, statut et erreurs. Éviter les secrets et les questions intégrales. |
| 6. Validation humaine | Partiellement conforme | Dans [app.py](src/ui/app.py), l’utilisateur choisit les paramètres, lance la simulation et examine le résultat. Aucun planning n’est exécuté dans un atelier. Il manque une étape explicite d’acceptation ou de refus après calcul. | Distinguer proposition, acceptation et rejet. Conserver la décision, le motif et la version du planning. Invalider l’acceptation si les entrées changent. |
| 7. Reproductibilité Docker | Partiellement conforme | [Dockerfile](Dockerfile), [requirements.txt](requirements.txt), [docker-compose.yml](docker-compose.yml) et données versionnés. Le déploiement actuel nécessite Ollama et le modèle côté Windows. L’image Python utilise un tag évolutif. | Tester la variante autonome sur une autre machine, figer l’image de base et consigner les versions et empreintes du modèle et des données. |
| 8. GitHub Actions | Non conforme | Aucune configuration versionnée dans .github/workflows à la révision auditée. Aucune exécution distante revendiquée. | Sur push et pull_request, installer Python 3.11, les dépendances et coverage, lancer la suite sans LLM, publier le rapport et vérifier les deux fichiers Compose. |
| 9. Mesures réelles | Partiellement conforme | Trois essais directs dans Docker sur TA02 ci-dessous. [replanner.py](src/solver/replanner.py) expose temps et indicateurs. Le dépôt ne contient pas de campagne répétée avec historique de mesures. | Répéter chaque scénario avec et sans perturbation à objectif identique. Exporter paramètres, statuts, écarts, temps et dispersion sur plusieurs tailles d’atelier. |
| 10. Documentation | Partiellement conforme | [README.md](README.md) présente le déploiement réel, les tests, les profils et les limites. [explanation.md](explanation.md) illustre l’urgence sur la machine 0, absente des instances J2. Son ancien essai porte sur deux scénarios. | Corriger l’exemple après validation du choix des machines, dater les campagnes, ajouter les résultats des trois aléas et distinguer les deux modes de déploiement. |

## Points prioritaires avant soutenance

1. **Machines**. Les 109 instances de [J2.json](data/J2.json) ont pour bornes 1 et N. Les deux champs d’ordre urgent dans [app.py](src/ui/app.py#L198) vont de 0 à N−1. La valeur 0 crée une capacité fictive dans le solveur, tandis que N est inaccessible. Le champ de panne autorise 0 à 100 même si la machine n’existe pas. Proposer les identifiants réellement présents dans les gammes. Conserver l’indexation des jobs à partir de 0.
2. **Indicateurs**. La fonction compute_late_jobs_count dans l’interface ignore processing_time pour les opérations J2. Le compteur de jobs en retard en panne et en urgence peut donc surestimer le résultat. La table ci-dessous utilise le retard cumulé du solveur. En cas de poids nul, recalculer les indicateurs à partir des horaires effectifs au lieu de supposer que chaque variable de pénalité est minimisée.
3. **Continuité du planning**. En panne et en urgence, seules les tâches terminées sont figées. Le comportement des tâches en cours est documenté. Faire valider les règles métier avant de le changer.
4. **Traçabilité et CI**. Les deux critères absents du dépôt sont le journal des actions et le workflow GitHub Actions. Les traiter séparément de la configuration Docker.

## Exécution des tests et couverture

Dans un conteneur temporaire de l’image de l’application, Python 3.11, coverage 7.18.1, sans modification de requirements.txt. **9 tests réussis en 24,493 s** selon unittest. La durée inclut l’instrumentation des tests, sans téléchargement ni création du conteneur. Le README décrit une exécution antérieure sans cette instrumentation.

```powershell
docker compose build app
docker compose run --rm --no-deps -T app sh -c 'python -m pip install --no-cache-dir coverage==7.18.1 && python -m coverage run --branch --source=src -m unittest discover -s tests -v && python -m coverage report'
```

| Fichier | Instructions | Non exécutées | Couverture combinée instructions et branches |
|---|---:|---:|---:|
| src/agent/explainer.py | 100 | 62 | 30 % |
| src/agent/graph.py | 54 | 17 | 65 % |
| src/agent/tools.py | 46 | 29 | 33 % |
| src/data_loader.py | 26 | 14 | 44 % |
| src/solver/model.py | 70 | 9 | 85 % |
| src/solver/replanner.py | 285 | 3 | 95 % |
| src/ui/app.py | 222 | 34 | 80 % |
| **Total** | **803** | **168** | **75 %** |

635 instructions exécutées sur 803 donnent **79,1 %** pour les instructions seules. Le rapport combiné intègre 266 branches. Les tests Streamlit ont émis des avertissements sur le contexte de test et use_container_width.

## Mesures CP-SAT sur TA02_disrupted

Une exécution par scénario dans jssp-app, 1,5 CPU et 1 280 Mio. Même planning initial FEASIBLE de 225 opérations, makespan 1 292 min, retard cumulé 4 319 min. Profil équilibré (1 / 1 / 0,2), limite de 5 s par résolution. Temps mesuré par le replanificateur hors interface, planning initial et LLM.

| Simulation | Makespan (min) | Écart (min) | Retard cumulé (min) | Modifications | Nervosité | Résolution |
|---|---:|---:|---:|---:|---:|---:|
| Panne M4 de 98 à 108 | 1 571 | +279 | 4 439 | 151/225 | 67,1 % | 5,008 s |
| Urgence à 0, M1 pendant 15 min puis M2 pendant 20 min | 1 537 | +245 | 4 867 | 171/227 | 75,3 % | 5,040 s |
| Rupture à 22 pendant 21 min, job 12, opération 2 | 1 290 | −2 | 4 242 | 10/225 | 4,4 % | 5,035 s |

Les trois statuts sont **FEASIBLE**. Les contrôles de précédence et de non-chevauchement ont réussi. La cible de la rupture passe de 28 à 43 min. Seuls le début et la durée de la rupture proviennent de l’événement J2. Les deux autres aléas sont simulés sur le même atelier. Le gain de 2 min ne démontre aucun bénéfice causal de la rupture. L’objectif initial diffère de celui de la replanification et le temps de recherche est limité.

### Rejouer la mesure depuis PowerShell

Exécuter dans le dépôt avec le conteneur habituel démarré. Les solutions peuvent varier.

```powershell
@'
from src.data_loader import load_j2_dataset
from src.solver.model import solve_jssp_instance
from src.solver.replanner import replan_with_machine_breakdown, replan_with_rush_order, replan_with_supply_delay
i=load_j2_dataset()['instances'][1]
b=solve_jssp_instance(i,5)
print(i['instance_id'],b.status,b.makespan,len(b.tasks))
assert b.tasks
for f,args in [(replan_with_machine_breakdown,(4,98,108)),(replan_with_rush_order,([dict(machine=1,processing_time=15),dict(machine=2,processing_time=20)],)),(replan_with_supply_delay,(12,2,22,21))]:
    r=f(i,b,*args,time_limit_sec=5)
    print(f.__name__,r.status,r.new_makespan,r.makespan_delta,r.total_tardiness,len(r.changed_tasks),r.nervousness_pct,r.solve_time_sec,len(r.new_tasks),flush=True)
    assert r.new_tasks
    for x in r.new_tasks:
        for y in r.new_tasks:
            if x.job_id==y.job_id and x.operation<y.operation: assert x.end<=y.start
            if x is not y and x.machine==y.machine: assert x.end<=y.start or y.end<=x.start
    if f==replan_with_machine_breakdown: assert all(t.machine!=4 or t.end<=98 or t.start>=108 for t in r.new_tasks)
    if f==replan_with_rush_order: assert len(r.new_tasks)==len(b.tasks)+2
    if f==replan_with_supply_delay:
        print(r.disruption_summary)
        assert r.disruption_summary['new_start']>=43
'@ | docker compose exec -T app python -
```

## Proposition Docker autonome

Le [fichier proposé](docker-compose.full.yml) est indépendant de docker-compose.yml. Le profil Windows reste inchangé. Sur une machine dotée de Docker Compose v2 et d’assez de mémoire et d’espace disque, après intégration du fichier au dépôt, lancer depuis la racine :

```powershell
docker compose -f docker-compose.full.yml up -d --build
```

Le service ollama utilise une image 0.40.26 référencée par empreinte. Après son contrôle de santé, ollama-init télécharge qwen2.5:1.5b-instruct dans un volume persistant. L’application attend la réussite de cette étape. Le port Ollama reste interne. Les données J2 sont incluses dans l’image applicative. Une connexion Internet est nécessaire au premier lancement. Si le port 8501 est déjà occupé, définir `$env:JSSP_PORT = "8502"` avant le lancement.

```powershell
docker compose -f docker-compose.full.yml ps -a
docker compose -f docker-compose.full.yml logs ollama-init
docker compose -f docker-compose.full.yml exec -T ollama ollama list
docker compose -f docker-compose.full.yml exec -T app python -m unittest discover -s tests -v
docker compose -f docker-compose.full.yml down
```

Validation effectuée : lecture du manifeste de l’image et résolution des trois services par Compose. Le déploiement autonome complet, le téléchargement du modèle dans le volume et l’exécution sur une deuxième machine restent à tester. Aucun changement du profil actif, du modèle, du solveur ou de l’interface.
