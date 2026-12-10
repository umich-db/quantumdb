#!/usr/bin/env python3
"""Refine a saved SPIQ point with Aer exact CPU/GPU expectation values.

The JSON and QPY bundle preserves the circuit and parameter order selected by
SPIQ while allowing QAOA refinement to run in a separate Aer environment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from qiskit import qpy
from qiskit_aer import AerSimulator
from qiskit_aer.primitives import EstimatorV2


def _repo_base() -> Path:
    return Path(__file__).resolve().parents[1] / "base"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_bundle(path: Path, qpy_path: str | None, allow_unverified_qpy: bool):
    bundle = json.loads(path.read_text())
    if qpy_path:
        # An explicit override follows normal CLI path semantics (the current
        # working directory), unlike a relative path recorded inside a bundle.
        circuit_path = Path(qpy_path).resolve()
    else:
        recorded = bundle.get("pcirc_qpy") or bundle.get("qpy_path")
        if recorded:
            recorded_path = Path(recorded)
            candidates = (
                [recorded_path]
                if recorded_path.is_absolute()
                else [
                    path.parent / recorded_path,
                    recorded_path,
                    path.parent / recorded_path.name,
                ]
            )
            circuit_path = next(
                (candidate.resolve() for candidate in candidates if candidate.exists()),
                (path.parent / recorded_path).resolve(),
            )
        else:
            circuit_path = path.with_name(
                path.name.replace("initial_point", "pcirc").replace(".json", ".qpy")
            )
    if not circuit_path.exists():
        raise FileNotFoundError(
            f"QPY circuit not found: {circuit_path}; pass --qpy explicitly"
        )

    expected_hash = bundle.get("pcirc_qpy_sha256")
    actual_hash = _sha256(circuit_path)
    if expected_hash is None and not allow_unverified_qpy:
        raise ValueError(
            "The SPIQ bundle does not contain pcirc_qpy_sha256; pass "
            "--allow-unverified-qpy only for a trusted legacy bundle"
        )
    if expected_hash is not None and actual_hash != expected_hash:
        raise ValueError(
            f"QPY SHA-256 mismatch: expected {expected_hash}, got {actual_hash}"
        )

    with circuit_path.open("rb") as handle:
        circuit = qpy.load(handle)[0]
    expected_names = bundle.get("relaxed_param_names")
    actual_names = [parameter.name for parameter in circuit.parameters]
    if expected_names is None:
        if not allow_unverified_qpy:
            raise ValueError("The SPIQ bundle does not record relaxed_param_names")
    elif expected_names != actual_names:
        raise ValueError("QPY parameter order does not match relaxed_param_names")
    return bundle, circuit, circuit_path, actual_hash


def _build_qubo(metadata: dict):
    # Preserve the exact JOO formulation while avoiding dependencies on the
    # legacy command-line driver and its input-directory conventions.
    import sys

    sys.path.insert(0, str(_repo_base()))
    import Scripts.QUBOGenerator as qubo_generator

    # Bundles without a recorded formulation predate the choice and used the q2o QUBO.
    formulation = metadata.get("formulation", "q2o")
    return qubo_generator.FORMULATIONS[formulation](
        metadata["card"], metadata["pred"], metadata["pred_sel"]
    )[0]


def _energy_references(qubo, max_qubits: int = 26) -> dict:
    """Ground energy E0 (brute force) and the uniform-superposition energy E_uniform of the QUBO.

    Percentage gaps 100*(E-E0)/|E0| depend on each QUBO's constant and penalty weight, so they are not
    comparable across formulations; the normalised gap (E-E0)/(E_uniform-E0) is (0 = ground state,
    1 = no better than a uniform random guess, the QAOA starting state).
    """
    objective = qubo.objective
    linear = objective.linear.to_array()
    quadratic = objective.quadratic.to_array()
    # E[x_i] = 1/2 and E[x_i x_j] = 1/4 (i != j) under the uniform distribution.
    uniform = (objective.constant + linear.sum() / 2
               + np.trace(quadratic) / 2 + (quadratic.sum() - np.trace(quadratic)) / 4)
    n = len(linear)
    if n > max_qubits:
        return {"ground_energy_qubo": None, "uniform_energy_qubo": float(uniform)}
    index = np.arange(2 ** n)
    energy = np.full(2 ** n, float(objective.constant))
    for k in np.flatnonzero(linear):
        energy += linear[k] * ((index >> k) & 1)
    for j, k in zip(*np.nonzero(quadratic)):
        energy += quadratic[j, k] * ((index >> j) & (index >> k) & 1)
    return {"ground_energy_qubo": float(energy.min()), "uniform_energy_qubo": float(uniform)}


def _gaps(value: float, references: dict) -> dict:
    ground, uniform = references["ground_energy_qubo"], references["uniform_energy_qubo"]
    if ground is None:
        return {"percent_gap": None, "normalized_gap": None}
    return {
        "percent_gap": 100.0 * (value - ground) / abs(ground),
        "normalized_gap": (value - ground) / (uniform - ground),
    }


def _plan_quality(pcirc, parameters, metadata: dict, device: str) -> dict:
    """Exact join-order quality of the state at `parameters` (comparable across formulations)."""
    import Scripts.Postprocessing as postprocessing  # base/ is on sys.path after _build_qubo

    # Aer on the run's device, not qiskit.quantum_info.Statevector: same probabilities (1e-20 apart on
    # P5) but 0.7 s instead of 172 s for 24 qubits.
    circuit = pcirc.assign_parameters(parameters)
    circuit.save_statevector()
    simulator = AerSimulator(method="statevector", device=device, precision="double")
    probabilities = np.abs(np.asarray(simulator.run(circuit).result().get_statevector())) ** 2
    return postprocessing.plan_quality(
        probabilities, metadata["card"], metadata["pred"], metadata["pred_sel"]
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spiq-json", required=True, type=Path)
    parser.add_argument("--qpy", help="Override the QPY path recorded in the JSON")
    parser.add_argument(
        "--allow-unverified-qpy",
        action="store_true",
        help="Allow a trusted legacy bundle without complete QPY identity metadata.",
    )
    parser.add_argument("--device", choices=("CPU", "GPU"), default="GPU")
    parser.add_argument(
        "--initialization",
        choices=("spiq", "fixed", "random"),
        default="spiq",
        help="Starting point for the same relaxed circuit. 'fixed' uses --fixed-value.",
    )
    parser.add_argument(
        "--fixed-value",
        type=float,
        default=0.5,
        help="Per-gate value for --initialization fixed (default: 0.5).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        help="Required seed recorded for --initialization random.",
    )
    parser.add_argument(
        "--optimizer",
        choices=("nft", "cobyla"),
        default="nft",
        help="nft (default): one exact sinusoid step per angle, suits the relaxed circuit's one-angle-per-Rz form.",
    )
    parser.add_argument("--maxiter", type=int, default=200,
                        help="Optimizer objective-call budget (NFT maxfev / COBYLA maxiter).")
    parser.add_argument(
        "--progress-every",
        type=int,
        default=100,
        help="Print an objective-timing update every N evaluations (0 disables).",
    )
    parser.add_argument("--output", type=Path, default=Path("gpu_qaoa_result.json"))
    parser.add_argument(
        "--resume-from",
        type=Path,
        help="Earlier result JSON of the same circuit: start from its trace_best_parameters instead of "
             "--initialization (which, with --seed, is still recorded to label the run).",
    )
    args = parser.parse_args()

    if args.maxiter < 0:
        parser.error("--maxiter must be non-negative")
    if args.progress_every < 0:
        parser.error("--progress-every must be non-negative")

    bundle_path = args.spiq_json.resolve()
    bundle, pcirc, circuit_path, circuit_hash = _load_bundle(
        bundle_path,
        args.qpy,
        args.allow_unverified_qpy,
    )
    spiq_initial = np.asarray(bundle["relaxed_initial_point"], dtype=float)
    if len(spiq_initial) != len(pcirc.parameters):
        raise ValueError("SPIQ initial point does not match QPY parameter count")
    if args.initialization == "spiq":
        initial = spiq_initial
    elif args.initialization == "fixed":
        initial = np.full(len(pcirc.parameters), args.fixed_value, dtype=float)
    else:
        if args.seed is None:
            raise ValueError("--initialization random requires an explicit --seed")
        initial = np.random.default_rng(args.seed).uniform(
            0.0, 2.0 * np.pi, size=len(pcirc.parameters)
        )
    resumed = None
    if args.resume_from:
        resumed = json.loads(args.resume_from.read_text())
        if resumed["qpy_sha256"] != circuit_hash:
            raise ValueError(f"{args.resume_from} was run on a different circuit")
        initial = np.asarray(resumed["trace_best_parameters"], dtype=float)
    qubo = _build_qubo(bundle["problem_input"])
    operator, offset = qubo.to_ising()
    references = _energy_references(qubo)

    available = AerSimulator().available_devices()
    if args.device not in available:
        raise RuntimeError(
            f"Requested {args.device}, Aer reports available devices {available}"
        )
    backend_options = {
        "method": "statevector",
        "device": args.device,
        "precision": "double",
    }
    estimator = EstimatorV2(
        options={
            "default_precision": 0.0,
            "backend_options": backend_options,
        }
    )
    timings, history, parameter_history = [], [], []

    def energy(theta):
        start = time.perf_counter()
        parameters = np.asarray(theta, dtype=float)
        result = estimator.run([(pcirc, operator, parameters)]).result()
        value = float(np.asarray(result[0].data.evs).reshape(-1)[0]) + float(offset)
        timings.append(time.perf_counter() - start)
        history.append(value)
        parameter_history.append(parameters.tolist())
        if args.progress_every and len(history) % args.progress_every == 0:
            print(
                f"[progress] evaluations={len(history)} energy={value:.12f} "
                f"mean_seconds={np.mean(timings):.6f}",
                flush=True,
            )
        return value

    initial_energy = energy(initial)
    if args.maxiter and args.optimizer == "nft":
        from qiskit_algorithms.optimizers import NFT

        result = NFT(maxfev=args.maxiter).minimize(energy, initial)
        optimizer_result_energy = float(result.fun)
        optimizer_result_parameters = np.asarray(result.x).tolist()
        best_energy = optimizer_result_energy
        best_parameters = optimizer_result_parameters
        optimizer_success = None  # NFT reports no success flag; it stops at maxfev
        optimizer_message = f"NFT stopped after {result.nfev} evaluations (maxfev {args.maxiter})"
    elif args.maxiter:
        result = minimize(
            energy,
            initial,
            method="COBYLA",
            options={"maxiter": args.maxiter},
        )
        optimizer_result_energy = float(result.fun)
        optimizer_result_parameters = result.x.tolist()
        best_energy = optimizer_result_energy
        best_parameters = optimizer_result_parameters
        optimizer_success = bool(result.success)
        optimizer_message = str(result.message)
    else:
        # Evaluation-only mode avoids a redundant objective call from COBYLA.
        optimizer_result_energy = None
        optimizer_result_parameters = None
        best_energy = initial_energy
        best_parameters = initial.tolist()
        optimizer_success = None
        optimizer_message = "optimizer skipped (--maxiter 0)"

    trace_best_index = int(np.argmin(history))
    trace_best_energy = float(history[trace_best_index])
    trace_best_parameters = parameter_history[trace_best_index]
    plan_quality_initial = _plan_quality(pcirc, initial, bundle["problem_input"], args.device)
    plan_quality_best = _plan_quality(pcirc, trace_best_parameters, bundle["problem_input"], args.device)
    payload = {
        "formulation": bundle["problem_input"].get("formulation", "q2o"),
        "reps": bundle.get("reps"),
        "input_idx": bundle.get("input_idx"),
        "device": args.device,
        "spiq_json": str(bundle_path),
        "spiq_json_sha256": _sha256(bundle_path),
        "qpy": str(circuit_path),
        "qpy_sha256": circuit_hash,
        "qubits": pcirc.num_qubits,
        "parameters": len(pcirc.parameters),
        "parameter_names": [parameter.name for parameter in pcirc.parameters],
        "initial_parameters": initial.tolist(),
        "initial_energy_qubo": initial_energy,
        "ising_offset": float(offset),
        "initialization": args.initialization,
        "initialization_seed": args.seed,
        "resumed_from": str(args.resume_from) if resumed else None,
        "resumed_from_evaluations": resumed["evaluations"] if resumed else 0,
        "fixed_value": args.fixed_value if args.initialization == "fixed" else None,
        "optimizer": args.optimizer,
        "requested_optimizer_evaluations": args.maxiter,
        "optimizer_objective_evaluations": len(history) - 1,
        "explicit_initial_evaluations": 1,
        "best_energy_qubo": best_energy,
        "best_parameters": best_parameters,
        "trace_best_energy_qubo": trace_best_energy,
        "trace_best_evaluation_index": trace_best_index,
        "trace_best_parameters": trace_best_parameters,
        "evaluations": len(history),
        "first_evaluation_seconds": float(timings[0]),
        "mean_seconds_per_evaluation": float(np.mean(timings)),
        "median_seconds_per_evaluation": float(np.median(timings)),
        "total_seconds": float(np.sum(timings)),
        "optimizer_success": optimizer_success,
        "optimizer_message": optimizer_message,
        # Start vs lowest energy reached, comparable between runs of one formulation.
        "final_energy_qubo": trace_best_energy,
        "energy_change": trace_best_energy - initial_energy,
        "energy_change_percent": 100.0 * (trace_best_energy - initial_energy) / abs(initial_energy),
        # Energy relative to the workload's ground truth; normalized_gap is the cross-formulation one.
        **references,
        "gap_initial": _gaps(initial_energy, references),
        "gap_trace_best": _gaps(trace_best_energy, references),
        # Exact plan quality (Postprocessing.plan_quality) at the start and at the trace-best point.
        "plan_quality_initial": plan_quality_initial,
        "plan_quality_trace_best": plan_quality_best,
        "optimizer_result_energy_qubo": optimizer_result_energy,
        "optimizer_result_parameters": optimizer_result_parameters,
        # Entry zero is the explicit initialization evaluation.
        "objective_history_qubo": [float(value) for value in history],
        "parameter_history": parameter_history,
        "evaluation_seconds": [float(value) for value in timings],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n")
    verbose_fields = {
        "parameter_names",
        "initial_parameters",
        "best_parameters",
        "trace_best_parameters",
        "optimizer_result_parameters",
        "objective_history_qubo",
        "parameter_history",
        "evaluation_seconds",
    }
    printed_payload = {
        key: value for key, value in payload.items() if key not in verbose_fields
    }
    print(json.dumps(printed_payload, indent=2))


if __name__ == "__main__":
    main()
