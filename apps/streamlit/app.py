"""Local dashboard for completed seasonal RBC evaluations and RL comparisons."""

import csv
from hashlib import sha256
from html import escape
import io
import json
import re
from math import isfinite, sqrt
from pathlib import Path

import streamlit as st


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RESULTS_DIR = ROOT / "simulation-outputs/sinergym-runs"
STEP_HOURS = 0.25
REQUIRED_SUMMARY_NUMBERS = (
    "energy_kwh", "reward", "heating_kwh", "cooling_dx_kwh",
    "ventilation_kwh", "transitions", "occupied_steps",
    "temperature_violation_steps",
)
OPTIONAL_SUMMARY_NUMBERS = (
    "occupied_temperature_violation_steps",
    "temperature_violation_c_sum",
    "co2_violation_steps",
    "humidity_violation_steps",
    "action_changes",
)
NONNEGATIVE_SUMMARY_NUMBERS = (
    "energy_kwh", "heating_kwh", "cooling_dx_kwh", "ventilation_kwh",
    "transitions", "occupied_steps", "temperature_violation_steps",
    "occupied_temperature_violation_steps", "temperature_violation_c_sum",
    "co2_violation_steps", "humidity_violation_steps", "action_changes",
)
COMPARISON_NUMERIC_FIELDS = (
    "reward", "energy_kwh", "heating_kwh", "cooling_dx_kwh", "ventilation_kwh",
    "occupied_violation_pct", "occupied_degree_hours", "temperature_violation_steps",
    "co2_violation_steps", "humidity_violation_steps", "action_changes", "switches",
    "peak_kw", "occupied_steps", "transitions",
)
COMPARISON_METRICS = (
    "reward", "energy_kwh", "heating_kwh", "cooling_dx_kwh", "ventilation_kwh",
    "occupied_violation_pct", "occupied_degree_hours", "temperature_violation_steps",
    "co2_violation_steps", "humidity_violation_steps", "action_changes", "switches",
    "peak_kw",
)
COMPARISON_NONNEGATIVE_FIELDS = tuple(
    field for field in COMPARISON_NUMERIC_FIELDS if field != "reward"
)
PARETO_X_METRICS = (
    "energy_kwh", "heating_kwh", "cooling_dx_kwh", "ventilation_kwh",
    "peak_kw", "action_changes", "switches",
)
PARETO_Y_METRICS = (
    "occupied_violation_pct", "occupied_degree_hours",
    "temperature_violation_steps", "co2_violation_steps",
    "humidity_violation_steps", "reward",
)
TRACE_NUMERIC_FIELDS = (
    "step", "occupants", "indoor_c", "outdoor_c", "co2_ppm", "rh_pct",
    "low_c", "high_c", "heating", "cooling", "ventilation",
)
TRACE_NONNEGATIVE_FIELDS = (
    "step", "occupants", "co2_ppm", "rh_pct", "heating", "cooling", "ventilation",
)


def valid_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
    )


def valid_count(value):
    return type(value) is int and value >= 0


