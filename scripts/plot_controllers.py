"""Figures for the RBC / agent comparison (saved under <outputs>/figures).

    python scripts/plot_controllers.py week   --results winter --scenario 0
    python scripts/plot_controllers.py diagnostics --results winter --scenario 0 --controller ppo_heating_winter_s0
    python scripts/plot_controllers.py curves --runs 'ppo_heating_winter_s*' 'ppo_heating_winter_otw6_s*'
    python scripts/plot_controllers.py pareto --results winter
"""

import argparse
import glob
from pathlib import Path

import matplotlib
import matplotlib.ticker
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ecobuilding.rl.config import DEFAULT_CONFIG, load_config, outputs


def save(fig, folder, name):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    fig.savefig(path, dpi=140, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {path}")


def week(args, paths):
    folder = paths["results"] / args.results
    traces = sorted(glob.glob(str(folder / "traces" / f"*__{args.scenario:03d}.csv")))
    if args.controllers:
        traces = [t for t in traces if Path(t).name.split("__")[0] in args.controllers]
    if not traces:
        raise SystemExit(f"No trace for scenario {args.scenario} in {folder / 'traces'}")
    data = {Path(t).name.split("__")[0]: pd.read_csv(t) for t in traces}
    first = next(iter(data.values()))
    hours = first["step"].to_numpy() * 0.25
    occupied = first["occupants"].to_numpy() > 0
    n = len(data)
    fig, axes = plt.subplots(1 + n, 1, figsize=(13, 3.6 + 1.3 * n), sharex=True,
                             gridspec_kw={"height_ratios": [3] + [1] * n})
    ax = axes[0]
    ax.fill_between(hours, first["low_c"], first["high_c"], step="post", color="tab:green", alpha=0.2,
                    label="comfort bounds (occupied) / 15-28 °C (empty)")
    ax.plot(hours, first["outdoor_c"], "--", color="tab:blue", alpha=0.6, label="outdoor")
    for i, (label, d) in enumerate(data.items()):
        color = plt.get_cmap("tab10")(i + 1)
        occ = d["occupants"].to_numpy() > 0
        viol = occ & ((d["indoor_c"] < d["low_c"]) | (d["indoor_c"] > d["high_c"]))
        energy = d[["heating_kwh", "cooling_dx_kwh", "ventilation_kwh"]].to_numpy().sum()
        ax.plot(hours, d["indoor_c"], color=color, lw=1.5,
                label=f"{label} ({energy:.0f} kWh, {100 * viol.sum() / max(occ.sum(), 1):.0f} % occupied violations)")
        level = np.where(d["heating"] > 0, d["heating"] / 2, -d["cooling"] / 2)
        lv = axes[i + 1]
        lv.step(hours, level, where="post", color=color, lw=1.2, label="heating (+) / cooling (-)")
        lv.step(hours, d["ventilation"] / 2, where="post", color="gray", lw=0.8, alpha=0.7, label="ventilation")
        lv.set_ylim(-1.1, 1.1)
        lv.set_yticks([-1, -0.5, 0, 0.5, 1])
        lv.axhline(0, color="k", lw=0.5)
        lv.set_ylabel(label, rotation=0, ha="right", va="center", fontsize=8)
        lv.fill_between(hours, -1.1, 1.1, where=occupied, step="post", color="gray", alpha=0.08)
    y0, y1 = ax.get_ylim()
    ax.fill_between(hours, y0, y1, where=occupied, step="post", color="gray", alpha=0.08, label="occupied")
    ax.set_ylim(y0, y1)
    ax.set_ylabel("temperature (°C)")
    ax.grid(alpha=0.25)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.3), ncol=2, fontsize=8, frameon=False)
    axes[1].legend(loc="upper right", fontsize=7, frameon=False)
    axes[-1].set_xticks(np.arange(0, hours[-1] + 1, 24))
    axes[-1].set_xticklabels([f"day {d + 1}" for d in range(len(np.arange(0, hours[-1] + 1, 24)))])
    axes[-1].set_xlabel(f"control week starting {first['end'].iloc[0][5:10]} (month-day) — lower panels: commanded level "
                        "(fraction of capacity: 0.25, 0.5, 1; negative = cooling)")
    save(fig, paths["figures"], args.out or f"week_{args.results}_{args.scenario:03d}.png")


