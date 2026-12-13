"""Episode metrics shared by RBC and RL evaluations, and paired statistics.

The totals keep the keys of scripts/run_rbc_evaluation.py so that the lot 3 results stay comparable,
and add occupied-only comfort metrics, switches and peak power.
"""

import numpy as np

KWH = 3_600_000.0
METRICS = ("reward", "energy_kwh", "heating_kwh", "cooling_dx_kwh", "ventilation_kwh",
           "occupied_violation_pct", "occupied_degree_hours", "temperature_violation_steps",
           "co2_violation_steps", "humidity_violation_steps", "action_changes", "switches", "peak_kw")
HIGHER_IS_BETTER = {"reward"}


def _outside(value, bounds):
    low, high = bounds
    return max(0.0, low - value, value - high)


class EpisodeTotals:
    """Accumulate one episode from the EcoBuildingEnv step info (MDP reward mode)."""

    def __init__(self):
        self.t = dict(transitions=0, reward=0.0, energy_j=0.0, heating_j=0.0, cooling_dx_j=0.0, ventilation_j=0.0,
                      occupied_steps=0, temperature_violation_steps=0, temperature_violation_c_sum=0.0,
                      occupied_violation_steps=0, occupied_degree_hours=0.0, co2_violation_steps=0,
                      humidity_violation_steps=0, action_changes=0.0, switches=0, peak_kw=0.0)
        self._previous = None

    def add(self, info, reward, command):
        t, physical = self.t, info["physical"]
        energy, means = physical["energy"], physical["diagnostics"]["substep_means"]
        constraints = info["reward"]["constraints"]
        occupied = bool(constraints["occupied"])
        deviation = _outside(means["indoor_c"], constraints["temperature_c"])
        t["transitions"] += 1
        t["reward"] += float(reward)
        for key in ("total_j", "heating_j", "cooling_dx_j", "ventilation_j"):
            t["energy_j" if key == "total_j" else key] += energy[key]
        t["peak_kw"] = max(t["peak_kw"], energy["total_j"] / 900.0 / 1000.0)
        t["occupied_steps"] += int(occupied)
        t["temperature_violation_steps"] += int(deviation > 0)          # as in run_rbc_evaluation.py
        t["temperature_violation_c_sum"] += deviation
        if occupied:
            t["occupied_violation_steps"] += int(deviation > 0)
            t["occupied_degree_hours"] += deviation * 0.25
            t["co2_violation_steps"] += int(means["co2_ppm"] > constraints["co2_max_ppm"])
            t["humidity_violation_steps"] += int(_outside(means["indoor_rh_pct"], constraints["relative_humidity_pct"]) > 0)
        command = tuple(command)
        if self._previous is not None:
            t["action_changes"] += sum(abs(a - b) for a, b in zip(command, self._previous))
            t["switches"] += int(command != self._previous)
        self._previous = command

    def summary(self):
        t = dict(self.t)
        for key in ("energy", "heating", "cooling_dx", "ventilation"):
            t[f"{key}_kwh"] = t.pop(f"{key}_j") / KWH
        t["occupied_violation_pct"] = 100.0 * t["occupied_violation_steps"] / max(t["occupied_steps"], 1)
        return t


def run_episode(env, controller, scenario, gym_seed, *, trace=False):
    """Run one manifest scenario. `controller` has reset() and act(observation, info) -> raw triple."""
    totals, rows = EpisodeTotals(), []
    observation, info = env.reset(seed=gym_seed, options=scenario.reset_options())
    controller.reset()
    done = False
    while not done:
        command = tuple(controller.act(observation, info))
        observation, reward, terminated, truncated, info = env.step(command)
        totals.add(info, reward, command)
        if trace:
            physical, constraints = info["physical"], info["reward"]["constraints"]
            means, energy = physical["diagnostics"]["substep_means"], physical["energy"]
            rows.append(dict(step=len(rows), end=info["end"], month=physical["time"]["month"],
                             occupants=physical["occupancy"]["people"], indoor_c=means["indoor_c"],
                             outdoor_c=physical["outdoor"]["outdoor_c"], co2_ppm=means["co2_ppm"],
                             rh_pct=means["indoor_rh_pct"], low_c=constraints["temperature_c"][0],
                             high_c=constraints["temperature_c"][1], heating=command[0], cooling=command[1],
                             ventilation=command[2], heating_kwh=energy["heating_kwh"],
                             cooling_dx_kwh=energy["cooling_dx_kwh"], ventilation_kwh=energy["ventilation_kwh"],
                             reward=reward))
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


__all__ = ["EpisodeTotals", "METRICS", "paired_comparison", "run_episode", "wilcoxon_signed_rank"]
