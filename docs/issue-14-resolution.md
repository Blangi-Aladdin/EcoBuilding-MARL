# Issue #14 — Investigation and Resolution of Excessive Heating/Cooling Oscillations

## 1. Executive Summary

The engineering and experimental work is complete for this investigation, but **issue #14 does not meet its acceptance criteria and must not be marked resolved**.

The main findings are:

- The corrected 28-feature PPO configuration trained for the requested 500,000 steps (SB3 completed 502,656 vectorized steps) for three independent agent seeds.
- On the same three cold Validation scenarios, aggregate direct heating/cooling reversals were **88.2 per episode for PPO versus 52.7 for RBC** (+67.5%). PPO seed results varied substantially: 165.7, 84.7 and 14.3.
- PPO reduced occupied temperature violation from 62.3% to 32.4% and occupied degree-hours from 58.90 to 13.41, but increased total electricity from 74.03 to 100.45 kWh (+35.7%). Its HVAC command changes also increased (+19.6%).
- PPO made 152.2 cooling requests per episode, of which 151.6 were ineffective; only 0.7 were effective, averaged over its three seeds and three episodes.
- Fixed-ventilation counterfactuals show a strong energy/IAQ/comfort tradeoff, not a single ventilation setting that resolves the oscillation.

The software changes provide more trustworthy cooling diagnostics and optional physical observations while preserving the original 20-value state by default and PPO action autonomy. They are **not a demonstrated performance solution**. No switching rule, dwell time, winter-cooling prohibition, or building-model alteration was introduced.

**Final verdict: PARTIAL INVESTIGATION / NOT RESOLVED.** The criteria requiring lower alternations and no material energy increase both fail in the full corrected PPO validation.

## 2. Initial Problem and Historical Observations

These are historical issue measurements and are not the corrected PPO baseline:

- 523 direct heating/cooling alternations over three Validation weeks.
- 1,006 cooling requests; 936 without effective refrigeration; 70 effective intervals.
- Every one of those 70 effective cooling intervals followed a heating request.
- December 10: 302 cooling requests, 299 unoccupied, and 40 consecutive alternating transitions.
- A no-cooling replay saved approximately 0.204 kWh.

The current analysis uses the same direct-transition definition: only `HEATING -> COOLING` and `COOLING -> HEATING` count. An OFF interval breaks the sequence.

## 3. Repository State and Related Contributions

The local branch was `fix/issue-14-ppo-oscillations`, at commit `1979e3a832a9b6d991d24dad166ba93f46e8b8b5`, equal to `origin/main` and containing the latest main changes referenced in the task. Existing user changes were preserved. No commit, push, PR creation, issue closure, branch change, or Test-split run occurred.

- **Issue #12 / PR #18:** completed zone-interval indoor temperature is already used by the direct observation and Sinergym state paths. It was not recreated.
- **Issue #13 / PR #19:** corrected reward and temperature timing are present. Old policies could not be treated as corrected-environment baselines without verifying their training configuration and normalization.
- **Issue #15 / PR #21:** its full change set was absent. This work selectively adds request/availability/speed/runtime and integrated DX measurements. It does not claim complete qualification of all PR #21 diagnostics.
- **Issue #16:** no change to the reference building model. Winter DX curves have a lower outdoor temperature boundary of 18 °C and should not be treated as calibrated below it.
- **Issue #17:** CO2 substep aggregation was not changed; adaptive timestep/CO2 discrepancies remain outside this issue.
- **Issue #9:** no heat recovery was added.
- **PR #23:** its preliminary analysis and tests were not blindly copied. Existing tracker code and new trace analysis are used. The high `action_weight=0.5` result was not repeated as a proposed solution.
- **PR #27 / main:** current HEAD is `1979e3a832a9b6d991d24dad166ba93f46e8b8b5`.

The local default `configs/rl/agent.yaml` uses `mode: heating`, `ventilation: rbc`, and `extended_observations: false`. For an autonomous thermal PPO experiment, `mode: thermal` is required. With default RBC ventilation, the PPO does **not** choose ventilation; the seasonal RBC CO2 rule does.