def parse_results_dir(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return Path(value).expanduser()
    except (OSError, RuntimeError):
        return None


def _sample_std(values):
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return sqrt(variance)


def _to_csv(rows):
    if not rows:
        return ""
    fieldnames = list(rows[0].keys())
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def _valid_summary(summary):
    if (
        type(summary.get("episodes")) is not int
        or summary["episodes"] < 1
        or any(not valid_number(summary.get(key)) for key in REQUIRED_SUMMARY_NUMBERS)
        or any(
            key in summary and not valid_number(summary[key])
            for key in OPTIONAL_SUMMARY_NUMBERS
        )
    ):
        return False
    if any(
        key in summary and summary[key] < 0
        for key in NONNEGATIVE_SUMMARY_NUMBERS
    ):
        return False
    if any(
        key in summary and not valid_count(summary[key])
        for key in (
            "transitions", "occupied_steps", "temperature_violation_steps",
            "occupied_temperature_violation_steps", "co2_violation_steps",
            "humidity_violation_steps",
        )
    ):
        return False
    transitions = summary["transitions"]
    if summary["temperature_violation_steps"] > transitions:
        return False
    if (
        "occupied_temperature_violation_steps" in summary
        and summary["occupied_temperature_violation_steps"] > summary["temperature_violation_steps"]
    ):
        return False
    if (
        "occupied_temperature_violation_steps" in summary
        and summary["occupied_temperature_violation_steps"] > summary["occupied_steps"]
    ):
        return False
    if "occupied_steps" in summary and summary["occupied_steps"] > transitions:
        return False
    return True


def _fingerprint(summary, episodes):
    payload = json.dumps(
        {"summary": summary, "episodes": episodes},
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return sha256(payload).hexdigest()


def identical_result_groups(runs):
    groups = {}
    for run in runs:
        groups.setdefault(run["fingerprint"], []).append(run["name"])
    return [names for names in groups.values() if len(names) > 1]


def _read_csv(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def comparison_summary(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault(row["controller"], []).append(row)
    summary = []
    for controller, controller_rows in grouped.items():
        item = {
            "controller": controller,
            "runs": len({row["run"] for row in controller_rows}),
            "episodes": len(controller_rows),
        }
        for metric in COMPARISON_METRICS:
            values = [row[metric] for row in controller_rows]
            item[metric] = sum(values) / len(values)
            item[f"{metric}_std"] = _sample_std(values)
        summary.append(item)
    return summary


def pareto_points(rows, x_metric="energy_kwh", y_metric="occupied_violation_pct"):
    grouped = {}
    for row in rows:
        grouped.setdefault((row["controller"], row["run"]), []).append(row)
    points = []
    for (controller, run_name), run_rows in grouped.items():
        points.append({
            "controller": controller,
            "run": run_name,
            "episodes": len(run_rows),
            x_metric: sum(row[x_metric] for row in run_rows) / len(run_rows),
            y_metric: sum(row[y_metric] for row in run_rows) / len(run_rows),
        })
    return points


def _rbc_episode_keys(episodes):
    has_seeds = all(episode.get("occupancy_seed") is not None for episode in episodes)
    if has_seeds:
        return [(episode["control_start"], episode["occupancy_seed"]) for episode in episodes]
    return [(episode["control_start"], None) for episode in episodes]


def _rbc_metric_value(summary, key):
    if key == "occupied_thermal_violation_rate_pct":
        occ_viol = summary.get("occupied_temperature_violation_steps")
        occ_steps = summary.get("occupied_steps")
        if occ_viol is None or not occ_steps:
            return None
        return 100.0 * occ_viol / occ_steps
    if key == "temperature_violation_deg_h":
        c_sum = summary.get("temperature_violation_c_sum")
        return c_sum * STEP_HOURS if c_sum is not None else None
    return summary.get(key)


def rbc_run_comparison(baseline_run, candidate_run):
    base_summary = baseline_run["summary"]
    cand_summary = candidate_run["summary"]
    base_episodes = baseline_run["episodes"]
    cand_episodes = candidate_run["episodes"]

    aligned = (
        base_summary.get("split") == cand_summary.get("split")
        and _rbc_episode_keys(base_episodes) == _rbc_episode_keys(cand_episodes)
    )

    metric_specs = (
        ("reward", "Cumulative reward"),
        ("energy_kwh", "Total energy (kWh)"),
        ("heating_kwh", "Heating energy (kWh)"),
        ("cooling_dx_kwh", "DX cooling energy (kWh)"),
        ("ventilation_kwh", "Ventilation energy (kWh)"),
        ("occupied_temperature_violation_steps", "Occupied thermal violations (steps)"),
        ("occupied_thermal_violation_rate_pct", "Occupied thermal violation rate (%)"),
        ("temperature_violation_steps", "All-step thermal violations (steps)"),
        ("temperature_violation_deg_h", "Thermal violation severity (°C·h)"),
        ("co2_violation_steps", "CO2 violations (steps)"),
        ("humidity_violation_steps", "Humidity violations (steps)"),
        ("action_changes", "Action changes"),
    )

    metrics = []
    for key, label in metric_specs:
        base_val = _rbc_metric_value(base_summary, key)
        cand_val = _rbc_metric_value(cand_summary, key)
        if base_val is None and cand_val is None:
            continue
        delta = (
            cand_val - base_val
            if base_val is not None and cand_val is not None
            else None
        )
        pct_change = (
            100.0 * delta / abs(base_val)
            if delta is not None and base_val != 0
            else None
        )
        metrics.append({
            "key": key,
            "metric": label,
            "baseline": base_val,
            "candidate": cand_val,
            "delta": delta,
            "pct_change": pct_change,
        })

    base_cfg = base_summary.get("controller_config") or {}
    cand_cfg = cand_summary.get("controller_config") or {}
    config_diff = {}
    if isinstance(base_cfg, dict) and isinstance(cand_cfg, dict):
        for key in sorted(set(base_cfg) | set(cand_cfg)):
            if base_cfg.get(key) != cand_cfg.get(key):
                config_diff[key] = {
                    "baseline": base_cfg.get(key),
                    "candidate": cand_cfg.get(key),
                }

    episode_deltas = []
    if aligned:
        for index, (base_ep, cand_ep) in enumerate(zip(base_episodes, cand_episodes)):
            base_occ = base_ep.get("occupied_temperature_violation_steps")
            cand_occ = cand_ep.get("occupied_temperature_violation_steps")
            base_act = base_ep.get("action_changes")
            cand_act = cand_ep.get("action_changes")
            episode_deltas.append({
                "episode": f"{index + 1} — {base_ep['control_start']}",
                "control_start": base_ep["control_start"],
                "occupancy_seed": base_ep.get("occupancy_seed"),
                "baseline_reward": base_ep["reward"],
                "candidate_reward": cand_ep["reward"],
                "delta_reward": cand_ep["reward"] - base_ep["reward"],
                "baseline_energy_kwh": base_ep["energy_kwh"],
                "candidate_energy_kwh": cand_ep["energy_kwh"],
                "delta_energy_kwh": cand_ep["energy_kwh"] - base_ep["energy_kwh"],
                "baseline_occupied_violations": base_occ,
                "candidate_occupied_violations": cand_occ,
                "delta_occupied_violations": (
                    cand_occ - base_occ
                    if base_occ is not None and cand_occ is not None
                    else None
                ),
                "baseline_action_changes": base_act,
                "candidate_action_changes": cand_act,
                "delta_action_changes": (
                    cand_act - base_act
                    if base_act is not None and cand_act is not None
                    else None
                ),
            })

    return {
        "aligned": aligned,
        "metrics": metrics,
        "config_diff": config_diff,
        "episodes": episode_deltas,
    }


def _scenario_key(row):
    return row["scenario"], row["control_start"], row["occupancy_seed"]


def _valid_scenario_alignment(rows):
    grouped = {}
    run_scenarios = set()
    for row in rows:
        grouped.setdefault(row["controller"], set()).add(_scenario_key(row))
        run_key = row["run"], _scenario_key(row)
        if run_key in run_scenarios:
            return False
        run_scenarios.add(run_key)
    scenario_sets = list(grouped.values())
    return bool(scenario_sets) and all(scenarios == scenario_sets[0] for scenarios in scenario_sets)


def _valid_meta_scenarios(meta, rows):
    if not meta:
        return True
    scenarios = meta.get("scenarios", [])
    if not isinstance(scenarios, list):
        return False
    expected = []
    for scenario in scenarios:
        if (
            not isinstance(scenario, dict)
            or not isinstance(scenario.get("control_start"), str)
            or not valid_count(scenario.get("occupancy_seed"))
        ):
            return False
        expected.append((scenario["control_start"], scenario["occupancy_seed"]))
    actual = sorted({
        (row["control_start"], row["occupancy_seed"])
        for row in rows
    })
    return sorted(expected) == actual


def _parse_trace_rows(raw_rows):
    if not raw_rows:
        return None
    parsed = []
    previous_step = -1
    for raw in raw_rows:
        row = {}
        try:
            for field in TRACE_NUMERIC_FIELDS:
                value = float(raw[field])
                if not valid_number(value):
                    return None
                if field in TRACE_NONNEGATIVE_FIELDS and value < 0:
                    return None
                row[field] = value
        except (KeyError, TypeError, ValueError):
            return None
        step = int(row["step"])
        if step != row["step"] or step <= previous_step:
            return None
        if row["low_c"] > row["high_c"]:
            return None
        row["step"] = step
        row["hour"] = step * STEP_HOURS
        previous_step = step
        parsed.append(row)
    return parsed


@st.cache_data(ttl=30)
def load_comparison_traces(comparison_path, scenario_index, run_names):
    traces = {}
    errors = []
    traces_dir = Path(comparison_path) / "traces"
    if not traces_dir.is_dir():
        return traces, errors

    for run_name in run_names:
        trace_path = traces_dir / f"{run_name}__{scenario_index:03d}.csv"
        if not trace_path.is_file():
            continue
        try:
            raw_rows = _read_csv(trace_path)
        except (OSError, csv.Error) as exc:
            errors.append(f"{trace_path}: {exc}")
            continue
        parsed = _parse_trace_rows(raw_rows)
        if parsed is None:
            errors.append(f"{trace_path}: required trace columns are missing or invalid")
            continue
        traces[run_name] = parsed
    return traces, errors


def build_trace_series(traces_by_run, day_range=None):
    if not traces_by_run:
        return None
    first_rows = next(iter(traces_by_run.values()))
    reference_steps = [row["step"] for row in first_rows]
    if any([row["step"] for row in rows] != reference_steps for rows in traces_by_run.values()):
        return None

    if day_range is not None:
        start_day, end_day = day_range
        min_hour = (start_day - 1) * 24.0
        max_hour = end_day * 24.0
        indices = [
            idx for idx, row in enumerate(first_rows)
            if min_hour <= row["hour"] < max_hour
        ]
    else:
        indices = list(range(len(first_rows)))

    if not indices:
        return None

    hours = [first_rows[idx]["hour"] for idx in indices]
    temperature = {
        "Hour": hours,
        "Comfort low (°C)": [first_rows[idx]["low_c"] for idx in indices],
        "Comfort high (°C)": [first_rows[idx]["high_c"] for idx in indices],
        "Outdoor (°C)": [first_rows[idx]["outdoor_c"] for idx in indices],
    }
    co2 = {"Hour": hours}
    actions_by_run = {}
    for run_name, rows in traces_by_run.items():
        temperature[f"{run_name} (°C)"] = [rows[idx]["indoor_c"] for idx in indices]
        co2[f"{run_name} (ppm)"] = [rows[idx]["co2_ppm"] for idx in indices]
        actions_by_run[run_name] = {
            "Hour": hours,
            "Heating level": [rows[idx]["heating"] for idx in indices],
            "Cooling level": [rows[idx]["cooling"] for idx in indices],
            "Ventilation level": [rows[idx]["ventilation"] for idx in indices],
            "Occupants": [rows[idx]["occupants"] for idx in indices],
        }

    return {
        "temperature": temperature,
        "co2": co2,
        "actions_by_run": actions_by_run,
    }


def is_sac(name):
    return bool(re.match(r"^sac(?:$|[^a-z0-9]|check)", str(name).strip(), re.I))


def _visible_metadata(value, excluded):
    # Run IDs occur both as list entries and as keys in per-run settings.
    def hidden(item):
        return isinstance(item, str) and (item in excluded or is_sac(item))

    if isinstance(value, dict):
        return {key: _visible_metadata(item, excluded) for key, item in value.items()
                if not hidden(key) and not hidden(item)}
    if isinstance(value, list):
        return [_visible_metadata(item, excluded) for item in value if not hidden(item)]
    return value


def visible_comparisons(comparisons):
    """Exclude SAC after scenario validation, before caching data for any view."""
    visible = []
    for campaign in comparisons:
        rows = [row for row in campaign["rows"] if not is_sac(row["controller"])]
        if not rows:
            continue
        excluded = {
            row[key] for row in campaign["rows"] if is_sac(row["controller"])
            for key in ("controller", "run")
        }
        stats = [
            row for row in campaign["stats"]
            if not any(is_sac(row.get(key)) or row.get(key) in excluded
                       for key in ("controller", "reference"))
        ]
        name = campaign["name"]
        if is_sac(name):
            name = re.sub(r"^sac(?:check)?", "campaign", name, flags=re.I)
        visible.append({
            **campaign, "name": name, "rows": rows, "stats": stats,
            "summary": [row for row in campaign["summary"] if not is_sac(row["controller"])],
            "meta": _visible_metadata(campaign["meta"], excluded),
        })
    return visible


@st.cache_data(ttl=30)
def load_comparisons(results_dir):
    comparisons = []
    errors = []
    if not results_dir.is_dir():
        return comparisons, errors

    try:
        episode_paths = sorted(results_dir.rglob("episodes.csv"))
    except OSError as exc:
        return comparisons, [f"{results_dir}: {exc}"]

    for episodes_path in episode_paths:
        folder = episodes_path.parent
        try:
            raw_rows = _read_csv(episodes_path)
        except (OSError, csv.Error) as exc:
            errors.append(f"{episodes_path}: {exc}")
            continue
        if not raw_rows:
            errors.append(f"{episodes_path}: expected at least one episode")
            continue

        rows = []
        valid = True
        for raw in raw_rows:
            row = dict(raw)
            if not row.get("controller") or not row.get("run"):
                valid = False
                break
            try:
                for field in COMPARISON_NUMERIC_FIELDS:
                    row[field] = float(row[field])
                    if not valid_number(row[field]):
                        valid = False
                        break
                    if field in COMPARISON_NONNEGATIVE_FIELDS and row[field] < 0:
                        valid = False
                        break
                if not valid:
                    break
                row["scenario"] = int(row["scenario"])
                row["occupancy_seed"] = int(row["occupancy_seed"])
            except (KeyError, TypeError, ValueError):
                valid = False
                break
            if (
                not valid_count(row["scenario"])
                or not valid_count(row["occupancy_seed"])
                or not isinstance(row.get("control_start"), str)
                or not row["control_start"]
                or row["occupied_violation_pct"] > 100
                or row["occupied_steps"] > row["transitions"]
                or row["temperature_violation_steps"] > row["transitions"]
            ):
                valid = False
                break
            rows.append(row)
        if not valid:
            errors.append(f"{episodes_path}: required comparison metrics are missing or invalid")
            continue
        if not _valid_scenario_alignment(rows):
            errors.append(f"{episodes_path}: controllers do not use identical scenarios")
            continue

        meta = {}
        meta_path = folder / "meta.json"
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                errors.append(f"{meta_path}: {exc}")
                continue
            if not isinstance(meta, dict):
                errors.append(f"{meta_path}: expected a JSON object")
                continue
            if not isinstance(meta.get("scenarios", []), list):
                errors.append(f"{meta_path}: scenarios must be a JSON list")
                continue
            if not _valid_meta_scenarios(meta, rows):
                errors.append(f"{meta_path}: scenarios do not match episodes.csv")
                continue

        stats = []
        stats_path = folder / "stats.csv"
        if stats_path.is_file():
            try:
                stats = _read_csv(stats_path)
            except (OSError, csv.Error) as exc:
                errors.append(f"{stats_path}: {exc}")
                continue
            if not all(isinstance(row, dict) for row in stats):
                errors.append(f"{stats_path}: expected CSV rows")
                continue

        comparisons.append({
            "name": folder.name,
            "path": folder,
            "rows": rows,
            "summary": comparison_summary(rows),
            "meta": meta,
            "stats": stats,
        })
    return visible_comparisons(comparisons), errors


@st.cache_data(ttl=30)
def load_runs(results_dir):
    runs = []
    errors = []
    if not results_dir.is_dir():
        return runs, errors

    try:
        summary_paths = sorted(results_dir.glob("*/summary.json"))
    except OSError as exc:
        return runs, [f"{results_dir}: {exc}"]

    for summary_path in summary_paths:
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"{summary_path}: {exc}")
            continue
        if not isinstance(summary, dict):
            errors.append(f"{summary_path}: expected a JSON object")
            continue
        if summary.get("controller") != "SeasonalRBC":
            continue
        if not _valid_summary(summary):
            errors.append(f"{summary_path}: required summary metrics are missing or invalid")
            continue

        episodes_path = summary_path.parent / "episodes.json"
        try:
            episodes = json.loads(episodes_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"{episodes_path}: {exc}")
            continue
        if not isinstance(episodes, list) or not all(isinstance(row, dict) for row in episodes):
            errors.append(f"{episodes_path}: expected a JSON list of episode summaries")
            continue
        if len(episodes) != summary["episodes"]:
            errors.append(f"{episodes_path}: episode count does not match {summary_path}")
            continue
        if not all(
            isinstance(episode.get("control_start"), str)
            and valid_number(episode.get("energy_kwh"))
            and valid_number(episode.get("reward"))
            and valid_count(episode.get("transitions"))
            and valid_count(episode.get("temperature_violation_steps"))
            and valid_count(episode.get("occupied_steps"))
            and episode["temperature_violation_steps"] <= episode["transitions"]
            and episode["occupied_steps"] <= episode["transitions"]
            and (
                episode.get("occupied_temperature_violation_steps") is None
                or (
                    valid_count(episode["occupied_temperature_violation_steps"])
                    and episode["occupied_temperature_violation_steps"]
                    <= episode["temperature_violation_steps"]
                    and episode["occupied_temperature_violation_steps"]
                    <= episode["occupied_steps"]
                )
            )
            and (
                episode.get("action_changes") is None
                or (valid_number(episode["action_changes"]) and episode["action_changes"] >= 0)
            )
            and (
                episode.get("temperature_violation_c_sum") is None
                or (
                    valid_number(episode["temperature_violation_c_sum"])
                    and episode["temperature_violation_c_sum"] >= 0
                )
            )
            for episode in episodes
        ):
            errors.append(f"{episodes_path}: episode dates or energy values are missing or invalid")
            continue
        runs.append({
            "name": summary_path.parent.name,
            "path": summary_path.parent,
            "summary": summary,
            "episodes": episodes,
            "fingerprint": _fingerprint(summary, episodes),
        })
    return runs, errors


def _render_rbc_pair_comparison(run, runs):
    other_runs = [item for item in runs if item["name"] != run["name"]]
    if not other_runs:
        st.info("Load at least two RBC runs in the results directory to compare them side by side.")
        return

    baseline_name = st.selectbox(
        "Reference RBC run (baseline)",
        [item["name"] for item in other_runs],
        key=f"rbc-baseline-{run['name']}",
    )
    baseline_run = next(item for item in other_runs if item["name"] == baseline_name)
    diff = rbc_run_comparison(baseline_run, run)

    st.caption(f"Comparing **{run['name']}** (candidate) against **{baseline_run['name']}** (baseline)")
    if not diff["aligned"]:
        st.warning(
            "These two runs do not share identical splits or episode scenarios. "
            "Aggregate metrics are shown for reference only."
        )

    if diff["config_diff"]:
        st.subheader("Controller configuration differences")
        st.dataframe(
            [
                {
                    "Parameter": param,
                    "Baseline": values["baseline"],
                    "Candidate": values["candidate"],
                }
                for param, values in diff["config_diff"].items()
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("Both runs use identical RBC controller parameters.")

    metric_lookup = {row["key"]: row for row in diff["metrics"]}
    delta_columns = st.columns(4)
    reward_row = metric_lookup.get("reward")
    if reward_row and reward_row["delta"] is not None:
        delta_columns[0].metric(
            "Cumulative reward",
            f"{reward_row['candidate']:,.2f}",
            f"{reward_row['delta']:+,.2f}",
        )
    energy_row = metric_lookup.get("energy_kwh")
    if energy_row and energy_row["delta"] is not None:
        delta_columns[1].metric(
            "Total energy",
            f"{energy_row['candidate']:,.2f} kWh",
            f"{energy_row['delta']:+,.2f} kWh",
            delta_color="inverse",
        )
    occ_row = metric_lookup.get("occupied_temperature_violation_steps")
    if occ_row and occ_row["delta"] is not None:
        delta_columns[2].metric(
            "Occupied thermal violations",
            int(occ_row["candidate"]),
            f"{int(occ_row['delta']):+d} steps",
            delta_color="inverse",
        )
    else:
        delta_columns[2].metric("Occupied thermal violations", "N/A")
    action_row = metric_lookup.get("action_changes")
    if action_row and action_row["delta"] is not None:
        delta_columns[3].metric(
            "Action changes",
            f"{int(round(action_row['candidate'])):,}",
            f"{int(round(action_row['delta'])):+,}",
            delta_color="inverse",
        )
    else:
        delta_columns[3].metric("Action changes", "N/A")

    st.subheader("Aggregate comparison")
    table_rows = [
        {
            "Metric": row["metric"],
            baseline_run["name"]: round(row["baseline"], 3) if row["baseline"] is not None else None,
            run["name"]: round(row["candidate"], 3) if row["candidate"] is not None else None,
            "Delta (candidate - baseline)": round(row["delta"], 3) if row["delta"] is not None else None,
            "Change (%)": round(row["pct_change"], 2) if row["pct_change"] is not None else None,
        }
        for row in diff["metrics"]
    ]
    st.dataframe(table_rows, width="stretch", hide_index=True)
    st.download_button(
        "Download RBC comparison CSV",
        data=_to_csv(table_rows).encode("utf-8"),
        file_name=f"{run['name']}-vs-{baseline_run['name']}.csv",
        mime="text/csv",
    )

    if diff["episodes"]:
        st.subheader("Cumulative reward (unitless) by episode (baseline vs. candidate)")
        st.bar_chart(
            {
                "Episode": [ep["episode"] for ep in diff["episodes"]],
                baseline_run["name"]: [ep["baseline_reward"] for ep in diff["episodes"]],
                run["name"]: [ep["candidate_reward"] for ep in diff["episodes"]],
            },
            x="Episode", stack=False, color=[TEAL, BLUE],
        )
        st.subheader("Total energy by episode in kWh (baseline vs. candidate)")
        st.bar_chart(
            {
                "Episode": [ep["episode"] for ep in diff["episodes"]],
                baseline_run["name"]: [ep["baseline_energy_kwh"] for ep in diff["episodes"]],
                run["name"]: [ep["candidate_energy_kwh"] for ep in diff["episodes"]],
            },
            x="Episode", stack=False, color=[TEAL, BLUE],
        )
        st.subheader("Per-episode differences")
        st.dataframe(diff["episodes"], width="stretch", hide_index=True)


def render_rbc(run, runs=None):
    summary = run["summary"]
    episodes = run["episodes"]

    st.title("Rule-based control")
    st.caption(f"Campaign totals · {summary.get('split', 'Unknown split')} · {run['name']}")
    with st.expander("Source directory"):
        st.code(str(run["path"]))

    transitions = summary["transitions"]
    temperature_violations = summary["temperature_violation_steps"]
    temperature_rate = temperature_violations / transitions if transitions else 0.0
    metric_columns = st.columns(3) + st.columns(3)
    metric_columns[0].metric("Episodes", int(summary["episodes"]))
    metric_columns[1].metric("Transitions", int(transitions))
    metric_columns[2].metric("Total energy", f"{summary['energy_kwh']:,.2f} kWh")
    metric_columns[3].metric("Cumulative reward", f"{summary['reward']:,.2f}")
    metric_columns[4].metric("All-step thermal violation rate", f"{temperature_rate:.1%}")
    occupied_violation_steps = summary.get("occupied_temperature_violation_steps")
    occupied_steps = summary.get("occupied_steps")
    occupied_rate = (
        occupied_violation_steps / occupied_steps
        if occupied_violation_steps is not None and occupied_steps
        else None
    )
    metric_columns[5].metric(
        "Occupied thermal violation rate",
        f"{occupied_rate:.1%}" if occupied_rate is not None else "N/A",
    )

    severity_c_sum = summary.get("temperature_violation_c_sum")
    severity_deg_h = severity_c_sum * STEP_HOURS if severity_c_sum is not None else None
    action_changes = summary.get("action_changes")

    with st.expander("Violation counts, severity and HVAC activity"):
        violation_columns = st.columns(3) + st.columns(3)
    violation_columns[0].metric(
        "Temperature violations", int(summary["temperature_violation_steps"])
    )
    violation_columns[1].metric(
        "Occupied temperature violations",
        int(occupied_violation_steps) if occupied_violation_steps is not None else "N/A",
    )
    violation_columns[2].metric(
        "Thermal severity",
        f"{severity_deg_h:,.1f} °C·h" if severity_deg_h is not None else "N/A",
        help="All-step cumulative thermal deviation converted from 15-minute steps (0.25 h).",
    )
    violation_columns[3].metric(
        "CO2 violations", int(summary.get("co2_violation_steps", 0))
    )
    violation_columns[4].metric(
        "Humidity violations", int(summary.get("humidity_violation_steps", 0))
    )
    violation_columns[5].metric(
        "Action changes",
        f"{int(round(action_changes)):,}" if action_changes is not None else "N/A",
        help="Sum of absolute HVAC level changes across all transitions.",
    )

    overview_tab, compare_tab, episodes_tab, config_tab = st.tabs(
        ["Overview", "Compare with another run", "Episode details", "Configuration"]
    )

    with overview_tab:
        st.subheader("Total energy by episode")
        st.bar_chart({
            "Episode": [
                f"{index + 1} — {episode['control_start']}"
                for index, episode in enumerate(episodes)
            ],
            "Energy (kWh)": [episode["energy_kwh"] for episode in episodes],
        }, x="Episode", y="Energy (kWh)", color=TEAL)

        st.subheader("Total energy by equipment")
        energy_columns = ("heating_kwh", "cooling_dx_kwh", "ventilation_kwh")
        st.bar_chart({
            "Equipment": ["Heating", "DX cooling", "Ventilation"],
            "Energy (kWh)": [summary[key] for key in energy_columns],
            "Color": HVAC,
        }, x="Equipment", y="Energy (kWh)", color="Color")

        st.subheader("Total comfort violations")
        st.bar_chart({
            "Category": ["Temperature", "CO2", "Humidity"],
            "Steps": [
                summary["temperature_violation_steps"],
                summary.get("co2_violation_steps", 0),
                summary.get("humidity_violation_steps", 0),
            ],
        }, x="Category", y="Steps")

        st.subheader("Cumulative reward (unitless) by episode")
        st.bar_chart({
            "Episode": [
                f"{index + 1} — {episode['control_start']}"
                for index, episode in enumerate(episodes)
            ],
            "Reward": [episode["reward"] for episode in episodes],
        }, x="Episode", y="Reward", color=BLUE)

        st.subheader("Thermal violations by episode")
        violation_data = {
            "Episode": [
                f"{index + 1} — {episode['control_start']}"
                for index, episode in enumerate(episodes)
            ],
            "All-step violations": [
                episode["temperature_violation_steps"] for episode in episodes
            ],
        }
        if all(
            episode.get("occupied_temperature_violation_steps") is not None
            for episode in episodes
        ):
            violation_data["Occupied violations"] = [
                episode["occupied_temperature_violation_steps"] for episode in episodes
            ]
        st.bar_chart(violation_data, x="Episode", stack=False, y_label="Steps")

        if all(episode.get("action_changes") is not None for episode in episodes):
            st.subheader("Action changes by episode")
            st.bar_chart({
                "Episode": [
                    f"{index + 1} — {episode['control_start']}"
                    for index, episode in enumerate(episodes)
                ],
                "Action changes": [episode["action_changes"] for episode in episodes],
            }, x="Episode", y="Action changes")

    with compare_tab:
        _render_rbc_pair_comparison(run, runs or [run])

    with episodes_tab:
        st.dataframe(episodes, width="stretch", hide_index=True)
        st.download_button(
            "Download episode data",
            data=json.dumps(episodes, indent=2).encode("utf-8"),
            file_name=f"{run['name']}-episodes.json",
            mime="application/json",
        )

    with config_tab:
        st.json({
            "split": summary.get("split"),
            "gym_seed": summary.get("gym_seed"),
            "controller_config": summary.get("controller_config"),
            "model_sha256": summary.get("model_sha256"),
            "weather_sha256": summary.get("weather_sha256"),
            "episode_plan_config_sha256": summary.get("episode_plan_config_sha256"),
        })


def _render_comparison_traces(comparison):
    rows = comparison["rows"]
    scenarios = sorted({
        (row["scenario"], row["control_start"], row["occupancy_seed"])
        for row in rows
    })
    run_names = sorted({row["run"] for row in rows})

    scenario_labels = [
        f"Scenario {idx} — {start} (seed {seed})"
        for idx, start, seed in scenarios
    ]
    selected_label = st.selectbox(
        "Scenario",
        scenario_labels,
        key=f"trace-scenario-{comparison['name']}",
    )
    selected_scenario = scenarios[scenario_labels.index(selected_label)][0]

    traces, trace_errors = load_comparison_traces(
        str(comparison["path"]), selected_scenario, tuple(run_names)
    )
    for error in trace_errors:
        st.warning(f"Ignored trace: {error}")

    if not traces:
        st.info(
            "No weekly trace CSV files were found for this scenario "
            "in the campaign traces directory."
        )
        return

    styles = controller_styles(comparison["summary"])
    labels = {}
    colors = {}
    for row in rows:
        name = row["run"]
        label, colors[name] = styles[row["controller"]]
        if name not in labels:
            labels[name] = f"{label} · run {len(labels) + 1}"

    available_runs = list(traces.keys())
    selected_runs = st.multiselect(
        "Runs to plot",
        available_runs,
        default=available_runs,
        format_func=labels.get,
        key=f"trace-runs-{comparison['name']}-{selected_scenario}",
    )
    if not selected_runs:
        st.info("Select at least one run to display weekly trajectories.")
        return

    max_days = max(1, int(max(row["hour"] for row in next(iter(traces.values()))) // 24) + 1)
    if max_days > 1:
        day_range = st.slider(
            "Display day window",
            min_value=1,
            max_value=max_days,
            value=(1, max_days),
            key=f"trace-days-{comparison['name']}-{selected_scenario}",
        )
    else:
        day_range = (1, 1)

    series = build_trace_series(
        {name: traces[name] for name in selected_runs},
        day_range=day_range,
    )
    if series is None:
        st.warning("Selected traces do not share identical step indices or contain no points in this window.")
        return

    st.subheader("Indoor temperature vs. comfort bounds and outdoor temperature (°C)")
    temperature = series["temperature"]
    for name in selected_runs:
        temperature[labels[name]] = temperature.pop(f"{name} (°C)")
    st.line_chart(temperature, x="Hour", y=list(temperature)[1:],
                  color=["#A59A72", "#CB8535", "#8796AA", *[colors[n] for n in selected_runs]])

    st.subheader("Indoor CO2 concentration (ppm)")
    co2 = series["co2"]
    for name in selected_runs:
        co2[labels[name]] = co2.pop(f"{name} (ppm)")
    st.line_chart(co2, x="Hour", y=list(co2)[1:], color=[colors[n] for n in selected_runs])

    action_run = st.selectbox(
        "Run for HVAC command & occupancy profile",
        selected_runs,
        format_func=labels.get,
        key=f"trace-action-run-{comparison['name']}-{selected_scenario}",
    )
    st.subheader(f"HVAC levels and occupancy — {labels[action_run]}")
    actions = series["actions_by_run"][action_run]
    st.line_chart(actions, x="Hour", y=list(actions)[1:], color=[*HVAC, PURPLE])


METRIC_LABELS = dict(zip(COMPARISON_METRICS, (
    "Reward (unitless)", "Energy (kWh)", "Heating (kWh)", "DX cooling (kWh)",
    "Ventilation (kWh)", "Occupied thermal violations (%)", "Occupied severity (°C·h)",
    "Thermal violations (steps)", "CO₂ violations (steps)", "Humidity violations (steps)",
    "Action changes (levels)", "Switches (count)", "Peak power (kW)",
), strict=True))
TEAL, BLUE, PURPLE = "#087F78", "#315BCC", "#8444AE"
HVAC = ["#D05B29", "#2870C8", TEAL]


def controller_styles(summary):
    styles = {}
    counts = {}
    palettes = {"RBC": [TEAL], "PPO": [BLUE, "#5689DE"]}
    for row in summary:
        name = row["controller"]
        family = name.split("_")[0].upper()
        counts[family] = index = counts.get(family, 0) + 1
        colors = palettes.get(family, ["#66778B"])
        label = family if index == 1 else f"{family} {index}"
        styles[name] = (label, colors[(index - 1) % len(colors)])
    return styles


def campaign_label(name):
    return re.sub(r"-[a-f0-9]{7}(?=-|$)", "", name).replace("-", " ").capitalize().replace("Rbc ", "RBC ")


def performance_overview(summary, styles):
    baseline = next((row for row in summary if row["controller"].lower() == "rbc"), None)
    metrics = ("energy_kwh", "occupied_violation_pct", "co2_violation_steps", "reward")
    if baseline:
        st.caption("Changes show controller minus RBC. Thermal rate changes use percentage points (pp).")
    for row in summary:
        label, color = styles[row["controller"]]
        st.html(f'<div style="border-left:5px solid {color};padding-left:10px">'
                f'<strong>{escape(label)}</strong> &nbsp; · &nbsp; Runs {row["runs"]} &nbsp; · &nbsp; Episodes {row["episodes"]}</div>')
        for col, key in zip(st.columns(4), metrics):
            delta = None
            if baseline and row is not baseline:
                suffix = " pp" if key == "occupied_violation_pct" else ""
                delta = f"{row[key] - baseline[key]:+,.2f}{suffix}"
            col.metric(METRIC_LABELS[key], f"{row[key]:,.2f}", delta,
                       delta_color="normal" if key == "reward" else "inverse")


def comparison_chart(rows, styles, metric, vertical=None):
    labels, colors = zip(*styles.values())
    data = [{"Controller": styles[row["controller"]][0], **row} for row in rows]

    def axis(key):
        return {"field": key, "type": "quantitative", "title": METRIC_LABELS[key],
                "scale": {"zero": True}}

    st.vega_lite_chart(data, {
        "height": 300 if vertical else max(185, 68 * len(rows)),
        "mark": {"type": "point" if vertical else "bar", "filled": True,
                 "size": 115 if vertical else 20, "tooltip": {"content": "encoding"}},
        "encoding": {
            "x": axis(metric),
            "y": axis(vertical) if vertical else {
                "field": "Controller", "type": "nominal", "sort": list(labels), "title": None},
            "color": {"field": "Controller", "type": "nominal",
                      "scale": {"domain": list(labels), "range": list(colors)},
                      "legend": {"orient": "top"} if vertical else None},
        },
    }, width="stretch")


def render_comparison(comparison):
    summary = comparison["summary"]
    rows = comparison["rows"]
    styles = controller_styles(summary)
    meta = comparison["meta"] or {}
    period = "week" if all(row["transitions"] == 672 for row in rows) else "episode"
    st.title(campaign_label(comparison["name"]))
    st.caption(
        f"{meta.get('split', 'Unknown split')} · {meta.get('season', 'Unknown season')} · "
        f"{len({_scenario_key(row) for row in rows})} aligned scenarios · Means per {period}"
    )
    if not any(row["controller"].lower() == "rbc" for row in summary):
        st.caption("No RBC baseline is available for this campaign.")
    with st.expander("Campaign and controller IDs"):
        st.code(comparison["name"] if is_sac(comparison["path"].name)
                else str(comparison["path"]))
        for name, (label, _) in styles.items():
            st.text(f"{label}  —  {name}")

    overview, compare, traces, details = st.tabs([
        "Overview", "Controller Comparison", "Weekly Simulation", "Detailed Results",
    ])
    with overview:
        performance_overview(summary, styles)
    with compare:
        selected = st.multiselect("Controllers", list(styles), default=list(styles),
                                  format_func=lambda name: styles[name][0])
        metric = st.selectbox("Mean per " + period, COMPARISON_METRICS,
                              format_func=METRIC_LABELS.get)
        if selected:
            comparison_chart([row for row in summary if row["controller"] in selected],
                             styles, metric)
        else:
            st.info("Select a controller to display results.")
        st.subheader("Trade-off by run")
        axis_cols = st.columns(2)
        x_metric = axis_cols[0].selectbox("X axis", PARETO_X_METRICS, format_func=METRIC_LABELS.get)
        y_metric = axis_cols[1].selectbox("Y axis", PARETO_Y_METRICS, format_func=METRIC_LABELS.get)
        points = [point for point in pareto_points(rows, x_metric, y_metric)
                  if point["controller"] in selected]
        st.caption("Each point represents one run averaged over aligned scenarios. "
                   "Lower energy and fewer violations are preferable. Higher reward is better.")
        if points:
            comparison_chart(points, styles, x_metric, y_metric)
            st.dataframe(points, width="stretch", hide_index=True)
    with traces:
        _render_comparison_traces(comparison)
    with details:
        overview_tab, episodes_tab, stats_tab, config_tab = st.tabs([
            "Controller summary", "Episode details", "Paired statistics", "Configuration",
        ])
        with overview_tab:
            st.caption("Mean and sample standard deviation (std) across evaluated episodes per controller.")
            st.dataframe(summary, width="stretch", hide_index=True)
            st.download_button(
                "Download controller summary CSV",
                data=_to_csv(summary).encode("utf-8"),
                file_name=f"{comparison['name']}-summary.csv",
                mime="text/csv",
            )
        with episodes_tab:
            st.dataframe(comparison["rows"], width="stretch", hide_index=True)
            st.download_button(
                "Download episode details CSV",
                data=_to_csv(comparison["rows"]).encode("utf-8"),
                file_name=f"{comparison['name']}-episodes.csv",
                mime="text/csv",
            )
        with stats_tab:
            if comparison["stats"]:
                st.dataframe(comparison["stats"], width="stretch", hide_index=True)
                st.download_button(
                    "Download paired statistics CSV",
                    data=_to_csv(comparison["stats"]).encode("utf-8"),
                    file_name=f"{comparison['name']}-stats.csv",
                    mime="text/csv",
                )
            else:
                st.info("No paired statistics are available for this comparison.")
        with config_tab:
            st.json(meta)


def main():
    st.set_page_config(page_title="EcoBuilding — RBC / PPO", layout="wide")
    st.html("""
    <style>
    .stMainBlockContainer {padding-top: 4rem; max-width: 1540px}
    [data-testid="stMetric"] {
        border: 1px solid #879bb64d; border-top: 4px solid #087f78;
        background: #539fa00a; border-radius: 12px; padding: 14px 18px;
        font-variant-numeric: tabular-nums;
    }
    [data-testid="stMetricValue"] {font-size: clamp(1.35rem, 2vw, 2rem)}
    [data-testid="stMetricValue"] > div {white-space: normal; overflow-wrap: anywhere}
    [data-testid="stTabs"] button p {font-weight: 600; font-size: 1rem}
    [role="tab"][aria-selected="true"] {color: #108d84}
    [data-baseweb="tab-highlight"], [data-baseweb="tag"] {background: #087f78}
    [data-testid="stSidebar"] h2 {color: #108d84}
    </style>
    """)
    st.sidebar.header("EcoBuilding")
    st.sidebar.caption("BUILDING CONTROL  /  AI50")
    view = st.sidebar.radio("Workspace", ["RBC evaluations", "Controller comparisons"])
    st.sidebar.divider()
    results_dir_text = st.sidebar.text_input(
        "Results directory",
        value=str(DEFAULT_RESULTS_DIR),
        help="The directory must contain RBC runs and controller comparison folders.",
    )
    results_dir = parse_results_dir(results_dir_text)
    if results_dir is None:
        st.error("Enter a valid results directory.")
        st.stop()

    if st.sidebar.button("Refresh results"):
        st.cache_data.clear()
        st.rerun()

    runs, errors = load_runs(results_dir)
    comparisons, comparison_errors = load_comparisons(results_dir)
    ignored = errors + comparison_errors
    if ignored:
        with st.sidebar.expander(f"Ignored results ({len(ignored)})"):
            for error in ignored:
                st.warning(error)

    if not results_dir.is_dir():
        st.info("No results directory found. Run a documented evaluation from docs/rbc.md.")
        st.stop()
    if not runs and not comparisons:
        st.info("No RBC evaluation or controller comparison was found in this directory.")
        st.stop()

    st.sidebar.caption(f"RBC evaluations · {len(runs)}   /   Comparisons · {len(comparisons)}")
    duplicates = identical_result_groups(runs)
    for names in duplicates:
        st.info("Identical results: " + ", ".join(names))

    if view == "RBC evaluations":
        if not runs:
            st.info("No SeasonalRBC evaluation was found in this directory.")
            return
        selected = st.sidebar.selectbox("RBC evaluation", runs,
                                        format_func=lambda item: campaign_label(item["name"]))
        render_rbc(selected, runs)
    elif comparisons:
        def season(item):
            return str((item["meta"] or {}).get("season") or "Unknown")

        seasons = sorted({season(item) for item in comparisons})
        chosen = st.sidebar.selectbox("Season", ["Any season", *seasons])
        options = [item for item in comparisons if chosen == "Any season" or season(item) == chosen]
        selected = st.sidebar.selectbox("Campaign", options,
                                        format_func=lambda item: campaign_label(item["name"]))
        render_comparison(selected)
    else:
        st.info("No controller comparison was found in this directory.")
    st.sidebar.caption("Read-only · Completed simulations")


if __name__ == "__main__":
    main()
