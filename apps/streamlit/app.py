"""Local dashboard for completed seasonal RBC evaluations."""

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


def main():
    st.set_page_config(page_title="EcoBuilding — RBC", layout="wide")
    st.title("EcoBuilding RBC dashboard")
    st.caption("Read-only view of completed evaluations. No simulations are launched.")

    results_dir_text = st.sidebar.text_input(
        "Results directory",
        value=str(DEFAULT_RESULTS_DIR),
        help="The directory must contain one subdirectory per RBC evaluation.",
    )
    results_dir = parse_results_dir(results_dir_text)
    if results_dir is None:
        st.error("Enter a valid results directory.")
        st.stop()

    if st.sidebar.button("Refresh results"):
        st.cache_data.clear()
        st.rerun()

    runs, errors = load_runs(results_dir)

    for error in errors:
        st.warning(f"Ignored result: {error}")

    if not results_dir.is_dir():
        st.info("No results directory found. Run a documented RBC evaluation from docs/rbc.md.")
        st.stop()
    if not runs:
        st.info("No SeasonalRBC evaluation was found in this directory.")
        st.stop()

    st.sidebar.caption(f"{len(runs)} evaluation(s) found")
    duplicates = identical_result_groups(runs)
    for names in duplicates:
        st.info("Identical results: " + ", ".join(names))

    selected_name = st.sidebar.selectbox("Evaluation", [run["name"] for run in runs])
    run = next(item for item in runs if item["name"] == selected_name)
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


if __name__ == "__main__":
    main()