## 4. Root Cause and Contributing Mechanisms

### 4.1 Cooling requests without effective refrigeration — confirmed behavior

The fine-level action mapper maps one signed thermal action to heating or cooling. Cooling availability and DX speed are then synchronized against the EnergyPlus predictor: when predicted sensible load is not negative, the DX speed is set to zero. A requested cooling action therefore does not prove that refrigeration occurred.

The full corrected PPO cold Validation mean was 152.2 cooling requests per episode; 151.6 were ineffective and 0.7 were effective. For seeds 0 and 1, effective cooling was essentially absent (0 and 0.3 mean intervals respectively). This is a material mismatch between requested action and physical effect, and is consistent with the historical observation that winter cooling requests often have no refrigeration effect.

The optional observations now provide recent predicted load and effective speed, while diagnostics separately record request, commanded availability, substep availability, requested/used speed, runtime, thermal DX energy and electric DX energy. This is measured context, not proof that the policy learned to avoid ineffective actions. The results show it did not consistently do so.

### 4.2 Winter cooling model calibration — physical limitation, not corrected here

Cooling is controlled with the configured 25 °C setpoint, while winter occupied comfort bounds top out at 23 °C. The validated DX performance curves have a lower outdoor-temperature boundary of 18 °C; the historical winter cooling activations occurred around -7 to +2.15 °C. Consequently, interpreting winter cooling as calibrated refrigeration is not justified. No independent critical EnergyPlus defect was established, so issue #16 remains separate and the reference model was preserved.

### 4.3 Ventilation — controlled counterfactual evidence

Default PPO ventilation is the RBC CO2 rule, not a PPO-selected ventilation action. A fixed-ventilation override was added for counterfactual evaluation while holding the trained PPO policy, Validation scenarios, occupancy seeds and Gym seed constant. These are diagnostic variants, not proposed production controllers.

For corrected PPO seed 0 averaged across the three cold Validation episodes:

| Ventilation decision | Direct reversals | Total electricity (kWh) | Occupied violation (%) | Occupied CO2 exceedance steps | Fan electricity (kWh) |
|---|---:|---:|---:|---:|---:|
| RBC rule (reference) | 165.7 | 98.15 | 27.3 | 4.3 | 0.354 |
| Fixed level 0 | 229.0 | 97.35 | 29.6 | 202.7 | 0 |
| Fixed level 1 | 224.3 | 144.79 | 20.5 | 18.7 | 1.120 |
| Fixed level 2 | 0.0 | 251.03 | 33.9 | 0 | 3.360 |

Fixed level 0 greatly worsened air quality; levels 1 and 2 materially increased energy. Level 2's zero direct reversals coincided with very high heating energy, not an acceptable resolution. The replay shows ventilation has a substantial thermal/IAQ/energy interaction, but it does not prove that the proposed sequence “CO2 rise -> ventilation -> thermal loss -> heating -> overshoot -> cooling” is the sole cause. Each override changes the physical trajectory and downstream PPO observations/actions.

### 4.4 Thermal inertia, reward, observations

Completed-interval indoor temperature alignment and previous thermal actions are retained. The corrected policy received eight optional derived features in addition to the 20 base features: four historic trend/schedule values plus predicted cooling load, effective cooling speed, measured ventilation airflow and inlet temperature. There was no switching restriction or reversal penalty in the 500k campaign.

The experiment did not isolate thermal inertia as an independent cause. Nor did it establish that observation augmentation alone resolves the oscillations. Three-seed results were highly variable and aggregate direct reversals increased.

### 4.5 Cause classification

- **Confirmed contributors:** high winter cooling-request/no-effect frequency; non-calibrated winter DX performance range; ventilation can materially trade thermal energy against CO2.
- **Not established as sole/root cause:** ventilation alone, temperature delay, or a particular reward weight.
- **Not a confirmed issue-14 defect:** reference EnergyPlus physical model or CO2 aggregation. Keep issues #16 and #17 separate.

