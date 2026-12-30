# Connaissances scientifiques et techniques — Lots 1 et 2

> **Archives historiques hors Git.** Les chemins sous `simulation-outputs/` cités comme preuves sont relatifs à la racine du dépôt. Demandez les archives au groupe pour consulter les résultats d’origine. Un nouveau calcul produit une campagne distincte.

## 1. Périmètre et version de référence

EcoBuilding-MARL étudie le compromis entre consommation électrique, confort thermique et qualité de l’air dans un bureau soumis à des variations de météo et d’occupation. Le lot 1 établit un modèle physique monozone pilotable et vérifie la cohérence de ses mesures. Le lot 2 relie ce modèle à Sinergym et Gymnasium, vérifie la conservation des trajectoires du runner direct et expose un MDP pour les futures stratégies RBC et PPO.

Les preuves disponibles portent sur des simulations et des comparaisons internes. La calibration sur un bureau instrumenté, l’évaluation de stratégies et la coordination multi-agent restent à réaliser. Cette capitalisation reprend le complément de la 38.T.1. Les chemins marqués **archive locale** ne sont pas versionnés et ne seront accessibles dans un clone qu’après récupération des archives. [Inventaire des livrables](inventory.md)

La branche de transmission est `feature/lot1-lot2-building-environment`. Le **commit technique qualifié** est `cec22b6a076da718d05f7b2bc1559c3feae9bcd0`. Les jalons techniques antérieurs sont `aa3ae4d` (modèle monozone), `05db23a` (commandes et validation EnergyPlus) et `c825030` (adaptateur Sinergym). Les commits documentaires `bb876e2` et `fe9dbc8` livrent le guide et actualisent les références de branche. Les modèles, le code, les configurations, les protocoles et la synthèse MDP sont dans Git. Les rapports détaillés et traces sous `simulation-outputs/` et l’EPW sous `models/weather/` demandent une récupération séparée. [Rapport de transmission](handover.md) · [Préparer un poste](quickstart.md)

