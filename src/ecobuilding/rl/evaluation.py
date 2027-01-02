"""Episode metrics shared by RBC and RL evaluations, and paired statistics.

The totals keep the keys of scripts/run_rbc_evaluation.py so that the lot 3 results stay comparable,
and add occupied-only comfort metrics, switches and peak power.
"""

import numpy as np

from .diagnostics import OSCILLATION_METRICS, OscillationTracker, trace_row

KWH = 3_600_000.0
BASE_METRICS = ("reward", "energy_kwh", "heating_kwh", "cooling_dx_kwh", "ventilation_kwh",
                "heating_thermal_kwh", "cooling_thermal_kwh",
                "occupied_violation_pct", "occupied_degree_hours", "temperature_violation_steps",
                "co2_violation_steps", "humidity_violation_steps", "action_changes", "switches", "peak_kw")
METRICS = BASE_METRICS + OSCILLATION_METRICS
HIGHER_IS_BETTER = {"reward"}


def _outside(value, bounds):
    low, high = bounds
    return max(0.0, low - value, value - high)


class EpisodeTotals:
    """Accumulate one episode from the EcoBuildingEnv step info (MDP reward mode)."""

    def __init__(self, initial_temperature_c=None):
        self._initial_temperature_c = initial_temperature_c
        self.reset()

    def reset(self, initial_temperature_c=None):
        if initial_temperature_c is not None:
            self._initial_temperature_c = initial_temperature_c
        self.t = dict(transitions=0, reward=0.0, energy_j=0.0, heating_j=0.0, cooling_dx_j=0.0, ventilation_j=0.0,
                      heating_thermal_j=0.0, cooling_thermal_j=0.0,
                      heating_thermal_measured_steps=0, cooling_thermal_measured_steps=0,
                      occupied_steps=0, temperature_violation_steps=0, temperature_violation_c_sum=0.0,
                      occupied_violation_steps=0, occupied_degree_hours=0.0, co2_violation_steps=0,
                      humidity_violation_steps=0, action_changes=0.0, switches=0, peak_kw=0.0)
        self._previous = None
        self.oscillations = OscillationTracker(self._initial_temperature_c)

    def add(self, info, reward, command):
        t, physical = self.t, info["physical"]
        command = tuple(command)
        analysis = self.oscillations.add(info, reward, command)
        energy, means = physical["energy"], physical["diagnostics"]["substep_means"]
        constraints = info["reward"]["constraints"]
        occupied = bool(constraints["occupied"])
        temperature = physical["indoor"]["indoor_c"]
        deviation = _outside(temperature, constraints["temperature_c"])
        t["transitions"] += 1
        t["reward"] += float(reward)
        for key in ("total_j", "heating_j", "cooling_dx_j", "ventilation_j"):
            t["energy_j" if key == "total_j" else key] += energy[key]
        for name in ("heating", "cooling"):
            measured_j = getattr(analysis.activity, f"{name}_thermal_j")
            if measured_j is not None:
                t[f"{name}_thermal_j"] += measured_j
                t[f"{name}_thermal_measured_steps"] += 1
        t["peak_kw"] = max(t["peak_kw"], energy["total_j"] / 900.0 / 1000.0)
        t["occupied_steps"] += int(occupied)
        t["temperature_violation_steps"] += int(deviation > 0)          # as in run_rbc_evaluation.py
        t["temperature_violation_c_sum"] += deviation
        if occupied:
            t["occupied_violation_steps"] += int(deviation > 0)
            t["occupied_degree_hours"] += deviation * 0.25
            t["co2_violation_steps"] += int(means["co2_ppm"] > constraints["co2_max_ppm"])
            t["humidity_violation_steps"] += int(_outside(means["indoor_rh_pct"], constraints["relative_humidity_pct"]) > 0)
        if self._previous is not None:
            t["action_changes"] += sum(abs(a - b) for a, b in zip(command, self._previous))
            t["switches"] += int(command != self._previous)
        self._previous = command
        return analysis

    def summary(self):
        t = dict(self.t)
        for key in ("energy", "heating", "cooling_dx", "ventilation"):
            t[f"{key}_kwh"] = t.pop(f"{key}_j") / KWH
        for key in ("heating_thermal", "cooling_thermal"):
            t[f"{key}_kwh"] = t[f"{key}_j"] / KWH
        t["occupied_violation_pct"] = 100.0 * t["occupied_violation_steps"] / max(t["occupied_steps"], 1)
        t.update(self.oscillations.summary())
        return t