## 5. Experimental Protocol

### Environment and inputs

- HEAD: `1979e3a832a9b6d991d24dad166ba93f46e8b8b5`
- Docker image: `ecobuilding-marl:dev`, `linux/amd64`
- Qualified environment from the repository guide: Python 3.12.3, EnergyPlus 25.1.0-1c11a3d85f (API 0.2), Sinergym 3.12.2, Gymnasium 1.2.3, Stable-Baselines3 2.7.1, NumPy 2.5.5, PyTorch 2.9.1+cpu.
- Model SHA-256: `10bb0cc672e293b3f1f82afc31a38fff38f4795c67c928ef1ffec117383b2bf3`
- EPW SHA-256: `c3abc4cfd50efc65d6a7bdb7e35c3b7716489f803fc2135747833d6192e6725a`
- Plan: `configs/rl/office_mdp.json`; 15-minute decisions; gamma 0.99.
- Physical PPO/RBC evaluation split: **Validation only**. Test was not accessed.

### Corrected PPO training

Three independent agents used:

- `season=cold`, `mode=thermal`, `ventilation=rbc`
- `extended_observations=true` (28 float32 values; base state ordering unchanged)
- default reward `{}` and default PPO architecture/hyperparameters from `agent.yaml`
- seeds 0, 1, and 2
- requested `algo.total_timesteps=500000`, `algo.n_envs=2`, `algo.vec=subproc`
- training scenarios from Train only; validation callback uses Validation only
- Gym reset seed 42, independent of agent and occupancy seeds

Stable-Baselines3 vectorized rollout ended at 502,656 steps per seed because increments are in batches of two environments and the 1,344-step rollout length. The resulting models each have `final.zip`, `vecnorm.pkl`, `config.yaml`, `progress.csv`, and `evaluations.npz`.

Training run folders (ignored local outputs):

- `simulation-outputs/sinergym-runs/rl/models/ppo_thermal_cold_obs28_issue14-corrected_s0`
- `simulation-outputs/sinergym-runs/rl/models/ppo_thermal_cold_obs28_issue14-corrected_s1`
- `simulation-outputs/sinergym-runs/rl/models/ppo_thermal_cold_obs28_issue14-corrected_s2`

### Validation

Each PPO seed and RBC were evaluated against the same three cold Validation scenarios (start dates 11-24, 12-01, 12-10; occupancy seeds 10003, 10004, 10005; Gym seed 42). Each is a 672-transition controlled episode. Metrics below are scenario means, then equally weighted over the three PPO seeds where applicable. With three paired scenarios, the smallest exact two-sided Wilcoxon p-value is 0.25; this is descriptive, not a claim of statistical significance.

## 6. Training and Validation Results

### Corrected PPO per-seed Validation means

| Metric | Seed 0 | Seed 1 | Seed 2 | Three-seed mean |
|---|---:|---:|---:|---:|
| Direct thermal reversals / episode | 165.7 | 84.7 | 14.3 | 88.2 |
| Longest alternating run (reversals) | 23.3 | 21.0 | 3.0 | 15.8 |
| HVAC command changes | 287.0 | 317.7 | 236.3 | 280.3 |
| Cooling requests | 320.7 | 126.0 | 10.0 | 152.2 |
| Ineffective cooling requests | 320.7 | 125.7 | 8.3 | 151.6 |
| Effective cooling steps | 0.0 | 0.3 | 1.7 | 0.7 |
| Heating electricity (kWh) | 97.792 | 101.750 | 100.708 | 100.083 |
| DX electricity (kWh) | 0.000 | 0.005 | 0.013 | 0.006 |
| Ventilation electricity (kWh) | 0.354 | 0.362 | 0.365 | 0.360 |
| Total electricity (kWh) | 98.146 | 102.117 | 101.086 | 100.450 |
| Occupied thermal violation (%) | 27.283 | 31.745 | 38.201 | 32.410 |
| Occupied discomfort (°C·h) | 11.846 | 12.290 | 16.100 | 13.412 |
| Occupied CO2 exceedance steps | 4.333 | 4.667 | 4.667 | 4.556 |

