# Reading the EcoBuilding Streamlit dashboard

Use the [dashboard](../apps/streamlit/app.py) to answer three questions about the simulated office. How much electricity did a controller use? Were occupants comfortable? What happened to indoor air quality?

**RBC** is the seasonal rule-based controller. **PPO** stands for Proximal Policy Optimization, the algorithm used to train the policies we compare with RBC. The dashboard reads completed evaluations. Opening it, changing filters or downloading tables never starts EnergyPlus, trains an agent or edits the source files.

## 1. Start locally

Run these commands from the repository root in a Linux or macOS shell. If the project environment already includes Streamlit, skip the first three commands. For a dashboard-only environment, Python 3.12 and the [pinned Streamlit version](../requirements.in) are sufficient.

```bash
python3.12 -m venv ~/.venv-ecobuilding-dashboard
source ~/.venv-ecobuilding-dashboard/bin/activate
python -m pip install streamlit==1.68.0
python -m streamlit run apps/streamlit/app.py --server.address localhost --server.port 8501
```

Open [localhost:8501](http://localhost:8501). In a Dev Container, forward port 8501 and follow the [container launch instructions](rbc.md#local-streamlit-dashboard). Stop the server with Ctrl+C.

Completed results are kept outside Git. Ask the team for an evaluation archive if your checkout has none. Extract it locally and point **Results directory** to the parent folder visible to the Python process. The default is `simulation-outputs/sinergym-runs`. A typical layout is shown below.

```text
sinergym-runs/
├── <rbc-run>/                 summary.json + episodes.json
└── rl/results/<campaign>/     episodes.csv + optional meta.json and stats.csv
    └── traces/                <run>__000.csv, <run>__001.csv, ...
```

| Sidebar control | What to do |
| --- | --- |
| Workspace | Choose **RBC evaluations** for one rule-based run or **Controller comparisons** for a campaign. |
| Results directory | Enter the folder path and press Enter. The counts show how many results are available. |
| Refresh results | Clear the data cache and reload the files. The loaders normally cache results for 30 seconds. |
| Ignored results | Expand this list to find the file and reason for a rejected result. Check missing columns, invalid numbers and mismatched scenarios. |
| RBC evaluation | Choose the candidate run. An identical-results notice flags runs with matching result fingerprints. |
| Season | Restrict the campaign list by metadata. **Any season** shows all available campaigns. **Unknown** indicates missing season information. |
| Campaign | Select a comparison. Open **Campaign and controller IDs** to match short labels such as PPO 2 to the original controller IDs before citing them. |

If the list is empty, check the directory level first. RBC folders must be immediate children of the selected directory. The comparison loader searches recursively for `episodes.csv`.

## 2. Explore one RBC evaluation

The top cards show episode and transition counts, total electricity in kWh, cumulative reward and thermal violation rates. A transition is one 15-minute control step. **Source directory** identifies the run. Expand **Violation counts, severity and HVAC activity** for counts, temperature deviation accumulated over time (°C·h) and the sum of absolute changes in HVAC command levels.

| Tab | How to use it |
| --- | --- |
| Overview | Find high-energy episodes, inspect heating, DX cooling and ventilation totals, then compare violations, rewards and action changes. Occupied violations are a subset of all violations. Never add the two bars. |
| Compare with another run | Choose **Reference RBC run (baseline)** when a second run exists. Inspect parameter differences and candidate minus baseline. **Download RBC comparison CSV** saves the aggregate table. Episode differences require alignment. |
| Episode details | Inspect individual episodes. **Download episode data** saves their JSON records. |
| Configuration | Check the split, Gym seed, controller settings and hashes identifying the model, weather and episode plan. |

**Check the denominators.** In `rbc-validation-c29d6e8-20261230-143052/summary.json`, 6 episodes used 234.875645 kWh in total. The all-step thermal violation rate is 1,548 / 4,032 = **38.4%**. The occupied rate is 722 / 1,412 = **51.1%**. The second rate is higher because it only counts occupied steps in the denominator.

## 3. Walk through a controller comparison

A **scenario** identifies a control start and occupancy realization. A **run** is one execution of a controller, often associated with an agent seed. An **episode** is one run evaluated on one scenario.

### Overview

Read the split, season, aligned scenario count and averaging period above the tabs. Each controller has a run count and an episode count. Each episode row has equal weight in the mean. The dashboard says **Means per week** only when every episode has 7 × 24 × 4 = 672 steps. Otherwise it reports means per episode.

Select **Anticipation 500k 01** (`anticipation-c608cde-500k-01`) to reproduce this example from the team's validation archive. Each controller has six weekly episodes.

| Controller | Energy (kWh) | Occupied thermal violations (%) | CO₂ violation steps | Reward |
| --- | ---: | ---: | ---: | ---: |
| RBC | 47.33 | 48.48 | 6.33 | −196.01 |
| PPO | 54.74 | 36.32 | 39.17 | −155.12 |
| PPO 2 | 51.73 | 45.61 | 22.50 | −194.73 |

The first PPO policy used **7.41 kWh more per week** and reduced occupied thermal violations by **12.16 percentage points** relative to RBC. Its reward improved by **40.89**, while CO₂ violations increased. A higher reward can coexist with worse air quality. Read the [reward definition](mdp.md) before ranking controllers.

To check these numbers, download the episode CSV, group rows by `controller` and average `energy_kwh`, `occupied_violation_pct`, `co2_violation_steps` and `reward`. Subtract the RBC means before rounding. A mean of episode percentages can differ from a single rate pooled across all occupied steps. If RBC is absent, the dashboard shows no baseline deltas.

### Controller Comparison

- **Controllers** limits the charts and run table in this tab. The other tabs and CSV downloads keep the full eligible campaign.
- **Mean per week** or **Mean per episode** selects the bar metric. Energy and its equipment components use kWh. Peak power uses kW. Severity measures accumulated deviation in °C·h. Violation counts measure steps, action changes measure levels, and switches count events. Higher reward is preferable. Lower energy and fewer violations are preferable.
- **X axis** and **Y axis** choose the trade-off metrics. Each point averages one run across its episodes. Use the table below to identify the run. The plot does not calculate a Pareto frontier.

### Weekly Simulation

Choose **Scenario** by index, start date and occupancy seed. **Runs to plot** selects the temperature and CO₂ curves. **Display day window** zooms into a range when multiple days are available. **Run for HVAC command & occupancy profile** selects one of those runs for the final plot.

Follow the same hour across the plots. Compare indoor temperature with the comfort bounds and outdoor temperature (°C), check CO₂ concentration (ppm), then inspect heating, cooling, ventilation levels and occupant count. Command levels describe control decisions, not electrical power. Missing or incompatible traces produce a message instead of misleading curves.

### Detailed Results

| Tab | Contents and button |
| --- | --- |
| Controller summary | Means and sample standard deviations across episode rows. **Download controller summary CSV** exports these statistics. A single observation has no sample standard deviation. |
| Episode details | **Download episode details CSV** saves the individual rows used to calculate the means. |
| Paired statistics | **Download paired statistics CSV** saves the supplied comparisons when available. The dashboard reads these from `stats.csv` and does not rerun significance tests. |
| Configuration | Inspect the campaign metadata, including scenario definitions when supplied. |

## 4. Follow the Python code

Start at `main()` in [app.py](../apps/streamlit/app.py). Streamlit runs the script again after a widget changes. Cached loaders avoid repeated disk reads.

```text
RBC JSON ──► load_runs ──► validated run ──► render_rbc
Campaign CSV + JSON ──► load_comparisons ──► validate and group episodes
                                                    │
                                             visible_comparisons
                                                    │
                                             render_comparison
                                             ├─ Overview
                                             ├─ Controller Comparison
                                             ├─ Weekly Simulation ◄── load_comparison_traces ◄── Trace CSV
                                             └─ Detailed Results and CSV downloads
```

The following excerpts are from revision `2671d53`, with explanatory comments added.

```python
# The same date with a different occupancy seed is a different scenario.
def _scenario_key(row):
    return row["scenario"], row["control_start"], row["occupancy_seed"]
```

`load_runs()` checks SeasonalRBC summaries and episode counts. `load_comparisons()` parses numeric fields, checks scenario alignment and reads optional metadata and statistics. In `comparison_summary()`, each controller has its own list of episode rows.

```python
# The same loop handles reward, energy and the other comparison metrics.
for metric in COMPARISON_METRICS:
    values = [row[metric] for row in controller_rows]
    item[metric] = sum(values) / len(values)
    item[f"{metric}_std"] = _sample_std(values)
```

`visible_comparisons()` removes SAC after validation and before the loader caches the result. It also removes SAC summaries, metadata entries and statistical pairs involving SAC on either side. A SAC-only campaign disappears. A PPO/SAC campaign keeps PPO alone. The original files stay intact.

```python
# In render_comparison(), each tab delegates to one function.
with overview:
    render_overview(summary, styles)
with compare:
    render_controller_comparison(summary, rows, styles, period)
with traces:
    render_weekly_simulation(comparison, styles)
with details:
    render_detailed_results(comparison)
```

`controller_styles()` assigns short labels and colors. `pareto_points()` groups by controller and run. `build_trace_series()` checks that selected traces have identical step indices before slicing the day window. `display_csv_table()` passes the same rows to the table and CSV serializer.

## 5. Decide whether a comparison is valid

- For controller campaigns, each controller must cover the same set of scenario keys. A repeated key within a run is rejected. When scenario metadata is supplied, its start dates and occupancy seeds must agree with the rows. Check coverage per run yourself when comparing individual seeds. The automatic set check groups by controller.
- For two RBC evaluations, `rbc_run_comparison()` requires matching splits and ordered episode keys. If any occupancy seed is missing in a run, its keys fall back to dates with empty seeds. Treat this as weaker evidence. A mismatch leaves aggregate values visible for reference and suppresses paired episode results.
- Check the same weather, building, episode plan, horizon and reward settings. Keep training, validation and final test data separate. An agent seed and an occupancy seed serve different purposes. See the [episode plan](mdp-episodes.md).

## 6. Design choices, tests and limits

Uella's first dashboard (`5f17dc8`) focused on RBC. By `fc0d2be`, it already supported scenario checks, controller comparisons, run trade-offs and weekly traces. Issue #25 reorganized these features into four tabs, added explicit RBC deltas and filters, distinguished totals from means and excluded historical SAC experiments.

The final refactor uses native Streamlit cards, badges, columns and bars to avoid CSS tied to internal HTML. Vega-Lite remains for the scatter plot because the native version tested with fixed colors hid the controller legend. The shared CSV helper keeps table and export logic together.

Run the dashboard tests from the repository root.

```bash
python -m unittest discover -s tests/unit -p 'test_streamlit_dashboard.py' -v
```

The [11 unit tests](../tests/unit/test_streamlit_dashboard.py) cover loading, invalid inputs, comparisons, SAC filtering, labels and traces. Separately, the refactor was checked against `053d245` on 22 local campaigns. All 56 CSV download payloads matched byte for byte, and trace data and reconstructed series matched for 8 scenarios across 4 mixed campaigns. These counts describe the validation archive. A fresh checkout does not include it.

The simulated office is a single well-mixed zone with synthetic occupancy. These results cannot establish real-building savings. Useful next steps include per-run coverage warnings and uncertainty intervals across independent agent seeds.