Cette capitalisation fait partie du référentiel documentaire versionné. Lors de la vérification 2.4, le commit documentaire publié était `fe9dbc894bcf7e0cfff85c3303f480a200fd9e06`. Le [rapport de transmission](handover.md#6-décisions-techniques-à-préserver) donne les contrats essentiels accessibles depuis un clone.

## 2. Modèle physique et hypothèses

Le modèle représente une zone d’air bien mélangée de **5 × 4 × 3 m**, soit **20 m² et 60 m³**, avec quatre façades extérieures, une toiture plate et une dalle sur terre-plein. La fenêtre fixe au sud mesure **1,50 × 1,20 m**, avec **U = 1,6 W/(m²·K)** et **SHGC = 0,55**. La porte nord est en bois, **0,90 × 2,10 m** et **45 mm** d’épaisseur.

| Élément | Construction ou équipement |
|---|---|
| Murs | 200 mm de maçonnerie (**0,72 W/(m·K)**) et 100 mm de laine minérale (**0,037 W/(m·K)**). |
| Toiture | 150 mm de béton (**1,4 W/(m·K)**) et 160 mm de laine minérale. |
| Dalle | 150 mm de béton et 80 mm d’isolant rigide (**0,035 W/(m·K)**). Kiva traite le sol, avec **18 m de périmètre exposé**. |
| Chauffage | Résistance électrique entièrement convective, **0 / 1 000 / 2 000 W** et OFF par défaut hors pilotage. |
| Cooling | Batterie DX à deux vitesses, **1,5 / 3,5 kW** frigorifiques nominaux, **COP nominal 3**, fraction sensible nominale **0,75** à chaque vitesse et ventilateur cyclique. |
| Ventilation | Débit d’air neuf équilibré **0 / 40 / 120 m³/h**, distinct de la recirculation DX. Deux ventilateurs à **150 Pa** chacun et **50 %** de rendement, sans récupération de chaleur. |
| Infiltration et apports | Infiltration constante **0,2 vol/h** et CO₂ extérieur fixé à **420 ppm**. Deux occupants de **120 W/personne** dans le profil natif les jours ouvrés, de **08 h à 12 h** puis de **13 h à 18 h**. L’éclairage et les équipements de bureau ne sont pas modélisés. |

[Modèle epJSON](../../models/office_1zone.epJSON) · [Hypothèses du bâtiment et des équipements](../../models/README.md)

### Bilans du moteur et calculs du projet

Les bilans de zone sont des formes simplifiées de lecture du moteur. EnergyPlus résout les bilans couplés numériquement. Les règles de commande, agrégations et conversions identifiées comme implémentées sont calculées dans le projet.

| Nature | Formulation | Variables, unités et utilité |
|---|---|---|
| Physique EnergyPlus — chaleur | **Cz·dTz/dt = Σ Q̇int,conv + Σ hi Ai (Ts,i − Tz) + ṁext cp (Text − Tz) + Q̇sys**, sous forme regroupée. | Cz en J/K, T en °C, t en s, hi en W/(m²·K), Ai en m², ṁ en kg/s, cp en J/(kg·K). Les contributions sont en W. Le bilan relie apports convectifs, surfaces, air extérieur et HVAC à l’évolution de la température. [EnergyPlus 25.1 — intégration des bilans](https://bigladdersoftware.com/epx/docs/25-1/engineering-reference/basis-for-the-zone-and-air-system-integration.html) |
| Physique EnergyPlus — humidité et CO₂ | **M·dx/dt = Sx + Σ ṁj(xj − x)**, conservation schématique d’une zone mélangée. | M, masse d’air effective en kg. x représente en pratique le rapport d’humidité en kg d’eau/kg d’air sec ou le CO₂ en ppm. Sx est exprimé dans l’unité de Mx par seconde et ṁj en kg/s. Le bilan sépare sources, dilution et traitement HVAC. L’HR en % dépend aussi de la température, d’où l’intérêt du rapport d’humidité. [EnergyPlus 25.1 — bilans de zone](https://bigladdersoftware.com/epx/docs/25-1/engineering-reference/basis-for-the-zone-and-air-system-integration.html) · [Diagnostic local](../../models/README.md#humidité-et-apports-des-occupants) |
| Physique EnergyPlus — terrain | **w = A/Pexp**, puis calcul transitoire 2D par différences finies de Kiva. | w et Pexp en m, A en m². La coupe équivalente représente les échanges de la dalle et des rives. Conductivité, densité et chaleur massique du sol régissent conduction et stockage. [EnergyPlus 25.1 — Kiva](https://bigladdersoftware.com/epx/docs/25-1/engineering-reference/ground-heat-transfer-calculations-using-kiva.html) |
| Paramétrage — infiltration et émission | **Qinf = nV = 12 m³/h**. **V̇CO₂ = N·Mact·g**. | n = 0,2 h⁻¹, V = 60 m³, N en personnes, Mact = 120 W/personne, g = 3,82 × 10⁻⁸ m³/(s·W). Émission de **4,584 mL/s par personne**, soit **9,168 mL/s** pour deux. Les coefficients météo d’infiltration sont nuls. [Modèle et hypothèses](../../models/README.md#infiltration-et-co₂) · [EnergyPlus 25.1 — infiltration et ventilation](https://bigladdersoftware.com/epx/docs/25-1/engineering-reference/infiltration-ventilation.html) |
| Physique EnergyPlus — DX | En régime établi à vitesse donnée, **Q̇tot = Q̇nom·fT·fQ**, **EIR = (1/COPnom)·gT·gQ**, **Pbatterie = Q̇tot·EIR**. | Q̇ et P en W, facteurs f et g sans dimension dépendant des températures et du débit relatif. Le moteur traite également le cyclage. Le bilan du projet utilise l’électricité de l’unité avec son ventilateur. Le froid nominal, le froid effectif et l’électricité ont des rôles distincts. [EnergyPlus 25.1 — batteries DX](https://bigladdersoftware.com/epx/docs/25-1/engineering-reference/coils.html) |
| Commande du projet et ventilateurs EnergyPlus | **PH = 2 000·(aH/2)**, **PV = 2QΔp/η**, **E = PΔt** à puissance constante. | aH ∈ {0,1,2}, Q en m³/s à la densité extérieure, Δp en Pa par ventilateur, η sans dimension, P en W, Δt en s, E en J. En 900 s, chauffage **0/0,25/0,50 kWh** et ventilation **0/6 000/18 000 J**. Dans cette configuration, le moteur ajoute à l’air neuf la chaleur du ventilateur de soufflage, soit la moitié de PV. [Commandes et énergie](../../models/README.md) |
| Implémenté — mesure et énergie | **x̄ = Σ xj Δtj / Δtzone**, **EDX = Σ PDX,j Δtj**, **EV = Σ EV,j**, **Etot = EH + EDX + EV**, **ekWh = Etot/3 600 000**. | Les durées des sous-pas finalisés sont en s et somment à Δtzone, soit 900 s dans la configuration qualifiée. La moyenne garde l’unité de x et concerne les variables agrégées, dont la température, l’HR et le CO₂ intérieurs. La météo et l’effectif proviennent du rapport de fin de zone. Les intégrales et sommes sont en J. EH est lu une fois en fin de zone puis contrôlé contre Σ PH,j Δtj. Le compteur CSV **Electricity:Facility** sert de contrôle indépendant. [ObservationManager](../../src/ecobuilding/observations.py) |

## 3. Architecture Sinergym et contrat MDP

L’intégration devait fournir une interface interactive tout en réutilisant le modèle et les gestionnaires métier du lot 1. **EnergyPlus** calcule la physique. **EcoBuildingSimulator** réutilise le démarrage de la classe EnergyPlus de Sinergym. Le périmètre qualifié est d’une simulation active par processus. **Transport** lie chaque action et résultat aux identifiants d’épisode et de décision. **EcoBuildingEnv** expose le contrat Gymnasium. Le runner direct reste disponible pour produire les références indépendamment de l’adaptateur.

Les variables sont demandées avant démarrage et les handles résolus pour chaque état API lorsque les données sont prêtes. Le worker applique l’occupation et les commandes aux frontières prévues, synchronise la vitesse DX après le prédicteur, puis publie la mesure après le rapport de zone. Une annulation réveille les attentes et la jointure du worker précède la destruction de l’état. [Architecture et chronologie](../sinergym-architecture.md)

La formulation distingue l’état interne du moteur et le vecteur observable. Les températures internes des parois, d’autres états d’inertie ainsi que la météo et l’occupation futures restent cachés. Le vecteur de 20 composantes est une approximation d’un système partiellement observable. La façade expose un `Box` de forme `(20,)` en `float32`, sans normalisation, et un `MultiDiscrete([3, 3, 3])` ordonné Heating, Cooling, Ventilation. La politique choisit à partir des observations disponibles. [Contrat MDP](../mdp.md) · [Projection implémentée](../../src/ecobuilding/sinergym_adapter/state.py)

Un épisode comporte **7 jours de préparation** et **7 jours contrôlés**, soit **672 transitions de 900 s** et **673 observations**. Le reset remet les cinq valeurs historiques à zéro. L’observation physique d’amorçage est conservée et sa température moyenne initialise le premier delta. Son énergie est exclue de la récompense. Une fin naturelle confirmée renvoie **terminated=False, truncated=True**. Un écart de confort laisse le contrôle se poursuivre. [Contrat temporel](../mdp.md) · [Épisodes et manifestes](../mdp-episodes.md)

La [démonstration historique](../../configs/simulation/sinergym_office.json) combine explicitement cinq champs d’observation et `reward_mode="legacy_zero"`. La projection `fields` et le mode de récompense sont des paramètres distincts. Le mode MDP par défaut expose les 20 composantes et calcule la récompense pour les transitions contrôlées.

### Formulation du MDP

| Élément | Formulation | Variables, unités et utilité |
|---|---|---|
| Transition conceptuelle | **xₜ₊₁ = F_E+(xₜ, aₜ, wₜ, nₜ ; Δt = 900 s)**. | x est l’état interne du bâtiment et du moteur, w la météo, n l’effectif réel en personnes et a la commande. F_E+ représente la simulation EnergyPlus avec ses sous-pas HVAC. Le projet utilise le moteur, sans modèle de transition analytique séparé. |
| Espace d’action implémenté | **aₜ = (aH, aC, aV) ∈ {0,1,2}³**. | Trois niveaux sans dimension, **27 combinaisons**. La demande de l’agent, la commande appliquée et l’effet physique sont des notions distinctes. La façade vérifie que les niveaux demandés et appliqués concordent sur chaque transition acceptée. La vitesse DX effective dépend de la charge de refroidissement prédite en W et le froid fourni dépend des conditions physiques. Les demandes simultanées de chaud et de froid sont admises. |
| Espace observé implémenté | **oₜ₊₁ = [T̄, HR̄, CO₂̄, Text, HRext, Idir, Idiff, v, N, φ₂₄, φ₇, φ₃₆₅, aH, aC, aV, ΔT̄, e]**. | 20 composantes float32. Les neuf mesures sont en °C, %, ppm, °C, %, W/m², W/m², m/s et personnes. Les trois paires cycliques et les niveaux HVAC sont sans dimension, ΔT̄ en °C et e en kWh. Les moyennes intérieures concernent le pas terminé. La météo provient du rapport de fin de zone. |
| Horloge et mémoire implémentées | **φp(z) = (sin(2πz/p), cos(2πz/p))**, **ΔT̄ = T̄ₜ₊₁ − T̄ₜ**. | z en heures fractionnaires, jours de semaine ou jours d’année. p vaut 24, 7 ou 365 dans la même unité. Lundi et 1er janvier ont l’indice zéro. L’horloge décrit la fin du pas. À minuit, elle indique le nouveau jour, tandis que la récompense emploie le mois du début du pas. |
| Objectif RL général, prévu | **J(π) = Eπ[Σₜ γᵗ rₜ₊₁]**, la somme court sur l’horizon d’évaluation retenu. | π désigne la politique, r la récompense et γ le facteur d’actualisation sans dimension. Pour une semaine pratique, t va de **0 à 671** et γ vaut **0,99**. Ce facteur est externe à la récompense, en unités de récompense pour J. Aucun optimiseur de politique n’a été implémenté ou évalué dans ces lots. |

[Contrat MDP et ordre des 20 composantes](../mdp.md) · [État implémenté](../../src/ecobuilding/sinergym_adapter/state.py)

### Récompense implémentée

| Terme | Équation et unités | Utilité |
|---|---|---|
| Énergie | **E = e/(1 kWh)**, e étant l’électricité des trois postes du pas terminé. | Coût de la consommation réelle. |
| Température | **T = max(0, tmin − T̄, T̄ − tmax)/(5 °C)**, avec **β = 3** en occupation et **0,5** sinon. | Coût linéaire des écarts en °C, plus fort en présence. |
| CO₂ | **C = max(0, CO₂̄ − 1 000 ppm)/(1 000 ppm)** en occupation, zéro sinon. | Coût du dépassement en présence. |
| Humidité | **H = max(0, 40 − HR̄, HR̄ − 60)/20** en occupation, zéro sinon. Écarts et dénominateur en points d’HR. | Coût des écarts des deux côtés de la plage. |
| Variation de commande | **A = Σᵢ \|aₜ,ᵢ − aₜ₋₁,ᵢ\|/6**, zéro au premier pas. | Variation sans dimension, normalisée par le changement maximal des trois niveaux. |
| Total | **rₜ₊₁ = −(E + βT + 2C + 0,1H + 0,05A)**. | Somme des coûts sans dimension. **info["reward"]** expose composantes, contributions pondérées, total et contraintes. |

Les équations donnent les paramètres par défaut de `RewardConfig`, qui permet de régler les seuils, plages, poids et échelles. Les coûts sont linéaires et non plafonnés. La simultanéité chauffage/Cooling n’ajoute aucun terme. Les mesures portent sur le pas terminé, et l’occupation réelle de ce pas sélectionne les contraintes. [Récompense implémentée](../../src/ecobuilding/sinergym_adapter/reward.py)

## 4. Décisions techniques, alternatives et justifications

| Domaine | Valeurs et justification connue | Limite de la justification |
|---|---|---|
| Sol et enveloppe | Sol Kiva **1,73 W/(m·K), 1 842 kg/m³ et 419 J/(kg·K)**. Les dimensions et couches permettent un bureau monozone simple, avec stockage thermique et transferts vers le sol. | Paramètres de sol provisoires, sans mesure géotechnique. La qualification finale ne fournit pas une justification quantitative complète du dimensionnement de l’enveloppe et du DX. |
| Occupation, air et humidité | Profil natif de deux occupants, partage sensible/latent calculé par EnergyPlus, avec **30 %** de radiant sur le sensible. L’occupation dynamique produit des profils synthétiques de 0, 1 ou 2 personnes. | Pas de calibration sur une occupation instrumentée. CO₂ extérieur de 420 ppm posé comme hypothèse. L’HR est observée sans actionneur indépendant. |
| HVAC | Consigne de référence Cooling **25 °C**, **24 °C** également testée. Ventilation **150 Pa/50 %** retenue comme cas intermédiaire entre **75 Pa/50 %** et **200 Pa/35 %**. | Les paramètres de ventilation et la consigne restent provisoires. Données d’équipement et de réseau nécessaires pour une calibration réelle. |
| Confort | Occupé **20–23 °C hiver**, **20–26 °C printemps et automne**, **23–26 °C été**, **CO₂ ≤ 1 000 ppm** et **HR 40–60 %**. Inoccupé **15–28 °C**, avec coûts CO₂ et HR désactivés. | Plages et coefficients validés comme conventions de conception. Aucune calibration empirique, analyse de sensibilité établissant leur optimalité ou validation réglementaire n’a été identifiée. |
| Calendrier et météo | Calendrier synthétique de **365 jours**, 1er janvier dimanche, épinglé à 2006 pour calculer les jours de semaine. Train/Validation/Test **255/55/55 jours**, **177/29/16 départs admissibles**. | La météo provient d’un seul EPW TMYx. La séparation inclut l’amorçage et les épisodes d’un même ensemble peuvent se chevaucher. |
| Seeds et comparaisons | Seed de sélection Train **380803**, distincte des seeds d’occupation **0–199**. Validation et Test utilisent **6 et 10 couples date/seed fixes**, avec plages **10000–10005** et **20000–20009**. | Les manifestes rendent les trajectoires de scénario comparables entre agents. Ils ne garantissent pas l’indépendance statistique des épisodes. |

[Hypothèses physiques](../../models/README.md) · Occupation dynamique, archive locale (`simulation-outputs/lot1-dynamic-occupancy/README.md`) · [Conventions MDP](../mdp.md) · [Calendrier et manifestes](../mdp-episodes.md)

### Scénarios et manifestes

Pour un départ de contrôle D, la fenêtre inclut les jours D−7 à D+6. Toute la fenêtre doit appartenir au même ensemble et respecter les contraintes de calendrier de l’adaptateur. Le jour de semaine transmis concerne le premier jour préparatoire. Les dates admissibles et les scénarios sont deux objets distincts. Train tire **200 scénarios avec remise** parmi **177 dates admissibles**, à raison d’un tirage par seed d’occupation. Validation et Test utilisent leurs **6 et 10 couples fixes**, issus respectivement de 29 et 16 dates admissibles. Les dates et seeds de référence sont maintenues dans le JSON. Générer puis partager les mêmes manifestes pour les évaluations appariées et relire les dates enregistrées. Utiliser des seeds d’agent distinctes et sélectionner les réglages sur Validation avant d’évaluer sur Test. [Configuration](../../configs/rl/office_mdp.json) · [Guide des épisodes](../mdp-episodes.md)

## 5. Difficultés rencontrées et solutions retenues

| Problématique | Solution apportée | Justification | Preuve de validation | Source |
|---|---|---|---|---|
| Échanges dalle–terrain et difficultés de maillage Slab | Kiva 2D, dalle isolée et périmètre exposé. | Garder la géométrie et représenter les échanges transitoires. Les températures mensuelles de sol imposées restent une simplification historique. | Exécution du modèle et contrôle géométrique, sans validation géotechnique du site. | [Fondation et validation](../../models/README.md) |
| Compromis entre air neuf, qualité de l’air et chauffage | Comparaison de deux infiltrations et de débits mécaniques équilibrés. | L’air neuf dilue le CO₂. Dans l’essai d’hiver, l’air extérieur à HR élevée a une teneur en vapeur plus basse. | CO₂ moyen occupé **1 251 ppm à 0,5 vol/h** et **1 960 ppm à 0,2 vol/h**. À 0/40/60 m³/h de ventilation, **1 960/954/819 ppm** et **9,716/11,173/11,970 kWh** de chauffage. | [Tableaux des essais](../../models/README.md) · CSV 0,5 vol/h, archive locale (`simulation-outputs/lot1-office-co2.2g8uyihl/0.5-ach-reference/eplusout.csv`) · CSV 0,2 vol/h, archive locale (`simulation-outputs/lot1-office-co2.2g8uyihl/0.2-ach/eplusout.csv`) |
| La disponibilité d’une plinthe ne permet pas d’imposer sa puissance | Résistance convective à fraction de puissance pilotable. | Séparer la puissance commandée de la demande thermostatique. | Transitions OFF/MEDIUM/HIGH, libération de l’actionneur, reset et combinaisons hiver/été. | Qualification chauffage, archive locale (`simulation-outputs/lot1-heating-final-validation/README.md`) |
| Surcharge de vitesse DX interprétée par la branche chauffage | Mémoriser la demande et écrire ou libérer la vitesse après le prédicteur. | La surcharge est commune. Une charge négative autorise la vitesse choisie et les autres charges la libèrent. La demande directe de charge en W et le changement de mode unitaire ont été étudiés sans intégration. | **34 simulations**, aucune erreur sévère et aucun avertissement après correction. L’ancien code produisait **3 212 occurrences** sur la semaine d’hiver. Les mesures et subdivisions HVAC ont été conservées dans les comparaisons. | Diagnostic DX, archive locale (`simulation-outputs/lot1-dx-warning-resolution/README.md`) |
| Puissance de ventilation et double comptage | Cas central **150 Pa/50 %**, sommation des trois postes et rapprochement avec le CSV natif. | Les compteurs ventilateurs se recouvrent et le handle API global vaut **−1**. | Six exécutions sans avertissement ni erreur sévère, en accord par niveau avec la relation débit–puissance. | Sensibilité ventilation, archive locale (`simulation-outputs/lot1-ventilation-energy/README.md`) |
| Synchronisation et arrêt du worker | Canaux de capacité un, identifiants, délais, annulation et jointure avant destruction. | Associer chaque résultat à son action et éviter de détruire un état encore utilisé. | Amorçages, resets, interruptions et récupérations vérifiés. **59 exécutions à code 0**, dont quatre interruptions volontaires, et 59 états détruits en qualification finale. | Qualification Sinergym, archive locale (`simulation-outputs/lot2-sinergym-prototype/results/37.2.7.5-final-qualification/qualification-simplifiee/README.md`) |
| Le comparateur ignorait un sous-pas hors fenêtre | Contrôler plages, cardinalités, groupes et ordre. | Le sous-pas 97 d’un épisode de 96 transitions échappait à la boucle appariée. Les répétitions légitimes du prédicteur restent permises. | **13/13 contrôles négatifs ou d’admissibilité**, **18/18 tests dédiés**, et 14 références exactes après correction. | Requalification A.1, archive locale (`simulation-outputs/lot2-sinergym-prototype/results/37.2.7.5-final-qualification/phase-a-correction/README.md`) |
| Risque de divergence EnergyPlus direct/Sinergym | Rejeu apparié à entrées homologues, références régénérées et comparaison des traces brutes. | Comparer l’effet de l’intégration. Les cinq cas natifs ou de libération hors contrat sont exclus du périmètre. | **14/14 cas exacts**, **3 072 transitions**, **23 033 sous-pas HVAC**, **25 461 lectures DX**, 14 paires epJSON et 14 paires CSV identiques octet pour octet. | Équivalence officielle, archive locale (`simulation-outputs/lot2-sinergym-prototype/results/37.2.7.5-final-qualification/qualification-simplifiee/README.md`) |

## 6. Qualifications et preuves techniques

La vérification des CSV d’origine a repris les **40 pas occupés** du scénario historique à profil continu pour chaque infiltration. Elle confirme l’association **0,5 vol/h → 1 251 ppm en moyenne, 1 459 ppm au maximum** et **0,2 vol/h → 1 960 ppm en moyenne, 2 706 ppm au maximum**. Les essais ont la même météo et utilisent la plinthe historique. Ils ne permettent pas une extrapolation annuelle. [Rapport des essais](../../models/README.md) · Données CO₂, archive locale (`simulation-outputs/lot1-office-co2.2g8uyihl/`)

### Campagnes et périmètres

| Campagne | Résultat et portée |
|---|---|
| Lot 1 — EnergyPlus direct, 36.7 | **39 tests métier** et **un test d’intégration** rejouant **19 simulations**, **3 648 pas de zone** et **23 683 sous-pas HVAC**. Aucun avertissement ni erreur sévère. Vérifie notamment les transitions, la chronologie et le rapprochement API/CSV du modèle piloté. Rapport, archive locale (`simulation-outputs/lot1-global-validation/README.md`) |
| Lot 2 — Intégration Sinergym, 37.2.7.5 | **91 tests logiciels** réussis avant et après, **neuf tests physiques** et démonstration conformes. Sur l’ensemble de la campagne, **59 exécutions EnergyPlus à code zéro**, dont quatre arrêts volontaires, **59 états détruits** et **2 674 empreintes préservées**. La phase hebdomadaire D supplémentaire a été retirée du périmètre final. Rapport, archive locale (`simulation-outputs/lot2-sinergym-prototype/results/37.2.7.5-final-qualification/qualification-simplifiee/README.md`) |
| Lot 2 — Équivalence, phase E de la 37.2.7.5 | **14/14 cas compatibles exacts**, **3 072 transitions**, **23 033 sous-pas HVAC**, **25 461 lectures DX**, **14 paires epJSON** et **14 paires de CSV natifs** identiques. Les références directes ont été régénérées et rapprochées des archives historiques avec les critères existants. Les cinq cas hors contrat restent exclus. Comparaisons, archive locale (`simulation-outputs/lot2-sinergym-prototype/results/37.2.7.5-final-qualification/qualification-simplifiee/equivalence-verifiee.json`) · [Protocole versionné](../sinergym-validation.md) |

La validation logicielle du MDP (38.8.4) a obtenu **106/106 tests**, avec succès des vérificateurs Gymnasium et Stable-Baselines3. La qualification physique (38.8.5) a exécuté quatre épisodes saisonniers Train et un rejeu hivernal, soit **3 360 transitions et 3 365 observations**. Les **27 actions** sont couvertes dans chaque épisode. Les états reconstruits correspondent exactement en float32. Les écarts maximaux sont **4,66 × 10⁻¹⁰ J** face au compteur électrique natif et **8,88 × 10⁻¹⁶** face au calcul indépendant de la récompense. Les traces comparées du rejeu hivernal sont identiques octet pour octet. Aucun avertissement ni erreur EnergyPlus. Ces résultats caractérisent une séquence pseudo-aléatoire de qualification. [Résultats MDP versionnés](../mdp-validation.md)

| Périmètre | Pièces de référence et disponibilité |
|---|---|
| Lot 1 — preuve métrologique et périmètre | Rapprochement API et CSV (`simulation-outputs/lot1-global-validation/replay/validation-api-csv.csv`), bilan énergétique (`simulation-outputs/lot1-global-validation/replay/bilan-energetique.csv`), exécutions (`simulation-outputs/lot1-global-validation/replay/runs.csv`) et semaines (`simulation-outputs/lot1-global-validation/replay/semaines.csv`), tous en archive locale. |
| Lot 1 — diagnostics | **avertissements.csv** et **transitions-physiques.csv** pour le DX, **comparaison-niveaux.csv** pour le choix du réglage de ventilation. Diagnostic DX, archive locale (`simulation-outputs/lot1-dx-warning-resolution/`) · Ventilation, archive locale (`simulation-outputs/lot1-ventilation-energy/`) |
| Lot 2 — intégration | **tests-negatifs-avant-apres.csv**, **equivalence-verifiee.json**, **inventaire-executions.csv** et **bilan-ressources.csv**. Contrôles A.1, archive locale (`simulation-outputs/lot2-sinergym-prototype/results/37.2.7.5-final-qualification/phase-a-correction/tests-negatifs-avant-apres.csv`) · Équivalence et ressources, archive locale (`simulation-outputs/lot2-sinergym-prototype/results/37.2.7.5-final-qualification/qualification-simplifiee/`) |
| Lot 2 — reproductibilité et seeds | **comparaison-c-d.png** illustre le rejeu identique. **profils-c-e.png** montre l’effet du changement de seed. Figures hebdomadaires, archive locale (`simulation-outputs/lot2-sinergym-prototype/results/37.2.5.6-seven-day-resets/attempt-03/`) |
| Lot 2 — qualification du MDP | **synthese.csv**, **resultats.json**, **energie-recompense.png**, **temperature-occupation.png**, ainsi que les manifestes et séquences d’actions de chaque épisode. Campagne 38.8.5, archive locale (`simulation-outputs/38.8.5-mdp/qualification-ekVjnJ/`) · [Graphiques et tableaux versionnés](../mdp-validation.md) |

## 7. Contrat de reprise pour le lot 3

Le lot 3 fournit maintenant une stratégie RBC saisonnière à hystérésis.
Elle lit l’observation initiale, choisit un triplet Heating/Cooling/Ventilation
à partir des données disponibles, appelle `step`, puis journalise les mesures
et la récompense du pas terminé. Elle peut être testée sur les mêmes scénarios
que les futurs agents. [Contrôleur RBC](../rbc.md) · [Exemple de boucle et de fermeture](quickstart.md#7-piloter-le-mdp-et-préparer-les-scénarios-pour-les-agents)

| Interface | Rôle, conditions et précautions | Code |
|---|---|---|
| `EcoBuildingEnv.reset()` | Prépare l’épisode et renvoie `(observation, info)` à la fin de l’amorçage. Passer les options du scénario pour l’occupation dynamique reproductible. Les cinq valeurs historiques sont nulles à ce point. Appeler avant le premier `step` et après la fin d’épisode. | [Façade](../../src/ecobuilding/sinergym_adapter/environment.py) |
| `EcoBuildingEnv.step()` | Après un reset réussi, transmettre un triplet entier admissible. Lit un résultat pour le pas de 900 s exécuté et renvoie `(observation, reward, terminated, truncated, info)`. Garder les appels séquentiels. Arrêter la boucle sur un indicateur de fin et traiter séparément les exceptions. | [Façade](../../src/ecobuilding/sinergym_adapter/environment.py) |
| `EcoBuildingEnv.close()` | Annule les attentes et attend le worker avant destruction de l’état. Appeler dans un `finally`, y compris lors d’un arrêt anticipé. Un échec de fermeture doit rester visible et interdit de repartir comme si le worker avait été nettoyé. | [Façade](../../src/ecobuilding/sinergym_adapter/environment.py) · [Cycle de vie](../sinergym-architecture.md) |
| `STATE_NAMES` | Ordre canonique des 20 champs de la projection MDP. L’utiliser pour associer les valeurs aux règles et respecter les unités du contrat. Une projection personnalisée ou historique a son propre schéma. | [État](../../src/ecobuilding/sinergym_adapter/state.py) · [Contrat MDP](../mdp.md) |
| `info["physical"]` | Instantané physique du résultat renvoyé, dont énergie, occupation, équipements et diagnostics. Choisir explicitement entre mesures de fin de zone et moyennes pondérées. L’instantané initial correspond à l’amorçage. | [Façade](../../src/ecobuilding/sinergym_adapter/environment.py) · [Observations](../../src/ecobuilding/observations.py) |
| `info["reward"]` | Composantes, contributions pondérées, total et contraintes de la transition contrôlée en mode MDP. Cette clé est absente au reset et dans le mode `legacy_zero`. | [Façade](../../src/ecobuilding/sinergym_adapter/environment.py) · [Récompense](../../src/ecobuilding/sinergym_adapter/reward.py) |
| `RewardConfig` | Configuration passée à la construction de la façade pour modifier les paramètres de récompense. Conserver les défauts qualifiés comme référence et tracer toute variante utilisée dans une comparaison. | [Récompense](../../src/ecobuilding/sinergym_adapter/reward.py) |
| `EpisodePlan.load_manifest()` | Relit les scénarios enregistrés sans nouveau tirage, en vérifiant leur cohérence avec le plan. Charger le plan correspondant et partager le même manifeste pour les évaluations appariées. | [Plan d’épisodes](../../src/ecobuilding/episodes.py) |
| `scenario.reset_options()` | Fournit `episode`, le mode dynamique et `occupancy_seed` à `reset(options=…)`. Garder le calendrier et la seed d’occupation du scénario. Une seed d’agent ne remplace pas cette seed. | [Scénario](../../src/ecobuilding/episodes.py) |

## 8. Erreurs techniques à éviter

| Erreur | Risque | Pratique à respecter |
|---|---|---|
| Évaluer sur la démonstration `legacy_zero` | Récompense toujours nulle et schéma d’observation historique pour cette démonstration. | Réserver ce mode aux rejeux compatibles et utiliser le mode MDP avec la projection par défaut pour RBC. |
| Additionner des compteurs électriques qui se recouvrent | Consommation et pénalité surévaluées, notamment si le ventilateur DX est ajouté une seconde fois. | Additionner chauffage, DX ventilateur inclus et ventilation équilibrée une fois chacun. Utiliser `Electricity:Facility` du CSV comme contrôle indépendant. |
| Assimiler la commande DX au froid fourni | Activation, énergie et effets de confort mal attribués. | Lire les diagnostics d’activation, de vitesse effective et de puissance en plus de la demande et de la commande appliquée. |
| Mélanger fin de zone et moyennes HVAC | Comparaisons API/CSV incohérentes et mauvais calcul de confort. | Aligner la fenêtre et l’unité de chaque signal. Utiliser les moyennes pondérées du pas terminé pour les grandeurs intérieures du MDP et distinguer puissance moyenne et énergie intégrée. |
| Donner à l’agent des informations futures | Évaluation optimiste et non reproductible dans les conditions du contrat. | Prendre chaque décision à partir des observations déjà reçues. Les profils et traces complets servent à construire ou à analyser les scénarios. |
| Déduire le mois du coût de l’heure encodée en fin de pas | Mauvaises bornes saisonnières à minuit lors d’un changement de saison. | Appliquer le mois de début du pas terminé et son occupation réelle pour le coût. L’horloge de l’observation décrit la fin du pas. |
| Régler la stratégie sur Test | Estimation biaisée de la généralisation. | Développer sur Train, sélectionner sur Validation et réserver Test à l’évaluation finale appariée. |
| Omettre la fermeture ou détruire l’état avant la jointure | Worker résiduel ou accès à un état détruit. | Utiliser `close()` en `finally`, laisser la façade gérer la jointure et propager les échecs de nettoyage. |
| Modifier le contrat qualifié sans justification | Décalage des transitions, incompatibilité des contrôleurs ou perte d’équivalence. | Garder l’ordre et les unités de l’état, l’ordre et les niveaux des actions, la temporalité et le protocole de comparaison. Documenter et requalifier toute évolution voulue. |

[Contrat MDP](../mdp.md) · [Architecture](../sinergym-architecture.md) · [Validation](../sinergym-validation.md)

## 9. Limites et perspectives

| Point fort ou faible | Impact sur le système | Limitation ou amélioration possible | Source |
|---|---|---|---|
| **Fort — Mesures et comptabilité auditables** | Les journaux relient commande, froid effectif, énergie par poste et compteur indépendant. | Conserver la distinction entre fin de zone et moyenne pondérée. Le rapprochement interne ne mesure pas l’erreur face à un bâtiment réel. | Bilan direct 36.7, archive locale (`simulation-outputs/lot1-global-validation/README.md`) |
| **Faible — Paramètres physiques peu calibrés** | Sol, infiltration, débits, courbes DX et gains internes déterminent la charge et le confort. | Confronter les hypothèses à des mesures ou documenter une sensibilité. Les justifications du dimensionnement ne sont pas complètes. | [Hypothèses du modèle](../../models/README.md) |
| **Faible — Représentation limitée de l’air et des usages** | Zone unique, CO₂ comme indicateur partiel, HR sans actionneur indépendant. | Étudier la stratification, les gains absents, les ouvertures et les hypothèses hygroscopiques avant extrapolation. Le pic d’HR du cas historique ne suffit pas à conclure à une condensation. | [Diagnostic humidité](../../models/README.md#humidité-et-apports-des-occupants) |
| **Fort — Scénarios appariés et séparation météo** | Les mêmes dates et profils pourront être utilisés pour RBC et PPO, avec séparation de la préparation. | Un TMYx unique, des fenêtres intragroupe chevauchantes et des profils d’occupation synthétiques limitent la généralisation. | [Calendrier](../mdp-episodes.md) · Occupation dynamique, archive locale (`simulation-outputs/lot1-dynamic-occupancy/README.md`) |
| **Faible — Dépendance au cycle de vie de Sinergym** | Une modification des callbacks privés peut désaligner les transitions ou le nettoyage. | Requalifier les changements de version. La RSS à long terme reste à caractériser. La sortie moteur non nulle après la dernière publication a été couverte par des doubles dans cette condition précise. | [Limites de l’adaptateur](../sinergym-architecture.md#limites) |
| **Faible — Observation et récompense à éprouver avec des agents** | L’observation est partielle, les dimensions ont des échelles hétérogènes et les poids sont configurables. | Évaluer énergie, confort, changements de commande et sensibilité aux poids et à γ. Les trois avertissements Gymnasium sur les bornes infinies du Box et l’absence d’EnvSpec restent connus. SB3 a réussi sans avertissement. | [Contrat MDP](../mdp.md) · [Validation MDP](../mdp-validation.md) |

### Perspectives pour les futurs lots

1. **Lots RBC et PPO.** Partager les mêmes manifestes d’évaluation, conserver des seeds d’agent séparées des seeds d’occupation et fixer la règle de sélection sur Validation avant l’épreuve Test. Présenter l’électricité par poste, le confort en occupation et les changements de commande à côté de la récompense cumulée. [Épisodes et manifestes](../mdp-episodes.md)
2. **Robustesse physique.** Prioriser les mesures d’infiltration, de ventilation et de performances DX, puis documenter la sensibilité aux paramètres du bâtiment, à la météo et aux profils d’occupation. Examiner les effets de la zone bien mélangée et les limites du contrôle de l’humidité avant toute généralisation. [Hypothèses du modèle](../../models/README.md)
3. **Validation de la fonction objectif.** Mesurer l’effet des plages, des poids et de γ sur les résultats des agents. La qualification actuelle établit le calcul de la récompense et sa reproductibilité, avec des objectifs de confort définis par le projet. [Récompense et validation](../mdp-validation.md)
4. **Maintenance.** Conserver les contrôles d’ordre des callbacks, l’équivalence appariée et la jointure du worker lors de chaque évolution de la pile. Évaluer séparément les ressources sur des exécutions longues quand ce besoin sera établi. [Cycle de vie](../sinergym-architecture.md)