### PPO versus RBC: aggregate absolute and relative changes

| Category | Metric | Corrected PPO mean | RBC mean | Absolute change (PPO - RBC) | Relative change |
|---|---|---:|---:|---:|---:|
| Oscillation | Direct reversals / episode | 88.222 | 52.667 | +35.556 | +67.5% |
| Oscillation | Longest alternating run | 15.778 | 20.667 | -4.889 | -23.7% |
| Switching | HVAC command changes | 280.333 | 234.333 | +46.000 | +19.6% |
| Cooling | Cooling requests | 152.222 | 28.667 | +123.556 | +431.0% |
| Cooling | Ineffective requests | 151.556 | 24.333 | +127.222 | +522.8% |
| Cooling | Effective cooling steps | 0.667 | 4.333 | -3.667 | -84.6% |
| Electricity | Heating (kWh) | 100.083 | 73.583 | +26.500 | +36.0% |
| Electricity | DX (kWh) | 0.006 | 0.087 | -0.081 | -93.1% |
| Electricity | Ventilation (kWh) | 0.360 | 0.356 | +0.004 | +1.2% |
| Electricity | Total (kWh) | 100.450 | 74.027 | +26.423 | +35.7% |
| Comfort | Occupied violation (%) | 32.410 | 62.268 | -29.858 pp | -48.0% |
| Comfort | Occupied discomfort (°C·h) | 13.412 | 58.902 | -45.490 | -77.2% |
| Air quality | Occupied CO2 exceedance steps | 4.556 | 4.000 | +0.556 | +13.9% |

The aggregate improvement in temperature comfort is accompanied by a clear energy increase and more direct reversals. Seed 2 had very few reversals, but seeds 0 and 1 did not; the median-seed or single-seed result cannot be presented as reliable success. Relative to the preliminary PR #23 values, these are corrected-observation, longer-trained, three-seed Validation results with physical effect diagnostics; they are not directly comparable because PR #23 used a different preliminary one-seed setup.

### Paired fixed-ventilation counterfactual (trained seed 0)

The fixed ventilation experiments held PPO weights, scenarios, occupancy seeds and Gym seed fixed. They are not trained agent comparisons:

| Variant | Reversals | Switches | Cooling requests | Ineffective requests | Effective cooling | Heating kWh | DX kWh | Fan kWh | Total kWh | Occupied violation (%) | Occupied CO2 exceedance steps |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| PPO with RBC ventilation | 165.7 | 287.0 | 320.7 | 320.7 | 0.0 | 97.792 | 0.000 | 0.354 | 98.146 | 27.283 | 4.333 |
| Fixed level 0 | 229.0 | 304.3 | 278.0 | 276.3 | 1.7 | 97.333 | 0.014 | 0 | 97.347 | 29.630 | 202.667 |
| Fixed level 1 | 224.3 | 396.0 | 163.7 | 163.7 | 0 | 143.667 | 0 | 1.120 | 144.787 | 20.475 | 18.667 |
| Fixed level 2 | 0 | 169.7 | 0 | 0 | 0 | 247.667 | 0 | 3.360 | 251.027 | 33.858 | 0 |

These data rule out fixed ventilation as a generally acceptable workaround. Fixed level 2 eliminates direct reversals in this one policy replay but costs 2.56x the default PPO energy and does not improve thermal comfort. It is not a solution.

### Candidate retraining attempt

A candidate configuration using thermal levels `[0, 0.5, 1.0]` and `unoccupied_heating_weight=1.0` was started as a possible correction. A two-worker attempt stopped before 500k; a one-worker retry also stopped at approximately 225,792 steps and produced no final PPO checkpoint. It was not evaluated and is not included in the before/after evidence. No successful candidate is claimed.

## 7. Implemented Changes and Why

