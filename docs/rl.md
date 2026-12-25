# Agents RL — Lot 4 (PPO, SAC) et comparaison avec le RBC du lot 3

Ce lot ajoute des agents PPO et SAC (Stable-Baselines3) sur l’environnement qualifié
`EcoBuildingEnv`, avec **quatre niveaux de chauffage et de refroidissement : 0, 25, 50 et 100 %**.
Les agents sont évalués sur les **mêmes manifestes, seeds et récompense** que le
[contrôleur RBC saisonnier](rbc.md). Le modèle EnergyPlus, la météo, l’état à 20 composantes et la
récompense MDP du lot 2 sont réutilisés sans modification.

## Fichiers

| Fichier | Rôle |
|---|---|
| [configs/rl/agent.yaml](../configs/rl/agent.yaml) | Tous les réglages : saison, mode, niveaux, ventilation, récompense, PPO/SAC |
| [src/ecobuilding/rl/env.py](../src/ecobuilding/rl/env.py) | `ThermalAgentEnv` : `EcoBuildingEnv` + 4 niveaux, ventilation, choix des épisodes |
| [src/ecobuilding/rl/agent.py](../src/ecobuilding/rl/agent.py) | Entraînement PPO/SAC, `AgentController` (agent entraîné utilisé comme le RBC) |
| [src/ecobuilding/rl/evaluation.py](../src/ecobuilding/rl/evaluation.py) | Indicateurs par épisode (mêmes clés que `run_rbc_evaluation.py`), Wilcoxon exact |
| [scripts/train_agent.py](../scripts/train_agent.py) | Entraîner un agent |
| [scripts/evaluate_controllers.py](../scripts/evaluate_controllers.py) | RBC et agents sur le même manifeste, tableaux et tests appariés |
| [scripts/plot_controllers.py](../scripts/plot_controllers.py) | Semaine type, courbes d’apprentissage, compromis énergie/confort |
| [scripts/check_action_levels.py](../scripts/check_action_levels.py) | Vérification physique des quatre niveaux sur EnergyPlus |
| [tests/unit/test_fine_levels.py](../tests/unit/test_fine_levels.py), [tests/unit/test_rl.py](../tests/unit/test_rl.py) | 14 tests (6 + 8), sans simulation EnergyPlus ; 129 tests au total |

## Quatre niveaux de puissance

Le contrat qualifié reste `MultiDiscrete([3, 3, 3])` (niveaux 0, 1, 2). Les agents utilisent une option
**explicite** `EcoBuildingEnv(..., fine_levels=True)` qui accepte en plus la valeur 0,5 pour Heating et
Cooling, sur la même échelle :

| Niveau agent | Commande | Chauffage (fraction = niveau / 2) | Refroidissement DX (valeur de vitesse) |
|---:|---:|---|---|
| 0 % | 0 | 0 W | arrêt |
| 25 % | 0,5 | 500 W | vitesse 1 à demi-cycle (valeur 0,5) |
| 50 % | 1 | 1 000 W | vitesse 1 |
| 100 % | 2 | 2 000 W | vitesse 2 |

Sans `fine_levels`, le comportement et les validations sont inchangés : les 115 tests existants
passent, et un test vérifie que les niveaux entiers produisent exactement les mêmes écritures
d’actionneurs dans les deux modes. La validation des observations accepte 0,5 pour Heating et Cooling
(jamais produit en mode qualifié). Le RBC continue de tourner en mode qualifié.

**Mesure physique** (`check_action_levels.py`, une semaine par niveau constant, sans ventilation) :

| Cas | 0 | 25 % | 50 % | 100 % |
|---|---:|---:|---:|---:|
| Hiver (30/01) — chauffage, kWh | 0 | 84,0 | 168,0 | 336,0 |
| Hiver — température intérieure moyenne, °C | 11,6 | 18,5 | 24,6 | 36,2 |
| Été (06/08, semaine la plus chaude) — DX, kWh | 0 | 15,3 | 14,8 | 17,0 |
| Été — température intérieure moyenne, °C | 28,3 | 24,4 | 24,5 | 24,2 |

Aucune erreur EnergyPlus. Le chauffage est exactement proportionnel. Le refroidissement suit la consigne
DX de 25 °C : le niveau limite la capacité au lieu de fixer l’énergie, et **25 % et 50 % donnent presque
le même froid** sur ce modèle. Le niveau 25 % froid est donc valide mais apporte peu d’autorité de commande.

## Espace d’action de l’agent

