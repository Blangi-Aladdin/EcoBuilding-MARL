"""Measure command oscillations from the traces of scripts/evaluate_controllers.py (issue 14).

Separates what the agent requests from what the equipment really does (DX electricity).
Example:
    python scripts/analyze_oscillations.py --results osc
"""

import argparse
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "simulation-outputs/sinergym-runs/rl/results"
DX_THRESHOLD_KWH = 1e-6      # below this electricity use, a cooling request has no refrigeration effect


def analyze(trace):
    """Oscillation metrics of one weekly trace (one row per 15-minute decision)."""
    heat, cool = trace["heating"] > 0, trace["cooling"] > 0
    # +1 heating, -1 cooling, 0 off (or both, which the controllers never request)
    mode = heat.astype(int) - cool.astype(int)
    previous = mode.shift(fill_value=0)
    alternation = mode * previous == -1

    longest = current = 0
    for value in alternation:
        current = current + 1 if value else 0
        longest = max(longest, current)

    effective = trace["cooling_dx_kwh"] > DX_THRESHOLD_KWH
    occupied = trace["occupants"] > 0
    outside = (trace["indoor_c"] < trace["low_c"]) | (trace["indoor_c"] > trace["high_c"])
    both_occupied = occupied & occupied.shift(fill_value=False)
    commands = trace[["heating", "cooling", "ventilation"]]
    return {
        "heat_cool_alternations": int(alternation.sum()),
        "longest_alternation_run": longest,
        "cooling_requests": int(cool.sum()),
        "cooling_requests_unoccupied": int((cool & ~occupied).sum()),
        "cooling_without_effect": int((cool & ~effective).sum()),
        "effective_cooling_steps": int((cool & effective).sum()),
        "effective_cooling_after_heating": int((cool & effective & (previous == 1)).sum()),
        "switches": int((commands != commands.shift()).any(axis=1).iloc[1:].sum()),
        "occupied_temperature_jump_c": trace["indoor_c"].diff().abs()[both_occupied].mean(),
        "occupied_violation_pct": 100 * outside[occupied].mean(),
        "occupied_co2_over_1000_steps": int((occupied & (trace["co2_ppm"] > 1000)).sum()),
        "energy_kwh": trace[["heating_kwh", "cooling_dx_kwh", "ventilation_kwh"]].to_numpy().sum(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", required=True, help="name given to evaluate_controllers.py --name")
    args = parser.parse_args()
    folder = RESULTS / args.results
    files = sorted((folder / "traces").glob("*__*.csv"))
    if not files:
        parser.error(f"No trace found in {folder / 'traces'}")

    rows = []
    for path in files:
        controller, scenario = path.stem.rsplit("__", 1)
        rows.append({"controller": controller, "scenario": scenario, **analyze(pd.read_csv(path))})
    weeks = pd.DataFrame(rows)
    output = folder / "oscillations.csv"
    weeks.to_csv(output, index=False)

    means = weeks.drop(columns="scenario").groupby("controller").mean().T.round(1)
    print(f"Mean per week over {weeks['scenario'].nunique()} week(s):\n")
    print(means.to_string())
    print(f"\nwrote {output}")


if __name__ == "__main__":
    main()