1. **Cooling diagnostics:** report commanded availability/setpoint and requested speed separately from substep schedule availability, effective speed, runtime, thermal output, and electrical energy. Missing values are not interpreted as zero.
2. **Per-interval override reset:** direct and Sinergym paths now clear sticky setpoint-override state at zone start. Targeted physical equivalence passes afterward.
3. **Optional physical PPO features:** append predicted cooling load, effective DX speed, ventilation airflow and inlet temperature. The existing 20 features are preserved and the option remains false by default. Runs with the option now use the `_obs28` identifier; affected models require retraining.
4. **Fixed ventilation diagnostic override:** evaluate levels 0/1/2 without PPO selecting ventilation. The override is explicitly an experimental counterfactual and not a control restriction in normal mode.
5. **Oscillation analysis:** trace/episode metrics distinguish direct thermal reversals, mode changes, triplet command changes, and measured cooling effect.

PPO remains free to choose heating/cooling levels, and in `ventilation: agent` mode remains free to choose ventilation. No dwell-time rule, fixed minimum OFF period, winter prohibition, or reversal penalty was used in the accepted 500k runs.

## 8. Complete File Modification Table

This table lists the issue-14 source, test, script and documentation files modified or added in the current working tree, including pre-existing issue-14 work preserved at task start.

| File | Modification | Reason / expected behavior |
|---|---|---|
| `configs/rl/agent.yaml` | Clarified reward options | Expose existing reward override semantics |
| `docs/mdp.md` | Clarified state/reward timing | Keep MDP contract aligned with completed intervals |
| `docs/rl.md` | Documented optional physical observations, metrics and experiment semantics | Reproducibility and training compatibility |
| `scripts/check_action_levels.py` | Use completed zone-end temperature | Propagate the issue #12 correction |
| `scripts/plot_controllers.py` | Added physical diagnostic plots | Inspect command/effect trends |
| `scripts/run_rbc_evaluation.py` | Use completed zone-end temperature | Fix baseline evaluator propagation |
| `scripts/evaluate_controllers.py` | Added ventilation override for paired diagnostic runs | Controlled intervention without retraining |
| `scripts/analyze_oscillations.py` | Added trace metric aggregation | Reproduce required per-episode measures |
| `src/ecobuilding/actions.py` | Exposed cooling request/availability/setpoint | Distinguish requests from actuation |
| `src/ecobuilding/cooling.py` | Exposed requested and synchronized DX values | Distinguish requested from used speed |
| `src/ecobuilding/observations.py` | Added per-substep cooling/availability/energy diagnostics | Accurate physical activity measurement |
| `src/ecobuilding/simulation.py` | Reset sticky setpoint state and pass diagnostics | Direct runner consistency |
| `src/ecobuilding/sinergym_adapter/simulator.py` | Reset sticky setpoint state and pass diagnostics | Sinergym consistency |
| `src/ecobuilding/rl/agent.py` | Feed info to optional history features; allow evaluation-only ventilation override | Keep trained/reloaded feature sequence consistent |
| `src/ecobuilding/rl/config.py` | Added fixed ventilation diagnostic values and `_obs28` model suffix | Experiment naming and config |
| `src/ecobuilding/rl/env.py` | Feed info into extended observations; fixed ventilation support | Physical feature pipeline and counterfactual |
| `src/ecobuilding/rl/evaluation.py` | Added detailed episode totals, traces and pair statistics | Separate switches, reversals and measured effects |
| `src/ecobuilding/rl/features.py` | Added optional eight-value history vector | Thermal/ventilation physical context |
| `src/ecobuilding/rl/diagnostics.py` | Added physical activity and oscillation tracker | Metric definitions and trace data |
| `src/ecobuilding/sinergym_adapter/reward.py` | Added disabled-by-default optional reversal reward | Experiment support only; not enabled for result |
| `src/ecobuilding/sinergym_adapter/state.py` | Use completed-interval temperature | Preserve corrected temperature alignment |
| `tests/unit/test_cooling.py` | Added request/effect test | Guard physical action reporting |
| `tests/unit/test_evaluation_cli.py` | Updated fake observation schema | Match completed temperature path |
| `tests/unit/test_observations.py` | Added multi-substep cooling diagnostics test | Guard time aggregation |
| `tests/unit/test_rl.py` | Added/updated extended and fixed ventilation tests | Guard vector shape and mapping |
| `tests/unit/test_oscillations.py` | Added diagnostic tracker tests | Guard reversal/effect definitions |
| `tests/unit/sinergym_adapter/test_reward.py` | Added optional reward tests | Guard default unchanged reward |
| `tests/unit/sinergym_adapter/test_state.py` | Updated corrected temperature fixtures | Guard MDP temperature timing |
| `docs/issue-14-resolution.md` | Updated full final investigation and verdict | Record measured results and evidence |