| Réglage | Espace | Actions |
|---|---|---|
| `mode: heating` | `Discrete(4)` | arrêt, chauffage 25, 50, 100 % ; froid toujours arrêté |
| `mode: thermal` | `Discrete(7)` | froid 100, 50, 25 %, arrêt, chauffage 25, 50, 100 % |
| `continuous: true` | `Box` | valeur dans [0, 1] ou [−1, 1] arrondie au niveau le plus proche (SAC) |
| `ventilation: rbc` (défaut) | — | règle CO₂ de `SeasonalRBC`, identique à la référence |
| `ventilation: agent` | `MultiDiscrete([n, 3])` | l’agent choisit aussi la ventilation 0, 1, 2 |
| `ventilation: none` | — | ventilation arrêtée |

Une seule action signée : chauffage et froid ne sont jamais demandés ensemble. Avec `ventilation: rbc`,
l’écart avec le RBC ne porte que sur la commande thermique. `levels` peut restreindre les niveaux
(par exemple `[0, 0.5, 1.0]`).

## Observation, récompense, épisodes

- **Observation** : l’état qualifié à 20 composantes, normalisé par `VecNormalize` (statistiques dans
  `vecnorm.pkl`, à garder avec le modèle).
- **Récompense** : `interval_reward` du lot 2. La clé `reward:` du YAML surcharge `RewardConfig`
  (par exemple `occupied_temperature_weight`, `energy_scale_kwh`, `action_weight`). Les noms de runs
  contiennent les surcharges (`otw6` pour `occupied_temperature_weight: 6`).
- **Épisodes** : manifestes du lot 2. Train tire un épisode de la saison à chaque reset ; Validation et
  Test suivent l’ordre du manifeste. `season` retient les épisodes dont les 7 jours de contrôle sont
  dans la saison :

| Saison | Train | Validation | Test |
|---|---:|---:|---:|
| winter | 38 | 2 | 2 |
| spring | 36 | 1 | 2 |
| summer | 61 | 2 | 3 |
| autumn | 62 | 1 | 3 |
| all | 197 | 6 | 10 |

- **gamma** = 0,99, lu dans `configs/rl/office_mdp.json`. Seed d’agent (`algo.seed`) distincte des seeds
  d’occupation et de sélection ; `gym_seed` = 42 comme `run_rbc_evaluation.py`.
- Un worker EnergyPlus par processus (`SubprocVecEnv`), conformément au périmètre qualifié.

## Vérification rapide