def diagnostics(args, paths):
    """Five aligned panels for one trace: temperature, requested mode, energy, load, occupancy."""
    folder = paths["results"] / args.results
    traces = sorted(glob.glob(str(folder / "traces" / f"*__{args.scenario:03d}.csv")))
    if args.controller:
        traces = [t for t in traces if Path(t).name.split("__")[0] == args.controller]
    if not traces:
        raise SystemExit(f"No trace for scenario {args.scenario} in {folder / 'traces'}")
    if len(traces) > 1:
        raise SystemExit("Several controllers match; choose one with --controller")
    trace_path = Path(traces[0])
    label = trace_path.name.split("__")[0]
    d = pd.read_csv(trace_path)
    hours = d["step"].to_numpy() * 0.25
    occupied = d["occupants"].to_numpy() > 0
    fig, axes = plt.subplots(5, 1, figsize=(13, 12), sharex=True)
    ax = axes[0]
    if "low_c" in d:
        ax.fill_between(hours, d["low_c"], d["high_c"], step="post", color="tab:green", alpha=0.2,
                        label="comfort bounds (occupied) / 15-28 °C (empty)")
    if "outdoor_c" in d:
        ax.plot(hours, d["outdoor_c"], "--", color="tab:blue", alpha=0.6, label="outdoor")
    ax.plot(hours, d["indoor_c"], color="tab:red", lw=1.4, label="indoor zone-end")
    if "previous_indoor_c" in d:
        ax.plot(hours, d["previous_indoor_c"], color="gray", lw=0.8, alpha=0.6, label="previous")
    ax.set_ylabel("temperature (°C)")
    ax.legend(loc="upper right", fontsize=7, frameon=False)
    ax.grid(alpha=0.25)

    mode = np.where(d["heating"] > 0, d["heating"] / 2, -d["cooling"] / 2)
    axes[1].step(hours, mode, where="post", color="tab:purple", lw=1.2,
                 label="requested (+ heating / - cooling)")
    if "effective_cooling" in d:
        act = np.where(d["effective_heating"] == True, 1.0, 0.0) - np.where(  # noqa: E712
            d["effective_cooling"] == True, 1.0, 0.0)  # noqa: E712
        axes[1].step(hours, act, where="post", color="tab:orange", lw=0.8, alpha=0.8,
                     label="measured effect (+ heating / - cooling)")
    axes[1].set_ylim(-1.2, 1.2)
    axes[1].set_ylabel("thermal mode\n(fraction capacity)")
    axes[1].axhline(0, color="k", lw=0.5)
    axes[1].legend(loc="upper right", fontsize=7, frameon=False)
    axes[1].grid(alpha=0.25)

    for column, style, label_text in (
            ("heating_kwh", "tab:red", "heating kWh"),
            ("cooling_dx_kwh", "tab:blue", "DX electricity kWh"),
            ("cooling_thermal_kwh", "tab:cyan", "DX thermal kWh")):
        if column in d and d[column].notna().any():
            axes[2].step(hours, d[column], where="post", color=style, lw=1.1, label=label_text)
    axes[2].set_ylabel("energy per step (kWh)")
    axes[2].legend(loc="upper right", fontsize=7, frameon=False)
    axes[2].grid(alpha=0.25)

    if "predicted_load_w" in d:
        axes[3].plot(hours, d["predicted_load_w"], color="tab:brown", lw=1.1)
    axes[3].set_ylabel("predicted sensible\nload (W)")
    axes[3].axhline(0, color="k", lw=0.5)
    axes[3].grid(alpha=0.25)

    axes[4].step(hours, d["occupants"], where="post", color="tab:gray", lw=1.2)
    axes[4].fill_between(hours, 0, d["occupants"], step="post", color="tab:gray", alpha=0.2)
    axes[4].set_ylabel("occupants")
    axes[4].set_xlabel(f"control week starting {d['end'].iloc[0][5:10]} (month-day)")
    axes[4].grid(alpha=0.25)
    ax.fill_between(hours, *ax.get_ylim(), where=occupied, step="post", color="gray", alpha=0.08)
    ticks = np.arange(0, hours[-1] + 1, 24)
    axes[-1].set_xticks(ticks)
    axes[-1].set_xticklabels([f"day {i + 1}" for i in range(len(ticks))])
    save(fig, paths["figures"],
         args.out or f"diagnostics_{args.results}_{label}_{args.scenario:03d}.png")


