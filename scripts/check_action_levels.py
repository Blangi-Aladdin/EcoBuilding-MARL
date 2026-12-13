"""Check the four Heating/Cooling levels (0, 25, 50, 100 %) on the real EnergyPlus model.

Runs one control week per constant level, with the fine-level environment, and prints the
energy of each post, the mean indoor temperature and the number of steps with the DX running.
Expected: heating energy and indoor temperature grow with the heating level in winter;
DX energy grows and temperature falls with the cooling level in summer; no severe EnergyPlus error.

    python scripts/check_action_levels.py --output simulation-outputs/sinergym-runs/levels-check
"""

import argparse
import json
from datetime import date
from pathlib import Path

from ecobuilding.episodes import EpisodeScenario
from ecobuilding.sinergym_adapter import EcoBuildingEnv

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "models/office_1zone.epJSON"
EPW = ROOT / "models/weather/FRA_BF_Belfort.Fontaine.072960_TMYx.2011-2025.epw"
# Qualified scale: 0.5 = 25 %, 1 = 50 %, 2 = 100 % (heating power fraction = level / 2).
CASES = {
    "winter heating": (date(2006, 1, 30), [(h, 0, 0) for h in (0, 0.5, 1, 2)]),
    "summer cooling": (date(2006, 8, 6), [(0, c, 0) for c in (0, 0.5, 1, 2)]),   # hottest EPW week
}


def run(output, scenario, action):
    env = EcoBuildingEnv(MODEL, EPW, output, scenario.episode, fine_levels=True)
    totals = dict(heating_kwh=0.0, cooling_dx_kwh=0.0, ventilation_kwh=0.0, temp_sum=0.0, steps=0,
                  dx_steps=0, reward=0.0)
    try:
        obs, info = env.reset(seed=0, options=scenario.reset_options())
        done = False
        while not done:
            obs, reward, terminated, truncated, info = env.step(action)
            physical = info["physical"]
            energy, equipment = physical["energy"], physical["equipment"]
            totals["heating_kwh"] += energy["heating_kwh"]
            totals["cooling_dx_kwh"] += energy["cooling_dx_kwh"]
            totals["ventilation_kwh"] += energy["ventilation_kwh"]
            totals["temp_sum"] += physical["diagnostics"]["substep_means"]["indoor_c"]
            totals["reward"] += reward
            totals["steps"] += 1
            totals["dx_steps"] += int(equipment["dx_active"])
            done = terminated or truncated
    finally:
        env.close()
    errors = sorted(output.glob("*/output/eplusout.err"))
    severe = sum(path.read_text(errors="replace").count("** Severe") for path in errors)
    return dict(action=list(action), mean_indoor_c=totals["temp_sum"] / totals["steps"],
                heating_kwh=totals["heating_kwh"], cooling_dx_kwh=totals["cooling_dx_kwh"],
                ventilation_kwh=totals["ventilation_kwh"], dx_active_steps=totals["dx_steps"],
                reward=totals["reward"], severe_errors=severe)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, required=True, help="new directory for the EnergyPlus outputs")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error("Output directory must be new")
    output.mkdir(parents=True)
    report = {}
    for name, (start, actions) in CASES.items():
        scenario = EpisodeScenario(start, occupancy_seed=0)
        rows = []
        for index, action in enumerate(actions):
            rows.append(run(output / f"{name.replace(' ', '-')}-{index}", scenario, action))
            r = rows[-1]
            print(f"{name:15s} action {str(r['action']):12s} indoor {r['mean_indoor_c']:6.2f} degC  "
                  f"heating {r['heating_kwh']:6.2f} kWh  DX {r['cooling_dx_kwh']:6.2f} kWh  "
                  f"DX active {r['dx_active_steps']:3d}/672  severe errors {r['severe_errors']}")
        report[name] = rows
    (output / "levels.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"wrote {output / 'levels.json'}")


if __name__ == "__main__":
    main()
