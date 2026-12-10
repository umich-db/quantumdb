#!/usr/bin/env python3
"""Figures and tables for docs/depthanalysis.md and docs/faulttolerance.md.

Usage (needs numpy + matplotlib, e.g. .venv-spiq on dbresearch2):
    python3 experiments/plot_depth_analysis.py [results_dir] [figures_dir] [resume_dir]
Defaults: experiments/results/gpu_matrix_10000, docs/figures, experiments/results/gpu_matrix_resume.
Every chart compares runs at the shared 10,000-evaluation budget; the P5 runs continued by
logs/run_p5_resume.sh get their own figure and table (original trace + continuation).

Energies are shown as the "remaining gap": (E - E_ground) / (E_uniform - E_ground).
1 = the uniform superposition, 0 = the QUBO ground state. This puts both formulations
and all problems on one scale.
"""
import glob
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
import numpy as np

root = Path(sys.argv[1] if len(sys.argv) > 1 else "experiments/results/gpu_matrix_10000")
figs = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/figures")
resume_root = Path(sys.argv[3] if len(sys.argv) > 3 else root.parent / "gpu_matrix_resume")  # logs/run_p5_resume.sh
figs.mkdir(parents=True, exist_ok=True)

BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"  # validated categorical slots 1-3
INK, MUTED, GRID = "#1f1f1e", "#6b6a63", "#e4e3dd"
plt.rcParams.update({"font.size": 9, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED,
                     "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
                     "axes.spines.top": False, "axes.spines.right": False, "lines.linewidth": 2,
                     "legend.frameon": False, "savefig.dpi": 160, "savefig.bbox": "tight"})
DEPTH_STYLE = {2: "-", 3: "--"}

runs = []
for p in sorted(glob.glob(str(root / "*/*/reps*/input*/*.json"))):
    r = json.load(open(p))
    if "plan_quality_trace_best" not in r:
        continue
    h = np.minimum.accumulate(np.asarray(r["objective_history_qubo"], float))
    g0, gu = r["ground_energy_qubo"], r["uniform_energy_qubo"]
    runs.append({
        "f": r["formulation"], "opt": r.get("optimizer", "cobyla"), "d": r["reps"], "P": r["input_idx"] + 1,
        "start": "spiq" if r["initialization"] != "random" else "random", "seed": r["initialization_seed"],
        "qubits": r["qubits"], "params": r["parameters"], "sec": r["total_seconds"],
        "dE": r["energy_change_percent"], "q": r["plan_quality_trace_best"], "q0": r["plan_quality_initial"],
        "gap": (h - g0) / (gu - g0),
    })
print(f"{len(runs)} runs")


def cell(**k):
    return [r for r in runs if all(r[a] == b for a, b in k.items())]


def on_grid(rs, n=10002):
    """Pad each running-best gap to n evaluations (COBYLA can stop early) and stack."""
    return np.array([np.pad(r["gap"], (0, n - len(r["gap"])), mode="edge")[:n] for r in rs])


def band(ax, rs, color, ls, label):
    if not rs:
        return
    G = on_grid(rs)
    x = np.arange(1, G.shape[1] + 1)
    ax.plot(x, np.median(G, 0), color=color, ls=ls, label=label)
    if len(rs) > 1:
        ax.fill_between(x, G.min(0), G.max(0), color=color, alpha=0.12, lw=0)


def finish(ax):
    ax.set_xscale("log")
    ax.set_ylim(-0.02, 1.25)