def run_episode(env, controller, scenario, gym_seed, *, trace=False, agent_seed=None):
    """Run one manifest scenario. `controller` has reset() and act(observation, info) -> raw triple."""
    observation, info = env.reset(seed=gym_seed, options=scenario.reset_options())
    controller.reset()
    totals, rows = EpisodeTotals(initial_temperature_c=float(observation[0])), []
    if agent_seed is None:
        cfg = getattr(controller, "cfg", None)
        try:
            agent_seed = cfg["algo"]["seed"] if cfg is not None else None
        except (KeyError, TypeError):
            agent_seed = None
    done = False
    while not done:
        command = tuple(controller.act(observation, info))
        observation, reward, terminated, truncated, info = env.step(command)
        analysis = totals.add(info, reward, command)
        if trace:
            row = trace_row(analysis, info, reward, step=len(rows))
            row.update(scenario=scenario.date.strftime("%m-%d"),
                       occupancy_seed=scenario.occupancy_seed, agent_seed=agent_seed,
                       gym_seed=gym_seed)
            rows.append(row)
        done = terminated or truncated
    summary = totals.summary()
    summary.update(control_start=scenario.date.strftime("%m-%d"), occupancy_seed=scenario.occupancy_seed)
    return summary, rows


def _ranks(values):
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values))
    sorted_values = values[order]
    i = 0
    while i < len(values):
        j = i
        while j + 1 < len(values) and sorted_values[j + 1] == sorted_values[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def wilcoxon_signed_rank(x, y):
    """Exact two-sided paired Wilcoxon signed-rank p-value (zero differences dropped, ties averaged).
    Exact enumeration of the 2^n sign patterns via dynamic programming; fine for n <= 60."""
    diff = np.asarray(x, dtype=float) - np.asarray(y, dtype=float)
    diff = diff[np.abs(diff) > 1e-12]
    n = len(diff)
    if n == 0:
        return 1.0
    doubled = np.rint(2 * _ranks(np.abs(diff))).astype(int)      # integer scale handles half ranks
    w_plus = int(doubled[diff > 0].sum())
    counts = np.zeros(doubled.sum() + 1)
    counts[0] = 1.0
    for r in doubled:
        counts[r:] += counts[:-r].copy()
    probs = counts / counts.sum()
    low, high = probs[:w_plus + 1].sum(), probs[w_plus:].sum()
    return float(min(1.0, 2 * min(low, high)))


def paired_comparison(rows, reference, key="controller"):
    """For each controller and metric: means, mean difference and Wilcoxon p-value against `reference`,
    paired by scenario (control_start, occupancy_seed). Agent seeds are averaged per scenario first."""
    import pandas as pd
    df = pd.DataFrame(rows)
    per_scenario = df.groupby([key, "control_start", "occupancy_seed"])[list(METRICS)].mean()
    if reference not in per_scenario.index.get_level_values(0):
        return pd.DataFrame()
    ref = per_scenario.loc[reference]
    out = []
    for group in per_scenario.index.get_level_values(0).unique():
        if group == reference:
            continue
        cur = per_scenario.loc[group]
        common = cur.index.intersection(ref.index)
        for metric in METRICS:
            a, b = cur.loc[common, metric].to_numpy(), ref.loc[common, metric].to_numpy()
            diff = float(np.mean(a - b))
            better = diff > 0 if metric in HIGHER_IS_BETTER else diff < 0
            out.append(dict(controller=group, reference=reference, metric=metric, n_scenarios=len(common),
                            mean=float(np.mean(a)), mean_reference=float(np.mean(b)), mean_difference=diff,
                            p_wilcoxon=wilcoxon_signed_rank(a, b), better=bool(better and diff != 0)))
    return pd.DataFrame(out)


__all__ = ["BASE_METRICS", "EpisodeTotals", "METRICS", "OSCILLATION_METRICS",
           "paired_comparison", "run_episode", "wilcoxon_signed_rank"]
