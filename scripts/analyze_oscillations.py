"""Aggregate thermal-oscillation metrics from evaluate_controllers.py traces."""

import argparse
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "simulation-outputs/sinergym-runs/rl/results"


def analyze(trace):
    heating = trace["heating"] > 0
    cooling = trace["cooling"] > 0
    mode = heating.astype(int) - cooling.astype(int)
    previous = mode.shift(fill_value=0)
    reversal = mode * previous == -1
    run = longest = 0
    for value in reversal:
        run = run + 1 if value else 0
        longest = max(longest, run)

    occupied = trace["occupants"] > 0
    outside = ((trace["indoor_c"] < trace["low_c"])
               | (trace["indoor_c"] > trace["high_c"]))
    effective_cooling = ((trace["cooling_thermal_kwh"] > 1e-6)
                         if "cooling_thermal_kwh" in trace
                         else (trace["cooling_dx_kwh"] > 1e-6))
    effective_heating = ((trace["heating_thermal_kwh"] > 1e-6)
                         if "heating_thermal_kwh" in trace
                         else (trace["heating_kwh"] > 1e-6))

    return {
        "direct_thermal_reversals": int(reversal.sum()),
        "longest_alternating_run": longest,
        "cooling_requests": int(cooling.sum()),
        "unoccupied_cooling_requests": int((cooling & ~occupied).sum()),
        "ineffective_cooling_requests": int((cooling & ~effective_cooling).sum()),
        "effective_cooling_steps": int((cooling & effective_cooling).sum()),
        "effective_cooling_after_heating": int((cooling & effective_cooling
                                               & previous.eq(1)).sum()),
        "effective_heating_steps": int((heating & effective_heating).sum()),
        "hvac_command_changes": int((trace[["heating", "cooling", "ventilation"]]
                                     != trace[["heating", "cooling", "ventilation"]].shift())
                                    .any(axis=1).iloc[1:].sum()),
        "occupied_temperature_jump_c": float(
            trace["indoor_c"].diff().abs().where(occupied).dropna().mean()
        ) if occupied.any() else 0.0,
        "occupied_violation_pct": 100.0 * outside[occupied].mean()
        if occupied.any() else 0.0,
        "occupied_co2_over_1000_steps": int((occupied
                                             & (trace["co2_ppm"] > 1000)).sum()),
        "heating_kwh": float(trace["heating_kwh"].sum()),
        "cooling_dx_kwh": float(trace["cooling_dx_kwh"].sum()),
        "ventilation_kwh": float(trace["ventilation_kwh"].sum()),
        "total_kwh": float(sum(trace[name].sum()
                               for name in ("heating_kwh", "cooling_dx_kwh",
                                            "ventilation_kwh"))),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True,
                        help="name used by evaluate_controllers.py --name")
    args = parser.parse_args()
    folder = RESULTS / args.results
    traces = sorted((folder / "traces").glob("*__*.csv"))
    if not traces:
        parser.error(f"No trace found in {folder / 'traces'}")

    rows = []
    for path in traces:
        controller, scenario = path.stem.rsplit("__", 1)
        rows.append({"controller": controller, "scenario": scenario,
                     **analyze(pd.read_csv(path))})
    weeks = pd.DataFrame(rows)
    output = folder / "oscillations.csv"
    weeks.to_csv(output, index=False)
    means = weeks.drop(columns="scenario").groupby("controller").mean(numeric_only=True).T.round(3)
    print(means.to_string())
    print(f"\nwrote {output}")


if __name__ == "__main__":
    main()
