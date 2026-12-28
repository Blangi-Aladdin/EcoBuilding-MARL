"""Local dashboard for completed seasonal RBC evaluations."""

import csv
import json
from hashlib import sha256
from math import isfinite
from pathlib import Path

import streamlit as st


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RESULTS_DIR = ROOT / "simulation-outputs/sinergym-runs"
REQUIRED_SUMMARY_NUMBERS = (
    "energy_kwh", "reward", "heating_kwh", "cooling_dx_kwh",
    "ventilation_kwh", "transitions", "occupied_steps",
    "temperature_violation_steps",
)
OPTIONAL_SUMMARY_NUMBERS = (
    "occupied_temperature_violation_steps",
    "co2_violation_steps",
    "humidity_violation_steps",
)
NONNEGATIVE_SUMMARY_NUMBERS = (
    "energy_kwh", "heating_kwh", "cooling_dx_kwh", "ventilation_kwh",
    "transitions", "occupied_steps", "temperature_violation_steps",
    "occupied_temperature_violation_steps", "co2_violation_steps",
    "humidity_violation_steps",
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
            item[metric] = sum(row[metric] for row in controller_rows) / len(controller_rows)
        summary.append(item)
    return summary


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
    return comparisons, errors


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


def render_rbc(run):
    summary = run["summary"]
    episodes = run["episodes"]

    st.subheader(run["name"])
    st.caption(f"Source: {run['path']}")

    transitions = summary["transitions"]
    temperature_violations = summary["temperature_violation_steps"]
    temperature_rate = temperature_violations / transitions if transitions else 0.0
    metric_columns = st.columns(6)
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

    violation_columns = st.columns(4)
    violation_columns[0].metric(
        "Temperature violations", int(summary["temperature_violation_steps"])
    )
    violation_columns[1].metric(
        "CO2 violations", int(summary.get("co2_violation_steps", 0))
    )
    violation_columns[2].metric(
        "Humidity violations", int(summary.get("humidity_violation_steps", 0))
    )
    violation_columns[3].metric(
        "Occupied temperature violations",
        int(occupied_violation_steps) if occupied_violation_steps is not None else "N/A",
    )

    overview_tab, episodes_tab, config_tab = st.tabs(
        ["Overview", "Episode details", "Configuration"]
    )

    with overview_tab:
        st.subheader("Energy by episode")
        st.bar_chart({
            "Episode": [
                f"{index + 1} — {episode['control_start']}"
                for index, episode in enumerate(episodes)
            ],
            "Energy (kWh)": [episode["energy_kwh"] for episode in episodes],
        }, x="Episode", y="Energy (kWh)")

        st.subheader("Energy by category")
        energy_columns = ("heating_kwh", "cooling_dx_kwh", "ventilation_kwh")
        st.bar_chart({
            "Category": ["Heating", "DX cooling", "Ventilation"],
            "Energy (kWh)": [summary[key] for key in energy_columns],
        }, x="Category", y="Energy (kWh)")

        st.subheader("Comfort violations")
        st.bar_chart({
            "Category": ["Temperature", "CO2", "Humidity"],
            "Steps": [
                summary["temperature_violation_steps"],
                summary.get("co2_violation_steps", 0),
                summary.get("humidity_violation_steps", 0),
            ],
        }, x="Category", y="Steps")

        st.subheader("Reward by episode")
        st.bar_chart({
            "Episode": [
                f"{index + 1} — {episode['control_start']}"
                for index, episode in enumerate(episodes)
            ],
            "Reward": [episode["reward"] for episode in episodes],
        }, x="Episode", y="Reward")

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
        st.bar_chart(violation_data, x="Episode")

    with episodes_tab:
        st.dataframe(episodes, use_container_width=True, hide_index=True)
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


def render_comparison(comparison):
    st.subheader(comparison["name"])
    st.caption(f"Source: {comparison['path']}")
    meta = comparison["meta"]
    if meta:
        st.caption(
            f"{meta.get('split', 'unknown')} / {meta.get('season', 'unknown')} "
            f"/ {len(meta.get('scenarios', []))} scenarios"
        )

    summary = comparison["summary"]
    metric = st.selectbox(
        "Metric",
        COMPARISON_METRICS,
        index=COMPARISON_METRICS.index("reward"),
        key=f"metric-{comparison['name']}",
    )
    st.bar_chart(
        {
            "Controller": [row["controller"] for row in summary],
            metric: [row[metric] for row in summary],
        },
        x="Controller",
        y=metric,
    )

    overview_tab, episodes_tab, stats_tab, config_tab = st.tabs(
        ["Controller summary", "Episode details", "Paired statistics", "Configuration"]
    )
    with overview_tab:
        st.dataframe(summary, use_container_width=True, hide_index=True)
    with episodes_tab:
        st.dataframe(comparison["rows"], use_container_width=True, hide_index=True)
    with stats_tab:
        if comparison["stats"]:
            st.dataframe(comparison["stats"], use_container_width=True, hide_index=True)
        else:
            st.info("No paired statistics are available for this comparison.")
    with config_tab:
        st.json(meta)


def main():
    st.set_page_config(page_title="EcoBuilding — RBC / RL", layout="wide")
    st.title("EcoBuilding controller dashboard")
    st.caption("Read-only view of completed evaluations. No simulations are launched.")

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
    for error in [*errors, *comparison_errors]:
        st.warning(f"Ignored result: {error}")

    if not results_dir.is_dir():
        st.info("No results directory found. Run a documented evaluation from docs/rbc.md.")
        st.stop()
    if not runs and not comparisons:
        st.info("No RBC evaluation or controller comparison was found in this directory.")
        st.stop()

    st.sidebar.caption(f"{len(runs)} RBC evaluation(s) found")
    st.sidebar.caption(f"{len(comparisons)} comparison(s) found")
    duplicates = identical_result_groups(runs)
    for names in duplicates:
        st.info("Identical results: " + ", ".join(names))

    rbc_tab, comparison_tab = st.tabs(["RBC evaluations", "Controller comparisons"])
    with rbc_tab:
        if not runs:
            st.info("No SeasonalRBC evaluation was found in this directory.")
        else:
            selected_name = st.sidebar.selectbox("RBC evaluation", [run["name"] for run in runs])
            run = next(item for item in runs if item["name"] == selected_name)
            render_rbc(run)

    with comparison_tab:
        if not comparisons:
            st.info("No controller comparison was found in this directory.")
        else:
            selected_name = st.sidebar.selectbox(
                "Controller comparison", [item["name"] for item in comparisons]
            )
            comparison = next(item for item in comparisons if item["name"] == selected_name)
            render_comparison(comparison)


if __name__ == "__main__":
    main()