# 1. New formulation: random vs SPIQ start, depth 2 vs 3, per optimizer.
fig, axes = plt.subplots(5, 2, figsize=(8, 12), sharex=True, sharey=True)
for i, P in enumerate(range(1, 6)):
    for j, opt in enumerate(("cobyla", "nft")):
        ax = axes[i, j]
        for d in (2, 3):
            band(ax, cell(f="qaoa", P=P, opt=opt, d=d, start="random"), BLUE, DEPTH_STYLE[d], f"random, depth {d}")
            band(ax, cell(f="qaoa", P=P, opt=opt, d=d, start="spiq"), ORANGE, DEPTH_STYLE[d], f"SPIQ, depth {d}")
        finish(ax)
        ax.set_title(f"P{P}, {opt.upper()}", loc="left", color=INK)
        if j == 0:
            ax.set_ylabel("remaining energy gap")
for ax in axes[-1]:
    ax.set_xlabel("evaluation (log scale)")
axes[0, 1].legend(loc="upper right")
fig.suptitle("New formulation: best energy so far (random = median of 5 seeds, band = min to max)", x=0.02, ha="left")
fig.savefig(figs / "depth_energy_new_spiq_vs_random.png")
plt.close(fig)

# 2. Old vs new formulation, random starts, P1-P3.
fig, axes = plt.subplots(3, 2, figsize=(8, 7.5), sharex=True, sharey=True)
for i, P in enumerate(range(1, 4)):
    for j, opt in enumerate(("cobyla", "nft")):
        ax = axes[i, j]
        for d in (2, 3):
            band(ax, cell(f="qaoa", P=P, opt=opt, d=d, start="random"), BLUE, DEPTH_STYLE[d], f"new, depth {d}")
            band(ax, cell(f="q2o", P=P, opt=opt, d=d, start="random"), ORANGE, DEPTH_STYLE[d], f"old, depth {d}")
        finish(ax)
        ax.set_title(f"P{P}, {opt.upper()}", loc="left", color=INK)
        if j == 0:
            ax.set_ylabel("remaining energy gap")
for ax in axes[-1]:
    ax.set_xlabel("evaluation (log scale)")
axes[0, 1].legend(loc="upper right")
fig.suptitle("Old vs new formulation, random starts (median of 5 seeds)", x=0.02, ha="left")
fig.savefig(figs / "depth_energy_old_vs_new.png")
plt.close(fig)


# 3-5. Plan quality bars: random starts, mean over seeds.
def mean_q(key, **k):
    rs = cell(start="random", **k)
    return np.mean([r["q"][key] for r in rs]) if rs else np.nan


def quality_bars(key, ylabel, fname, title, log=False):
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2), sharey=True)
    w = 0.2
    for ax, opt in zip(axes, ("cobyla", "nft")):
        for k, (f, d, color, hatch) in enumerate([("qaoa", 2, BLUE, ""), ("qaoa", 3, BLUE, "///"),
                                                  ("q2o", 2, ORANGE, ""), ("q2o", 3, ORANGE, "///")]):
            ys = [mean_q(key, f=f, d=d, opt=opt, P=P) for P in range(1, 6)]
            ax.bar(np.arange(5) + (k - 1.5) * w, ys, w * 0.9, color=color, hatch=hatch, edgecolor="white",
                   linewidth=0.5, label=f"{'new' if f == 'qaoa' else 'old'}, depth {d}")
        ax.set_xticks(range(5), [f"P{P}" for P in range(1, 6)])
        ax.set_title(opt.upper(), loc="left", color=INK)
        ax.grid(axis="x", visible=False)
        if log:
            ax.set_yscale("log")
            ax.set_yticks([1, 1.5, 2, 3, 5, 8], ["1", "1.5", "2", "3", "5", "8"])
            ax.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    axes[0].set_ylabel(ylabel)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.08))
    fig.suptitle(title + "\nrandom starts, mean of 5 seeds; old formulation not run on P4/P5", x=0.02, y=1.08,
                 ha="left")
    fig.savefig(figs / fname)
    plt.close(fig)


quality_bars("p_optimal_fallback", "P(optimal plan)", "depth_p_optimal.png", "Probability of sampling the optimal plan")
quality_bars("expected_cost_ratio_fallback", "expected cost / optimal cost", "depth_cost_ratio.png",
             "Expected plan cost ratio, 1 = optimal", log=True)
