# Vérification du makespan et des bilans du 28 décembre 2026

Les 27 replanifications sont réalisables. Sur les 9 références, 27 révisions et 3 essais complémentaires, le maximum des fins d’opération correspond exactement au makespan enregistré. Les 27 révisions passent les contrôles de précédence, de durée, de machines, de chevauchement et d’aléa. Le statut FEASIBLE ne prouve pas l’optimalité.

## Comparaison avec la [première campagne](../benchmark_report.md)

Même sélection (graine 20261228), paramètres et ordre des essais. Trois répétitions sur TA01 et TA02 (15 × 15) et swv05 (20 × 10). Chaque bloc partage un planning initial entre les trois aléas. Exécution séquentielle dans Docker, 1 280 Mio et 1,5 CPU, Python 3.11.18, OR-Tools 9.15.6755. Profil Équilibré (1, 1, 0,2), limite de 5 s, graine CP-SAT 1, travailleurs automatiques pour la référence et deux pour la révision. Les [données brutes](benchmark_raw.csv) précisent la provenance et les paramètres des événements.

| Aléa | Indicateur | Moyenne avant | Moyenne après | Médiane après | Min | Max | Écart-type |
|---|---|---:|---:|---:|---:|---:|---:|
| Panne | makespan | 1605,778 | 1626,556 | 1516,000 | 1293,000 | 2088,000 | 287,134 |
| Panne | delta_pct | 12,771 | 13,721 | 10,656 | 0,000 | 30,710 | 10,069 |
| Panne | tardiness_min | 7703,556 | 7136,111 | 4819,000 | 3378,000 | 12957,000 | 4291,334 |
| Panne | changed_pct | 69,636 | 63,093 | 67,556 | 29,333 | 92,000 | 21,730 |
| Panne | solve_s | 4,998 | 5,024 | 5,002 | 4,975 | 5,177 | 0,064 |
| Panne | last_end_min | 1604,222 | 1626,556 | 1516,000 | 1293,000 | 2088,000 | 287,134 |
| Urgence | makespan | 1680,556 | 1645,556 | 1693,000 | 1313,000 | 1979,000 | 208,298 |
| Urgence | delta_pct | 18,102 | 15,745 | 15,290 | 0,922 | 30,633 | 9,926 |
| Urgence | tardiness_min | 7287,333 | 7465,556 | 4717,000 | 2967,000 | 17466,000 | 5629,632 |
| Urgence | changed_pct | 67,148 | 60,901 | 62,222 | 22,667 | 89,000 | 22,320 |
| Urgence | solve_s | 5,006 | 4,999 | 4,999 | 4,974 | 5,026 | 0,017 |
| Urgence | last_end_min | 1680,556 | 1645,556 | 1693,000 | 1313,000 | 1979,000 | 208,298 |
| Matière | makespan | 1423,444 | 1429,222 | 1310,000 | 1293,000 | 1683,000 | 179,303 |
| Matière | delta_pct | 0,146 | 0,258 | 0,000 | -0,232 | 1,107 | 0,454 |
| Matière | tardiness_min | 7407,111 | 6977,333 | 3663,000 | 3121,000 | 15018,000 | 5214,322 |
| Matière | changed_pct | 12,722 | 16,944 | 9,333 | 3,556 | 77,500 | 23,267 |
| Matière | solve_s | 4,996 | 4,996 | 5,002 | 4,977 | 5,013 | 0,013 |
| Matière | last_end_min | 1423,444 | 1429,222 | 1310,000 | 1293,000 | 1683,000 | 179,303 |

Chaque ligne porte sur neuf essais. Les temps de production sont en minutes, les variations et parts modifiées en pourcentage et solve_s en secondes. Voir les [statistiques complètes](benchmark_summary.csv).

Sur TA01, panne de la répétition 2, l’ancien KPI indiquait 1 420 min pour une dernière fin à 1 406 min. Le nouvel essai donne 1 293 min pour les deux mesures. Seules les 14 minutes de marge de l’ancien KPI sont directement imputables à la définition du makespan. L’égalité CP-SAT impose désormais la dernière fin des jobs, ordre urgent inclus. Les précédences garantissent que chaque dernière opération termine après toutes celles du même job.

Les neuf références ont changé entre campagnes (moyenne de 1 421,67 à 1 425,78 min). La recherche limitée en temps varie malgré les graines fixes. Les objectifs initial et révisé diffèrent. Ces comparaisons descriptives ne permettent donc pas d’attribuer les variations de performance à la correction ou à un aléa.

## Ruptures ciblées hors campagne

Dans la campagne principale, seules 4 cibles sur 9 devaient démarrer pendant la rupture. Les [essais complémentaires](active_supply.csv) réutilisent la première référence de chaque instance. La rupture dure 21 minutes et commence une minute avant le début prévu.

| Instance | Job / opération | Indisponibilité | Début prévu → réel | Makespan initial → révisé |
|---|---|---|---|---|
| TA01 | 13 / 2 | [27, 48) | 28 → 48 | 1 355 → 1 355 |
| TA02 | 11 / 2 | [82, 103) | 83 → 103 | 1 296 → 1 299 |
| swv05 | 3 / 3 | [22, 43) | 23 → 43 | 1 636 → 1 637 |

Les trois solutions sont FEASIBLE et respectent les contraintes. Le décalage local de 20 minutes se répercute de 0 à 3 minutes sur la dernière fin. Pour swv05, la fenêtre coïncide avec celle du premier essai principal. Il s’agit d’une nouvelle résolution du même cas.

## Agent réel

Six requêtes distinctes sur TA01, répétition 1, via Ollama Windows et qwen2.5:1.5b-instruct. Les [réponses et appels](agent_evaluation.csv) ont été confrontés aux données CP-SAT.

| Aléa | Temps du bilan avant → après (s) | Makespan initial → révisé | Retard cumulé | Opérations déplacées | Décalage moyen / cumulé (min) | Machine invalide (s) |
|---|---|---|---:|---:|---|---:|
| Panne | 110,477 → 26,051 | 1 355 → 1 516 | 4 205 | 130 | 139,8 / 18 179 | 7,764 |
| Urgence | 28,276 → 14,428 | 1 355 → 1 695 | 2 967 | 194 | 112,8 / 21 892 | 7,686 |
| Matière | 21,122 → 10,389 | 1 355 → 1 370 | 3 595 | 8 | 35,9 / 287 | 7,644 |

Les trois bilans sont complets, en français, sans répétition ni écart numérique observé. Le modèle peut orienter le bilan. Les valeurs et les phrases sont produites par le code à partir du solveur. Aucun outil supplémentaire n’était nécessaire pour ces bilans. Les trois demandes concernant la machine 999 ont déclenché get_machine_schedule et un refus pour paramètres invalides, sans créneau inventé. Le message reste générique. Le dialogue libre conserve un risque d’erreur. Une mesure par question ne suffit pas pour estimer un gain de latence.

## Reproduction

Reprendre les commandes de la première campagne avec les sources corrigées et ajouter `--out results/nouvel_essai` à chacune des phases capture, export et agent. Puis exécuter `python scripts/check_corrected.py --out results/nouvel_essai --active` dans le même environnement. Pour relire uniquement les références et révisions livrées, exécuter `python scripts/check_corrected.py` sans option. Les archives [principale](schedules.jsonl.gz) et [complémentaire](active_supply.jsonl.gz) conservent les horaires.
