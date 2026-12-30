# Contrôle à règles — Lot 3

Le lot 3 fournit une stratégie RBC saisonnière sans entraîner ni apprendre de paramètres.
Elle lit la projection MDP qualifiée, choisit un triplet Heating/Cooling/Ventilation
et conserve ses niveaux précédents pour appliquer une hystérésis.

## Contrôleur

[SeasonalRBC](../src/ecobuilding/controllers/rbc.py) utilise :

- la température intérieure agrégée du dernier pas ;
- l’effectif réel de l’intervalle ;
- le CO₂ intérieur agrégé ;
- le mois physique du début de l’intervalle ;
- les niveaux précédemment produits par le contrôleur.

Le contrôleur accepte une observation NumPy `float32` de forme `(20,)`, comme
celle de `EcoBuildingEnv`, ou un dictionnaire contenant les clés de `STATE_NAMES`.
Il expose :

```python
controller.reset()
action = controller.act(observation, info)
```

`action` est toujours un triplet entier `(Heating, Cooling, Ventilation)`.

## Règles thermiques

Les bornes occupées sont celles du contrat MDP :

| Saison | Borne thermique |
|---|---|
| Hiver | 20–23 °C |
| Printemps | 20–26 °C |
| Été | 23–26 °C |
| Automne | 20–26 °C |

La politique agit avec une bande d’hystérésis de 1,0 °C par défaut :

- chauffage niveau 2 sous la borne basse moins 1,75 °C ;
- chauffage niveau 1 sous la borne basse moins 1,0 °C ;
- chauffage niveau 0 à partir de la borne basse plus 1,0 °C ;
- refroidissement niveau 1 au-dessus de la borne haute plus 0,5 °C ;
- refroidissement niveau 2 au-dessus de la borne haute plus 1,5 °C ;
- refroidissement niveau 0 en dessous de la borne haute moins 0,5 °C.

Les décisions chauffage et refroidissement sont indépendantes. Elles peuvent donc
simultanément produire des niveaux non nuls.

En inoccupation, les bornes sont 15–28 °C et la ventilation est forcée à zéro.

## Règles CO2

Le changement de ventilation en occupation utilise :

| CO₂ | Niveau |
|---|---:|
| 700 ppm ou moins | 0 |
| 800 ppm ou plus | 1 |
| 1 000 ppm ou plus | 2 |

Les seuils de sortie sont inférieurs aux seuils d’entrée :

- 700 ppm pour revenir du niveau 1 au niveau 0 ;
- 900 ppm pour revenir du niveau 2 au niveau 1.

Cette bande évite les oscillations autour des seuils.

## Configuration

La configuration qualifiée par défaut est
[configs/rbc/office_default.json](../configs/rbc/office_default.json).

Ses paramètres peuvent être chargés avec :

```python
from ecobuilding.controllers import RBCConfig, SeasonalRBC

config = RBCConfig.load("configs/rbc/office_default.json")
controller = SeasonalRBC(config)
```

Toute variante utilisée dans une campagne doit être conservée avec ses résultats.

## Évaluation

Le lanceur [scripts/run_rbc_evaluation.py](../scripts/run_rbc_evaluation.py)
utilise le plan d’épisodes existant et charge les manifestes reproductibles.
Il conserve le même manifeste pour tous les contrôleurs comparés.

Dans le terminal Bash de l’hôte, après avoir défini [`eb`](handover/quickstart.md#5-vérifier-puis-lancer-la-simulation), créez un dossier parent. Le lanceur crée lui-même le sous-dossier `initial`.

```bash
run=$(mktemp -d "$repo/simulation-outputs/sinergym-runs/rbc-validation-XXXXXX")
rbc_dir="/project/simulation-outputs/sinergym-runs/${run##*/}"

eb python scripts/run_rbc_evaluation.py \
  --split validation \
  --config configs/rbc/office_default.json \
  --output "$rbc_dir/initial"
```

Les sorties sont créées dans un dossier nouveau contenant :

- un résumé global ;
- un résumé par épisode ;
- le nombre de violations thermiques occupées ;
- les observations, actions, récompenses et diagnostics ;
- les empreintes du modèle, de la météo et du plan ;
- les paramètres RBC utilisés.

La sortie actuelle doit être créée avec `--output`. Les sorties de la campagne
restent hors Git sous `simulation-outputs/`.

## Rejeu RBC

Dans le même terminal, conservez `rbc_dir` et exécutez la [section 7 du guide](handover/quickstart.md#7-piloter-le-mdp-et-préparer-les-scénarios-pour-les-agents) pour définir `manifests` et exporter les scénarios. Le rejeu utilise une nouvelle destination. Comparez les fichiers `episodes.json` et `summary.json` des deux dossiers.

```bash
eb python scripts/run_rbc_evaluation.py \
  --split validation \
  --manifest "$manifests/validation.json" \
  --config configs/rbc/office_default.json \
  --output "$rbc_dir/replay"
```

## Local Streamlit dashboard

The [apps/streamlit/app.py](../apps/streamlit/app.py) application displays
completed RBC evaluations and controller comparisons under
`simulation-outputs/sinergym-runs/`. It does not launch a simulation or
change a controller configuration.

It distinguishes all-step and occupied thermal violations, reports thermal
violation severity (°C·h) and action changes, shows reward, energy, violations
and action changes by episode, identifies identical result sets, and supports
side-by-side comparison of two RBC runs (including configuration diffs and
episode-level deltas). Older result directories without the occupied-temperature
or action-change metrics remain readable and show those metrics as unavailable.

The comparison tab discovers `episodes.csv` folders produced by
`scripts/evaluate_controllers.py`, including `rl/results/<name>/`. It enforces
scenario alignment across compared controllers, shows mean and sample standard
deviation (`std`) per controller, an interactive energy-vs-comfort Pareto
scatter plot, weekly temperature/CO₂/action trajectories from `traces/*.csv`,
episode rows, paired Wilcoxon statistics, CSV exports, and campaign metadata.
Use the metric selector to switch between reward, energy, comfort, command
changes and peak power.

After rebuilding or reopening the Dev Container to install the updated
dependencies, run this command from the repository root:

```bash
streamlit run apps/streamlit/app.py --server.address 0.0.0.0 --server.port 8501
```

Then open `http://localhost:8501` in a browser. The results directory can be
changed in the interface. Simulation outputs and the weather file remain
local and outside Git.

## Protocole de comparaison

1. Régler les paramètres sur Train uniquement.
2. Choisir une seule configuration sur Validation.
3. Ne pas modifier la configuration après Validation.
4. Exécuter Test une seule fois pour l’évaluation finale.
5. Comparer l’énergie par poste, le confort en occupation, les dépassements
   CO₂/HR, les changements d’action et la récompense cumulée.

Pour comparer le RBC aux agents PPO/SAC sur le même manifeste, utiliser
[scripts/evaluate_controllers.py](../scripts/evaluate_controllers.py) ([agents RL](rl.md)).

L’évaluation ne constitue pas une qualification physique complète du modèle.
Elle fournit une base déterministe RBC appariée aux futurs contrôleurs PPO et MARL.
