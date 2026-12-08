#!/usr/bin/env python3
"""Collect every run of logs/run_gpu_matrix.sh into one CSV, one row per run.

Usage: python3 experiments/summarize_gpu_matrix.py [results_dir] [out.csv]
Default results_dir: experiments/results/gpu_matrix_10000 (out: <results_dir>/summary.csv).

Energies are QUBO-scale, so compare them only within one formulation (SPIQ vs random of one workload,
or energy_change_percent across workloads). Across formulations use p_optimal_* and expected_cost_ratio.
"""
import csv
import json
import math
import sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else "experiments/results/gpu_matrix_10000")
out = Path(sys.argv[2]) if len(sys.argv) > 2 else root / "summary.csv"


def shots_to_solution(p, confidence=0.99):
    """Shots needed to see the optimal plan at least once with `confidence` (inf if p = 0)."""
    if p >= 1:
        return 1
    denom = math.log1p(-p)  # log1p keeps p ~ 1e-17 from rounding to log(1) = 0
    return math.ceil(math.log(1 - confidence) / denom) if denom < 0 else math.inf


rows = []
for path in sorted(root.glob("**/reps*/input*/*.json")):  # spiq/ bundles have no plan quality, skipped below
    r = json.loads(path.read_text())
    if "plan_quality_trace_best" not in r:
        continue
    q0, q = r["plan_quality_initial"], r["plan_quality_trace_best"]
    rows.append({
        "formulation": r["formulation"],
        "optimizer": r.get("optimizer", "cobyla"),
        "reps": r["reps"],
        "problem": f"P{r['input_idx'] + 1}",
        "start": r["initialization"],
        "seed": r["initialization_seed"],
        "qubits": r["qubits"],
        "parameters": r["parameters"],
        "evaluations": r["evaluations"],
        "initial_energy": r["initial_energy_qubo"],
        "final_energy": r["final_energy_qubo"],
        "energy_change_percent": r["energy_change_percent"],
        "p_optimal_raw_initial": q0["p_optimal_raw"],
        "p_optimal_raw": q["p_optimal_raw"],
        "p_optimal_fallback": q["p_optimal_fallback"],
        "shots_to_solution_99": shots_to_solution(q["p_optimal_fallback"]),
        "expected_cost_ratio": q["expected_cost_ratio_fallback"],
        "p_valid": q["p_valid"],
        "seconds": r["total_seconds"],
        "file": str(path.relative_to(root)),
    })

if not rows:
    sys.exit(f"no run JSONs under {root}")
with out.open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
print(f"{len(rows)} runs -> {out}")