quality_bars("p_valid", "P(valid plan)", "depth_p_valid.png", "Probability a sample is a valid plan before repair")

# 6. SPIQ start vs random start, one point per (formulation, problem, depth, optimizer).
fig, ax = plt.subplots(figsize=(4.6, 4.4))
for f, color, name in (("qaoa", BLUE, "new"), ("q2o", ORANGE, "old")):
    for d, marker in ((2, "o"), (3, "s")):
        xs, ys = [], []
        for P in range(1, 6):
            for opt in ("cobyla", "nft"):
                s = cell(f=f, P=P, d=d, opt=opt, start="spiq")
                if s and cell(f=f, P=P, d=d, opt=opt, start="random"):
                    xs.append(mean_q("p_optimal_fallback", f=f, P=P, d=d, opt=opt))
                    ys.append(s[0]["q"]["p_optimal_fallback"])
        ax.scatter(xs, ys, s=40, color=color, marker=marker, edgecolor="white", linewidth=1.5,
                   label=f"{name}, depth {d}")
ax.plot([0, 1], [0, 1], color=MUTED, lw=1, ls=":")
ax.text(0.62, 0.9, "SPIQ better", color=MUTED)
ax.text(0.62, 0.05, "random better", color=MUTED)
ax.set_xlabel("P(optimal), random start (mean of 5)")
ax.set_ylabel("P(optimal), SPIQ start")
ax.set_xlim(-0.03, 1.03)
ax.set_ylim(-0.03, 1.03)
ax.legend(loc="center left", bbox_to_anchor=(1, 0.5))
ax.set_title("SPIQ vs random start, every problem and optimizer", loc="left", color=INK)
fig.savefig(figs / "depth_spiq_vs_random.png")
plt.close(fig)

# 7. Run time vs number of angles.
fig, ax = plt.subplots(figsize=(5, 3.4))
for f, color, name in (("qaoa", BLUE, "new"), ("q2o", ORANGE, "old")):
    rs = cell(f=f)
    ax.scatter([r["params"] for r in rs], [r["sec"] / 60 for r in rs], s=18, color=color, alpha=0.7, label=name)
ax.set_xscale("log")
ax.set_yscale("log")
ax.set_xticks([20, 50, 100, 200, 400], ["20", "50", "100", "200", "400"])
ax.set_yticks([0.1, 1, 10, 60], ["0.1", "1", "10", "60"])
ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
ax.set_xlabel("circuit angles (parameters)")
ax.set_ylabel("minutes per run")
ax.legend()
ax.set_title("Run time per 10,000-evaluation run (RTX 5080)", loc="left", color=INK)
fig.savefig(figs / "depth_runtime.png")
plt.close(fig)

# 8. Fault tolerance doc: qubits used vs the information-theoretic minimum.
R = np.arange(3, 18)
lower = [math.ceil(math.log2(math.factorial(r) / 2)) for r in R]
fig, ax = plt.subplots(figsize=(5.4, 3.4))
ax.plot(R, R * (R - 2), color=BLUE, marker="o", ms=4, label="new formulation, R(R-2)")
ax.plot(R, lower, color=AQUA, marker="o", ms=4, label="minimum, ceil(log2(R!/2))")
ax.scatter([3, 4, 4, 5, 6], [5, 12, 20, 30, 52], color=ORANGE, s=36, zorder=3, label="old formulation (P1-P5)")
ax.set_xlabel("tables in the query (R)")
ax.set_ylabel("logical qubits")
ax.legend()
ax.set_title("Qubits for left-deep join ordering", loc="left", color=INK)
fig.savefig(figs / "ft_qubits_vs_minimum.png")
plt.close(fig)