`models/weather/` contains the local EPW input and is not a source modification. Training checkpoints and raw simulation output are under ignored `simulation-outputs/`; they are not tracked deliverables.

## 9. Commands, Tests and Validation

### Training commands

Executed through the documented `eb` Docker wrapper (each command mounts source read-only and `simulation-outputs` writable):

```bash
eb python scripts/train_agent.py --set season=cold mode=thermal extended_observations=true ventilation=rbc algo.seed=0 algo.n_envs=2 algo.vec=subproc algo.total_timesteps=500000 algo.eval_freq=20160 algo.eval_episodes=0 tag=issue14-corrected
eb python scripts/train_agent.py --set season=cold mode=thermal extended_observations=true ventilation=rbc algo.seed=1 algo.n_envs=2 algo.vec=subproc algo.total_timesteps=500000 algo.eval_freq=20160 algo.eval_episodes=0 tag=issue14-corrected
eb python scripts/train_agent.py --set season=cold mode=thermal extended_observations=true ventilation=rbc algo.seed=2 algo.n_envs=2 algo.vec=subproc algo.total_timesteps=500000 algo.eval_freq=20160 algo.eval_episodes=0 tag=issue14-corrected
```

All three completed and persisted a final model and normalization statistics. The vectorized environments reached 502,656 interactions per run.

### Validation commands

```bash
eb python scripts/evaluate_controllers.py --split validation --season cold --runs 'ppo_thermal_cold_obs28_issue14-corrected_s*' --name issue14-corrected-cold-val
eb python scripts/analyze_oscillations.py --results issue14-corrected-cold-val
eb python scripts/evaluate_controllers.py --split validation --season cold --runs 'ppo_thermal_cold_obs28_issue14-corrected_s0' --ventilation 0 --name issue14-corrected-s0-vent0
eb python scripts/evaluate_controllers.py --split validation --season cold --runs 'ppo_thermal_cold_obs28_issue14-corrected_s0' --ventilation 1 --name issue14-corrected-s0-vent1
eb python scripts/evaluate_controllers.py --split validation --season cold --runs 'ppo_thermal_cold_obs28_issue14-corrected_s0' --ventilation 2 --name issue14-corrected-s0-vent2
```

### Software and physical tests

- `eb python -m unittest discover -s tests/unit -v`: **189 tests passed**, 0 failures, exit 0.
- `eb python -m unittest discover -s tests/integration -p test_energyplus.py -v`: **2 test methods passed**, 19 direct replays / 3,648 steps, exit 0.
- `eb env ECOBUILDING_RUN_SINERGYM_INTEGRATION=1 python -m unittest discover -s tests/integration -p test_sinergym_energyplus.py -v`: seven methods passed in the full run; I08 initially failed because diagnostic metadata differed after sticky-state handling. The targeted I08 physical-equivalence test was rerun after the correction and passed. The entire Sinergym suite was not rerun after that final targeted correction.
- `git diff --check`: passed before the final report rewrite; must be checked again before publication.
- Smoke training at 1,344 steps was also run earlier and is superseded by the completed 500k runs.

### Result locations