À lancer depuis la racine du dépôt, après avoir défini `eb` ([guide, section 5](handover/quickstart.md#5-vérifier-puis-lancer-la-simulation)).
Les durées sont celles mesurées sur deux cœurs ; les dossiers de sortie doivent être nouveaux
(changer `levels-check`, `tag=` et `--name` pour relancer).

| Étape | Commande | Durée | Résultat attendu |
|---|---|---:|---|
| 1. Tests unitaires | `eb python -m unittest discover -s tests/unit -v` | 10 s | `Ran 129 tests` puis `OK` |
| 2. Quatre niveaux sur EnergyPlus | `eb python scripts/check_action_levels.py --output /project/simulation-outputs/sinergym-runs/levels-check` | 15 s | Chauffage 0 / 84 / 168 / 336 kWh ; froid 25 % ≈ 50 % ; `severe errors 0` |
| 3. Entraînement court | `eb python scripts/train_agent.py --set algo.total_timesteps=10752 algo.eval_freq=5376 tag=smoke` | 1 min | `[done] ppo_heating_winter_smoke_s0` |
| 4a. Comparaison avec le RBC | `eb python scripts/evaluate_controllers.py --split validation --runs 'ppo_heating_winter_smoke_s*' --name smoke` | 15 s | Tableau RBC / agent sur les 2 semaines Validation d’hiver |
| 4b. Semaine type | `eb python scripts/plot_controllers.py week --results smoke --scenario 0` | 5 s | `figures/week_smoke_000.png` |
| 5. Intégration physique | les deux commandes de la [section 6 du guide](handover/quickstart.md#6-tester-et-reproduire-les-qualifications) | quelques min | `OK` |

Les sorties des étapes 3 et 4 sont dans `simulation-outputs/sinergym-runs/rl/` (`models/`, `results/`,
`figures/`, `log.csv`). Un agent entraîné 10 752 pas n’est pas encore performant : ces étapes vérifient
la chaîne complète, pas le résultat. L’étape 5 exige Python 3.12.3, donc l’image Docker.

## Commandes

Depuis la racine, avec la fonction `eb` du [guide](handover/quickstart.md). Les sorties vont dans
`simulation-outputs/sinergym-runs/rl/` (montage en écriture de `eb`).

```bash
eb python scripts/check_action_levels.py --output /project/simulation-outputs/sinergym-runs/levels-check
eb python scripts/train_agent.py                                     # PPO, chauffage, hiver
eb python scripts/train_agent.py --set season=summer mode=thermal    # froid, été
eb python scripts/train_agent.py --set season=all mode=thermal algo.total_timesteps=1000000
eb python scripts/train_agent.py --set algo.name=sac continuous=true algo.n_envs=1 algo.total_timesteps=300000
eb python scripts/train_agent.py --set reward.occupied_temperature_weight=6 algo.seed=1
for s in 0 1 2 3 4; do eb python scripts/train_agent.py --set algo.seed=$s; done

eb python scripts/evaluate_controllers.py --split validation --runs 'ppo_heating_winter_s*' --name winter-val
eb python scripts/plot_controllers.py week --results winter-val --scenario 0
eb python scripts/plot_controllers.py curves --runs 'ppo_heating_winter_s*'
eb python scripts/plot_controllers.py pareto --results winter-val
eb python -m unittest discover -s tests/unit -v
```

`evaluate_controllers.py` accepte `--manifest` comme `run_rbc_evaluation.py`, `--season all` et
`--no-rbc`. Il écrit `episodes.csv`, `summary.csv`, `stats.csv`, `traces/*.csv` et `meta.json` (empreintes
du modèle, de l’EPW et du plan, paramètres RBC, récompense).

## Suivi de la convergence

Chaque run écrit `progress.csv` (`rollout/ep_rew_mean`, `eval/mean_reward`, `train/*`, et `metrics/*` :
énergie par poste, % de pas occupés hors confort, degrés-heures, dépassements CO₂, changements de
commande) et `evaluations.npz`. `log.csv` enregistre chaque run, sa durée et les versions.
**TensorBoard n’est pas dans `requirements.lock`** : les journaux TensorBoard sont écrits automatiquement
s’il est installé. Pour l’ajouter à l’image, inscrire `tensorboard` dans `requirements.in` et régénérer le
verrou avec la commande `uv` du [README](../README.md#dependency-updates).

## Protocole de comparaison

Identique au [protocole RBC](rbc.md#protocole-de-comparaison) : réglages sur Train, choix sur Validation,
Test une seule fois. Les tests de Wilcoxon sont exacts et appariés par scénario (les seeds d’agent sont
moyennées par scénario). Avec 2 scénarios la plus petite p-valeur possible est 0,5, avec 6 elle est
0,031 et avec 10 elle est 0,002 : les comparaisons par saison sont indicatives, l’épreuve finale se fait
sur les 10 scénarios Test (`--season all`).

## Premières mesures (bac à sable, mêmes versions que l’image)

Environnement reproduit hors Docker avec EnergyPlus 25.1.0, Sinergym 3.12.2, Gymnasium 1.2.3,
Stable-Baselines3 2.7.1 et PyTorch 2.9.1 CPU, sur 2 cœurs. À refaire sur le poste de référence.

- Vitesse : une semaine RBC en 1,4 s (environ 700 pas/s, reset 0,4 s) ; PPO avec 2 workers et validation,
  300 000 pas en 10,8 min.
- Non-régression : l’épisode RBC du 01/12 donne la même récompense (−397,71) et la même énergie
  (90,16 kWh) avant et après la fusion.
- PPO chauffage hiver, 300 000 pas, une seule seed, modèle final, Validation hiver (2 semaines) :

| Contrôleur | Récompense | Énergie (kWh) | Pas occupés hors confort | Degrés-heures occupés | Changements |
|---|---:|---:|---:|---:|---:|
| RBC (`office_default.json`) | −417,5 | 102,1 | 71,3 % | 118,0 | 297,5 |
| PPO, 4 niveaux | −241,9 | 100,6 | 61,8 % | 49,2 | 333,5 |

L’agent utilise le niveau 25 % sur 5 à 25 % des pas. Avec 2 scénarios et une seed, aucune différence
n’est statistiquement établie (p ≥ 0,5) : ce tableau vérifie la chaîne complète, pas la performance.
Test n’a pas été utilisé.

## Anomalies relevées pendant la fusion

1. **Fin d’année (lots 1-2).** Au dernier pas de zone de l’année, EnergyPlus renvoie déjà l’année
   suivante avec le jour 31/12. `zone_interval()` date alors le pas un an plus tard et le contrôle de
   continuité lève « Duplicate or missing zone timestep ». Reproduit avec le RBC et l’environnement
   qualifié sur le départ 25/12. Validation et Test ne sont pas concernés ; trois épisodes Train (départ
   25/12) sont ignorés par `select_scenarios` en attendant une correction du lot 2.
2. **Comportement du RBC en hiver.** Le RBC agit autour de la borne basse (chauffage sous 19,5 °C,
   arrêt à 20,5 °C) et la pièce réagit très vite à 2 000 W : la température oscille et une part importante
   des pas occupés reste sous 20 °C. C’est la référence telle que qualifiée au lot 3.