def curves(args, paths):
    tags = args.tags
    fig, axes = plt.subplots(1, len(tags), figsize=(5 * len(tags), 3.6), squeeze=False)
    for i, pattern in enumerate(args.runs):
        runs = [Path(p) for p in sorted(glob.glob(str(paths["models"] / pattern))) if (Path(p) / "progress.csv").exists()]
        if not runs:
            print(f"no progress.csv for {pattern}")
            continue
        color = plt.get_cmap("tab10")(i)
        for ax, tag in zip(axes[0], tags):
            series = []
            for run in runs:
                d = pd.read_csv(run / "progress.csv")
                if tag in d and "time/total_timesteps" in d:
                    d = d[["time/total_timesteps", tag]].dropna()
                    if len(d) > 1:
                        series.append(d)
            if not series:
                continue
            grid = np.linspace(max(s.iloc[0, 0] for s in series), min(s.iloc[-1, 0] for s in series), 100)
            ys = np.array([np.interp(grid, s.iloc[:, 0], s.iloc[:, 1]) for s in series])
            ax.plot(grid, ys.mean(0), color=color, label=f"{pattern} (n={len(series)})")
            if len(series) > 1:
                ax.fill_between(grid, ys.mean(0) - ys.std(0), ys.mean(0) + ys.std(0), color=color, alpha=0.2)
    for ax, tag in zip(axes[0], tags):
        ax.set_title(tag, fontsize=10)
        ax.set_xlabel("environment steps")
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda x, _: f"{x / 1000:.0f}k"))
        ax.grid(alpha=0.25)
    axes[0][0].legend(fontsize=7)
    save(fig, paths["figures"], args.out or "curves.png")


def pareto(args, paths):
    d = pd.read_csv(paths["results"] / args.results / "episodes.csv")
    per_run = d.groupby(["controller", "run"])[[args.x, args.y]].mean().reset_index()
    fig, ax = plt.subplots(figsize=(7, 5))
    for i, (controller, g) in enumerate(per_run.groupby("controller")):
        mean, std = g[[args.x, args.y]].mean(), g[[args.x, args.y]].std()
        ax.errorbar(mean[args.x], mean[args.y], xerr=None if len(g) < 2 else std[args.x],
                    yerr=None if len(g) < 2 else std[args.y], fmt="s" if controller == "rbc" else "o", ms=8,
                    capsize=3, color=plt.get_cmap("tab10")(i % 10))
        ax.annotate(f"{controller} (n={len(g)})", (mean[args.x], mean[args.y]), textcoords="offset points",
                    xytext=(6, 5), fontsize=7)
    ax.set_xlabel(f"{args.x} per episode (lower is better)")
    ax.set_ylabel(f"{args.y} (lower is better)")
    ax.set_title(f"{args.results}: mean over scenarios, bars = std over agent seeds")
    ax.grid(alpha=0.3)
    save(fig, paths["figures"], args.out or f"pareto_{args.results}.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--set", action="append", default=[], help="config override key=value (repeatable)")
    sub = parser.add_subparsers(dest="command", required=True)
    w = sub.add_parser("week")
    w.add_argument("--results", required=True, help="result folder name (from evaluate_controllers.py)")
    w.add_argument("--scenario", type=int, default=0)
    w.add_argument("--controllers", nargs="*", default=None, help="run names to show (default: all)")
    w.add_argument("--out")
    dg = sub.add_parser("diagnostics")
    dg.add_argument("--results", required=True, help="result folder name (from evaluate_controllers.py)")
    dg.add_argument("--scenario", type=int, default=0)
    dg.add_argument("--controller", help="run name shown in the trace filename")
    dg.add_argument("--out")
    c = sub.add_parser("curves")
    c.add_argument("--runs", nargs="+", required=True, help="glob patterns of runs in <outputs>/models")
    c.add_argument("--tags", nargs="+", default=["rollout/ep_rew_mean", "eval/mean_reward",
                                                 "metrics/occupied_violation_pct", "metrics/energy_kwh"])
    c.add_argument("--out")
    p = sub.add_parser("pareto")
    p.add_argument("--results", required=True)
    p.add_argument("--x", default="energy_kwh")
    p.add_argument("--y", default="occupied_violation_pct")
    p.add_argument("--out")
    args = parser.parse_args()
    paths = outputs(load_config(args.config, args.set))
    {"week": week, "diagnostics": diagnostics, "curves": curves, "pareto": pareto}[args.command](args, paths)


if __name__ == "__main__":
    main()