# 9. P5 continued from the best angles of the 10,000-evaluation NFT random runs.
resumed = []
for p in sorted(glob.glob(str(resume_root / "*/*/reps*/input*/*.json"))):
    r = json.load(open(p))
    base = cell(f=r["formulation"], opt=r["optimizer"], d=r["reps"], P=r["input_idx"] + 1, start="random",
                seed=r["initialization_seed"])[0]
    h = np.asarray(r["objective_history_qubo"], float)[1:]  # entry 0 re-evaluates the starting angles
    g0, gu = r["ground_energy_qubo"], r["uniform_energy_qubo"]
    gap = np.minimum.accumulate(np.r_[base["gap"], (h - g0) / (gu - g0)])
    resumed.append({**base, "gap": gap, "q10k": base["q"], "q": r["plan_quality_trace_best"],
                    "sec": base["sec"] + r["total_seconds"]})
if resumed:
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4), sharey=True)
    for ax, d in zip(axes, (2, 3)):
        rs = [r for r in resumed if r["d"] == d]
        for r in rs:
            ax.plot(np.arange(1, len(r["gap"]) + 1), r["gap"], color=BLUE, lw=1, alpha=0.45)
        n = max(len(r["gap"]) for r in rs)
        ax.plot(np.arange(1, n + 1), np.median(on_grid(rs, n), 0), color=BLUE, label="median of 5 seeds")
        ax.axvline(10002, color=MUTED, lw=1, ls=":")
        ax.text(10002 * 1.08, 0.9, "original\nbudget", color=MUTED, fontsize=8)
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlabel("evaluation (log scale)")
        ax.set_title(f"P5, NFT, depth {d} ({rs[0]['params']} angles)", loc="left", color=INK)
    axes[0].set_ylabel("remaining energy gap (log scale)")
    axes[0].legend(loc="lower left")
    fig.suptitle("P5 continued past 10,000 evaluations (thin lines = individual seeds)", x=0.02, ha="left")
    fig.savefig(figs / "depth_p5_resume.png")
    plt.close(fig)
    print("\n| Depth | Seed | Evaluations | Gap at 10k | Gap at end | P(opt) 10k | P(opt) end | Cost ratio 10k | "
          "Cost ratio end | P(valid) 10k | P(valid) end | hours |")
    print("|" + "---|" * 12)
    for r in sorted(resumed, key=lambda r: (r["d"], r["seed"])):
        print(f"| {r['d']} | {r['seed']} | {len(r['gap'])} | {r['gap'][10001]:.3f} | {r['gap'][-1]:.3f} | "
              f"{r['q10k']['p_optimal_fallback']:.2f} | {r['q']['p_optimal_fallback']:.2f} | "
              f"{r['q10k']['expected_cost_ratio_fallback']:.2f} | {r['q']['expected_cost_ratio_fallback']:.2f} | "
              f"{r['q10k']['p_valid']:.2f} | {r['q']['p_valid']:.2f} | {r['sec'] / 3600:.1f} |")

# Tables for the report.
print("\n| Problem | Form. | Depth | Opt | Qubits | Angles | Start | P(opt) | Cost ratio | P(valid) | Gap left | dE % | min |")
print("|" + "---|" * 13)
groups = defaultdict(list)
for r in runs:
    groups[(r["P"], r["f"], r["d"], r["opt"], r["start"])].append(r)
for (P, f, d, opt, s), rs in sorted(groups.items()):
    m = lambda k: np.mean([r["q"][k] for r in rs])
    print(f"| P{P} | {'new' if f == 'qaoa' else 'old'} | {d} | {opt} | {rs[0]['qubits']} | {rs[0]['params']} | {s} | "
          f"{m('p_optimal_fallback'):.2f} | {m('expected_cost_ratio_fallback'):.2f} | {m('p_valid'):.2f} | "
          f"{np.mean([r['gap'][-1] for r in rs]):.2f} | {np.mean([r['dE'] for r in rs]):.0f} | "
          f"{np.mean([r['sec'] for r in rs]) / 60:.1f} |")