- Main three-seed output: `simulation-outputs/sinergym-runs/rl/results/issue14-corrected-cold-val/`
- Ventilation counterfactuals: `simulation-outputs/sinergym-runs/rl/results/issue14-corrected-s0-vent0/`, `...vent1/`, `...vent2/`
- Models and `VecNormalize` statistics: `simulation-outputs/sinergym-runs/rl/models/ppo_thermal_cold_obs28_issue14-corrected_s{0,1,2}/`

## 10. Limitations and Related Issues

- **Acceptance failed:** more direct alternations and 35.7% more electricity versus RBC; CO2 exceedance steps increased 13.9%. No performance solution has been demonstrated.
- Only three cold Validation episodes were available for the cold-season paired comparison; small-sample p-values are not inferential evidence.
- The candidate using reduced cooling action levels and unoccupied-heating weight did not complete 500k and produced no final checkpoint; no performance conclusion can be drawn from it.
- Ventilation counterfactuals are evaluations of one fixed PPO policy, not trained strategies; mode 2 is an extreme diagnostic and not recommended.
- Issue #15: diagnostics are improved but the added subset is not a full PR #21 qualification during extended active refrigeration.
- Issue #16: winter DX performance curves are outside their stated lower outdoor-temperature calibration boundary. Physical correction belongs to that issue.
- Issue #17: adaptive HVAC substeps may affect CO2 readings; no CO2 aggregation correction is claimed here.
- Historical 523/1,006/936/70 figures lack their original per-transition traces in this workspace and cannot be recomputed from the checked-in repository.
- Do not load old checkpoints with 20- or 24-value inputs into the 28-value observation configuration. Every affected policy requires its own compatible normalization and training record.

## 11. Final Acceptance Checklist

| Criterion | Verdict | Evidence |
|---|---|---|
| Root cause technically explained | PARTIAL | Ineffective cooling and winter DX calibration range measured; no single causal mechanism established |
| Unnecessary direct reversals demonstrably reduced | FAIL | 88.2 PPO vs 52.7 RBC (+67.5%); highly seed-dependent |
| Requested/applied command mapping correct | PASS | Existing equality contract plus unit and physical integration coverage |
| Ineffective cooling separated from actual refrigeration | PASS | Diagnostics record measured thermal/electric effect separately |
| Total electricity does not materially increase | FAIL | 100.45 vs 74.03 kWh (+35.7%) |
| Occupied comfort does not deteriorate | PASS for this comparison | Violations 32.4% vs 62.3%; discomfort 13.41 vs 58.90 °C·h |
| Indoor air quality does not deteriorate | FAIL | CO2 exceedance 4.56 vs 4.00 steps (+13.9%) |
| Corrected temperature alignment preserved | PASS | Direct/simulator unit tests and EnergyPlus equivalence |
| Reference physical model preserved | PASS | No reference EPJSON change |
| PPO autonomy retained | PASS | No dwell time, prohibited mode or mandatory switching rule |
| Software and physical regression tests | PASS with scope noted | Unit and direct integration pass; targeted Sinergym I08 rerun passes |
| Overall issue #14 acceptance | **FAIL / NOT RESOLVED** | Energy and reversal criteria fail; IAQ criterion also fails |

## 12. Conclusion and Next Resolution Step

The corrected environment and diagnostics now expose relevant physical evidence, but additional state information alone did not resolve PPO oscillations. The completed 500k-step, three-seed corrected PPO campaign lowers occupied thermal discomfort but increases direct reversals, ineffective winter cooling requests, electricity and CO2 exceedances relative to RBC. Ventilation interventions confirm a real tradeoff and reject simplistic fixed-flow solutions.

Therefore the final validated verdict is **issue #14 remains unresolved**. Do not mark the issue closed or present this candidate as an accepted solution. A next candidate needs a physically justified action/reward/observation design and must be retrained on Train, then pass the same three-seed Validation protocol with no material energy increase, no comfort or IAQ deterioration, and a consistent reduction in direct reversals. Any winter DX physical calibration proposal belongs in issue #16, not as an unverified model change here.
