"""SPIQ initialization for join-ordering QAOA (paper §3.2).

Classical pre-pass that runs in its own environment (qiskit-aer / qiskit-algorithms
+ the vendored clapton package, see requirements-spiq.txt):

  1. Build the join-ordering QUBO and its Ising Hamiltonian H_C.
  2. Build the QAOA ansatz and "relax" it: every parametric rotation gets its own
     parameter, so each gate can take a different Clifford angle.
  3. Convert the circuit to stim and run clapton's genetic algorithm over
     k_i in {0, 1, 2, 3} (angle k_i * pi/2), minimising <H_C> with efficient
     Clifford simulation.
  4. Map the best k-vector back to (a) per-gate angles for the relaxed circuit
     `pcirc` (what IBMQExperiments.py --spiq_json uses) and (b) an averaged
     2*reps-angle point for a stock QAOAAnsatz; verify (a) against stim with a
     qiskit Statevector.

Outputs (in --out_dir): spiq_initial_point_<stub>.json, spiq_pcirc_<stub>.qpy and
spiq_trace_<stub>.txt. The stub identifies either a bundled input index or a
custom problem label, plus QAOA depth, relation count, and predicate count.

Usage (from base/):
    python3 spiq_initialization.py --input_idx 0 --reps 2 --n_gens 200
"""

import os
import re
import json
import hashlib
import argparse
import numpy as np
import stim

import config
import Scripts.ProblemGenerator as ProblemGenerator
import Scripts.QUBOGenerator as QUBOGenerator
from qiskit.circuit import ParameterExpression
from qiskit.converters import circuit_to_dag
from qiskit_algorithms import NumPyMinimumEigensolver

try:
    from qiskit.qpy import dump as qpy_dump
except ImportError:
    from qiskit.circuit.qpy_serialization import dump as qpy_dump

from qiskit.circuit.library.n_local.qaoa_ansatz import QAOAAnsatz

from clapton.circuit_manipulation import (
    generate_qiskit_param_map,
    modify_circuit,
    qiskit_to_stim,
    relax_qaoa_parameters,
    transform_to_allowed_gates,
)
from clapton.clapton import claptonize, loss_func
from clapton.depolarization import GateGeneralDepolarizationModel


# Above this, skip the exact ground state and the statevector self-check (2^n memory).
MAX_EXACT_QUBITS = 25


def _parse_rep_index(param_name: str) -> int:
    """QAOA layer index encoded in a parameter name such as 'γ[1]' (first integer, default 0)."""
    m = re.search(r"(\d+)", param_name)
    return int(m.group(1)) if m else 0


def _extract_true_multipliers(pcirc):
    """Numerically evaluate each gate's ParameterExpression at param=1.0 to get the
    multiplier actually applied at runtime, keyed by parameter name (1.0 after relaxation)."""
    dag = circuit_to_dag(pcirc)
    true_mults: dict[str, float] = {}

    for node in dag.op_nodes():
        if not node.op.params:
            continue

        p0 = node.op.params[0]
        if not isinstance(p0, ParameterExpression) or not p0.parameters:
            continue

        param = list(p0.parameters)[0]

        try:
            mult = float(p0.bind({param: 1.0}))
        except Exception:
            try:
                mult = float(p0.subs({param: 1.0}))
            except Exception:
                continue

        true_mults[param.name] = mult

    return true_mults


def _build_relaxed_name_to_rep(pre_relax_circ):
    """Map each relaxed parameter name ('<mult>*gamma_<i>' / '<mult>*beta_<i>') to its QAOA layer.

    Walks gates in the same order as clapton.relax_qaoa_parameters so the generated
    names match the ones it creates.
    """
    dag = circuit_to_dag(pre_relax_circ)

    gamma_counter, beta_counter = 0, 0
    name_to_rep: dict[str, int] = {}

    for node in dag.op_nodes():
        if not node.op.params:
            continue

        p0 = node.op.params[0]
        if not isinstance(p0, ParameterExpression) or not p0.parameters:
            continue

        original_name = list(p0.parameters)[0].name
        rep = _parse_rep_index(original_name)
        multiplier = float(str(p0).split("*")[0])

        if "β" in original_name or "beta" in original_name:
            relaxed_name = f"{multiplier}*beta_{beta_counter}"
            beta_counter += 1
        elif "γ" in original_name or "gamma" in original_name:
            relaxed_name = f"{multiplier}*gamma_{gamma_counter}"
            gamma_counter += 1
        else:
            continue

        name_to_rep[relaxed_name] = rep

    return name_to_rep


def _validate_problem(card, pred, pred_sel):
    """Validate cardinalities, predicate endpoints, and selectivities."""
    if not isinstance(card, list) or len(card) < 3:
        raise ValueError("card must be a list with at least three positive cardinalities")
    if len(pred) != len(pred_sel):
        raise ValueError("pred and pred_sel must have equal lengths")
    if any(float(value) <= 0 for value in card):
        raise ValueError("all cardinalities must be positive")
    for edge, selectivity in zip(pred, pred_sel):
        if not isinstance(edge, (list, tuple)) or len(edge) != 2:
            raise ValueError(f"predicate must be a pair, got {edge!r}")
        left, right = edge
        if not isinstance(left, int) or not isinstance(right, int):
            raise ValueError(f"predicate endpoints must be integers, got {edge!r}")
        if not (0 <= left < len(card) and 0 <= right < len(card)) or left == right:
            raise ValueError(f"invalid predicate endpoints: {edge!r}")
        if not 0 < float(selectivity) <= 1:
            raise ValueError(f"selectivity must be in (0, 1], got {selectivity!r}")


def build_problem(input_idx: int | None = None, problem_json: str | None = None):
    """Load a bundled or custom problem and build its QUBO.

    Returns (qubo, card, pred, pred_sel, penalty_weight).
    """
    if problem_json:
        with open(problem_json) as handle:
            loaded = json.load(handle)
        try:
            card = loaded["card"]
            pred = loaded["pred"]
            pred_sel = loaded["pred_sel"]
        except KeyError as exc:
            raise ValueError(
                "Custom problem JSON must contain card, pred, and pred_sel"
            ) from exc
        _validate_problem(card, pred, pred_sel)
        qubo, penalty_weight = QUBOGenerator.FORMULATIONS[config.configuration["qubo-formulation"]](
            card,
            pred,
            pred_sel,
        )
        return qubo, card, pred, pred_sel, penalty_weight

    if input_idx is None:
        raise ValueError("Provide either input_idx or problem_json")

    json_path = os.path.join(
        os.path.dirname(__file__),
        f"ExperimentalAnalysis/IBMQ/QPUPerformance/Problems/JSON/{input_idx}_predicates",
    )

    card, pred, pred_sel = ProblemGenerator.get_join_ordering_problem(json_path)

    qubo, penalty_weight = QUBOGenerator.FORMULATIONS[config.configuration["qubo-formulation"]](
        card,
        pred,
        pred_sel,
    )

    _validate_problem(card, pred, pred_sel)
    return qubo, card, pred, pred_sel, penalty_weight


def create_QAOA_circuit(qubo, reps: int = 1):
    """QAOAAnsatz for the Ising form of `qubo` (decomposed once)."""
    op, _ = qubo.to_ising()
    return QAOAAnsatz(op, reps=reps).decompose()


def decompose_circuit(circuit, max_unchanged_repetitions=3):
    """Decompose repeatedly until the depth stops changing `max_unchanged_repetitions` times in a row."""
    unchanged_counter = 0

    while unchanged_counter < max_unchanged_repetitions:
        old_depth = circuit.depth()
        circuit = circuit.decompose()

        if old_depth == circuit.depth():
            unchanged_counter += 1
        else:
            unchanged_counter = 0

    return circuit


def build_vanilla_spiq_objects(qubo, reps: int):
    """Build everything the Clifford search needs from the QUBO.

    Returns (op, ising_offset, qaoa_ansatz, pcirc_new, stim_circ, param_map,
    angle_multipliers, name_to_rep) where pcirc_new is the relaxed per-gate
    circuit and stim_circ its parametrized Clifford twin.
    """
    op, ising_offset = qubo.to_ising()

    circuit = create_QAOA_circuit(qubo, reps=reps)
    qaoa_ansatz = decompose_circuit(circuit)

    modified_circ = modify_circuit(qaoa_ansatz)
    print("Length of modified_circ:", len(modified_circ))

    pcirc = transform_to_allowed_gates(modified_circ)

    name_to_rep = _build_relaxed_name_to_rep(pcirc)

    observed_reps = set(name_to_rep.values())
    expected_reps = set(range(reps))

    if observed_reps != expected_reps:
        raise RuntimeError(
            "Rep-index extraction from relaxed parameters did not match the "
            f"expected QAOA layers. Expected {sorted(expected_reps)}, got "
            f"{sorted(observed_reps)}. This usually means the original QAOA "
            "parameter names do not match the regex in `_parse_rep_index`."
        )

    pcirc_new, _, angle_multipliers = relax_qaoa_parameters(pcirc)

    stim_circ = qiskit_to_stim(pcirc_new)
    param_map = generate_qiskit_param_map(pcirc_new)
    stim_circ.define_parameter_map(param_map)

    return (
        op,
        ising_offset,
        qaoa_ansatz,
        pcirc_new,
        stim_circ,
        param_map,
        angle_multipliers,
        name_to_rep,
    )


def _clifford_to_vanilla_initial_point(
    ks_best,
    pcirc,
    angle_multipliers,
    qaoa_ansatz,
    name_to_rep,
):
    """Collapse per-gate Clifford angles into one (gamma, beta) pair per QAOA layer.

    theta = (k*pi/2) / mult uses the *signed* original multiplier so the vanilla
    Rz(mult*gamma) reproduces the chosen Clifford rotation; per-layer angles are
    averaged. Returned in qaoa_ansatz.parameters order.
    """
    ordered_names = [p.name for p in pcirc.parameters]
    vanilla_params = qaoa_ansatz.parameters
    reps = max(1, len(vanilla_params) // 2)

    gamma_per_rep: list[list[float]] = [[] for _ in range(reps)]
    beta_per_rep: list[list[float]] = [[] for _ in range(reps)]

    for i, name in enumerate(ordered_names):
        k = int(ks_best[i])
        angle = k * np.pi / 2.0
        mult = angle_multipliers.get(name, 1.0)

        theta = angle / mult if mult != 0 else 0.0

        rep = name_to_rep.get(name, 0)
        if rep >= reps:
            continue

        if "gamma" in name:
            gamma_per_rep[rep].append(theta)
        elif "beta" in name:
            beta_per_rep[rep].append(theta)

    gamma_avg = [float(np.mean(g)) if g else 0.0 for g in gamma_per_rep]
    beta_avg = [float(np.mean(b)) if b else 0.0 for b in beta_per_rep]

    initial_point = []

    for p in vanilla_params:
        pname = p.name
        rep = _parse_rep_index(pname)
        rep = rep if rep < reps else 0

        if "γ" in pname or "gamma" in pname.lower():
            initial_point.append(gamma_avg[rep])
        elif "β" in pname or "beta" in pname.lower():
            initial_point.append(beta_avg[rep])
        else:
            initial_point.append(0.0)

    return initial_point


def _ks_to_relaxed_point(ks, relaxed_param_names, applied_multipliers):
    """Per-gate angles for the relaxed pcirc: theta_i = (k_i * pi/2) / applied multiplier."""
    point = []
    for i, name in enumerate(relaxed_param_names):
        applied_mult = applied_multipliers.get(name, 1.0)
        point.append(0.0 if applied_mult == 0 else (int(ks[i]) * np.pi / 2.0) / applied_mult)
    return point


def _hamming(a, b):
    """Number of gates whose Clifford angle k_i differs between two k-vectors."""
    return sum(x != y for x, y in zip(a, b))


def _select_diverse(cands, n, energy_window):
    """Pick up to n spread-out multi-start points from scored Clifford candidates.

    cands: dicts with ks (k-vector), src (GA id), energy (Ising), state (canonical
    stabilizer key). The first dict is the global best and is always returned first.
      1. keep one k-vector per distinct quantum state (the lowest-energy one), so
         different k-vectors that prepare the same state do not waste a start;
      2. keep states with energy <= E_best + energy_window * |E_best|;
      3. greedy max-min: repeatedly add the state whose smallest Hamming distance
         to the already-picked ones is largest (ties -> lower energy).
    Returns (picked, n_distinct_states, n_in_window); each picked dict gains
    min_hamming (None for the first pick).
    """
    by_state = {}
    for c in sorted(cands, key=lambda c: c["energy"]):  # stable: the best stays first on ties
        by_state.setdefault(c["state"], c)
    states = list(by_state.values())
    e_best = states[0]["energy"]
    window = [c for c in states if c["energy"] <= e_best + energy_window * abs(e_best)]

    picked = [dict(window[0], min_hamming=None)]
    rest = window[1:]
    while rest and len(picked) < n:
        dist = {id(c): min(_hamming(c["ks"], p["ks"]) for p in picked) for c in rest}
        nxt = max(rest, key=lambda c: (dist[id(c)], -c["energy"]))
        picked.append(dict(nxt, min_hamming=dist[id(nxt)]))
        rest.remove(nxt)
    return picked, len(states), len(window)


def run_spiq_initialization(
    qubo,
    reps: int,
    n_gens: int,
    n_proc: int = 32,
    n_starts: int = 4,
    n_rounds: int = 1,
    err: float = None,
    out_file: str = None,
    n_candidates: int = 1,
    energy_window: float = 0.25,
    seed: int = 0,
    verify_qiskit_statevector: bool = True,
):
    """Run the clapton Clifford-space GA and convert its best point into QAOA initial points.

    Args:
        qubo: join-ordering QuadraticProgram.
        reps: QAOA depth p.
        n_gens: GA generation budget (half is passed to claptonize as `budget`).
        n_proc, n_starts, n_rounds: claptonize parallelism / restarts.
        err: optional depolarizing error rate (p1=err, p2=10*err) for a noisy search.
        out_file: trace file for the GA generations.
        n_candidates: how many spread-out Clifford points to export as QAOA starts
            (see _select_diverse).
        energy_window: candidates must satisfy E <= E_best + energy_window * |E_best|.
        seed: base seed; parallel GA m uses seed + m.
        verify_qiskit_statevector: validate the exported point with dense simulation.

    Returns:
        dict with initial_point (2*reps angles), relaxed_initial_point (one angle per
        pcirc gate), pcirc, energy_best (Ising scale), energy_best_qubo, ising_offset, ks_best_raw, ...
    """
    (
        op,
        ising_offset,
        qaoa_ansatz,
        pcirc,
        stim_circ,
        param_map,
        angle_multipliers,
        name_to_rep,
    ) = build_vanilla_spiq_objects(qubo, reps=reps)

    print("Length of stim_circ:", len(stim_circ.gates))

    # Qiskit 0.45 returns SparsePauliOp directly; older releases wrapped it in
    # a PauliSumOp with a ``primitive`` attribute.
    pauli_op = getattr(op, "primitive", op)
    # clapton expects Pauli strings with qubit 0 first; qiskit labels are qubit 0 last.
    paulis = pauli_op.paulis.to_labels()
    coeffs = pauli_op.coeffs.real
    reversed_paulis = [p[::-1] for p in paulis]

    if err is not None:
        nm = GateGeneralDepolarizationModel(p1=err, p2=10 * err)
        stim_circ.add_depolarization_model(nm)

    (
        ks_best,
        noisy_energy_best,
        energy_best,
        best_cafqa_gen_params,
        best_cafqa_gen_fitness,
        pool_xs,
        pool_src,
    ) = claptonize(
        reversed_paulis,
        coeffs,
        stim_circ,
        n_proc=n_proc,
        n_starts=n_starts,
        n_rounds=n_rounds,
        callback=None,
        budget=n_gens // 2,
        out_file=out_file,
        seed=seed,
    )

    stim_circ.assign(ks_best)

    energy_best_ising = float(energy_best)
    energy_best_qubo = float(energy_best_ising + ising_offset)

    print("Ks Best: ", ks_best)
    print("Energy Best Ising: ", energy_best_ising)
    print("Ising offset: ", float(ising_offset))
    print("Energy Best QUBO / offset-adjusted: ", energy_best_qubo)
    print("Length of pcirc:", len(pcirc))

    applied_multipliers = _extract_true_multipliers(pcirc)

    n_differ = sum(
        1
        for name in angle_multipliers
        if name in applied_multipliers
        and abs(angle_multipliers[name] - applied_multipliers[name]) > 1e-9
    )

    print(
        f"[diag] applied (pcirc) vs original (name-encoded) multipliers differ "
        f"on {n_differ}/{len(angle_multipliers)} gates -- expected when "
        f"relax_qaoa_parameters hoists the coeff into the parameter name."
    )

    initial_point = _clifford_to_vanilla_initial_point(
        ks_best,
        pcirc,
        angle_multipliers,
        qaoa_ansatz,
        name_to_rep,
    )

    expected_len = 2 * reps
    if len(initial_point) != expected_len:
        raise ValueError(
            f"Expected vanilla QAOA initial point of length {expected_len}, "
            f"but got {len(initial_point)}"
        )

    relaxed_param_names = [p.name for p in pcirc.parameters]

    # Relaxed pcirc applies Rz(1.0 * theta), so theta_i = k_i * pi/2 exactly.
    relaxed_initial_point = _ks_to_relaxed_point(ks_best, relaxed_param_names, applied_multipliers)

    # Multi-start set: the global best first, then spread-out points from the
    # pool of every GA's elite and per-generation bests (see _select_diverse).
    def _score(ks, src):
        # Ising energy exactly as claptonize scores x_best; loss_func also leaves
        # the noiseless stim snapshot of `ks` behind, which identifies its state.
        energy = float(loss_func(ks, reversed_paulis, coeffs, stim_circ, return_sublosses=True)[2])
        sim = stim.TableauSimulator()
        sim.do(stim_circ.circ_snapshot_noiseless)
        state = tuple(str(g) for g in sim.canonical_stabilizers())
        return {"ks": ks, "src": src, "energy": energy, "state": state}

    best_key = tuple(int(k) for k in ks_best)
    pool = {best_key: None}  # k-vector -> first source GA; the global best goes first
    for x, src in zip(pool_xs, pool_src):
        key = tuple(int(v) for v in x)
        if pool.get(key) is None:
            pool[key] = int(src)

    if n_candidates <= 1:
        picked = [{"ks": list(best_key), "src": pool[best_key], "energy": energy_best_ising, "min_hamming": None}]
        n_states = n_window = None
    else:
        picked, n_states, n_window = _select_diverse(
            [_score(list(key), src) for key, src in pool.items()], n_candidates, energy_window)
    stim_circ.assign(ks_best)

    candidate_ks = [c["ks"] for c in picked]
    candidate_energies = [c["energy"] for c in picked]
    relaxed_initial_points = [
        [float(v) for v in _ks_to_relaxed_point(ks, relaxed_param_names, applied_multipliers)]
        for ks in candidate_ks
    ]
    diversity = {
        "pool_size": len(pool),
        "pool_distinct_states": n_states,
        "pool_in_energy_window": n_window,
        "candidate_min_hamming": [c["min_hamming"] for c in picked],
        "candidate_source_ga": [c["src"] for c in picked],
    }
    print(
        f"[multi-start] {len(candidate_ks)} SPIQ candidates from a pool of {len(pool)} k-vectors "
        f"({n_states} distinct states, {n_window} within the energy window); "
        f"Ising energies: {candidate_energies}; min Hamming to earlier picks: "
        f"{diversity['candidate_min_hamming']}; source GAs: {diversity['candidate_source_ga']}"
    )

    verification = {
        "status": "skipped",
        "reason": "disabled by --skip-statevector-verification",
    }
    if verify_qiskit_statevector:
        try:
            if pcirc.num_qubits > MAX_EXACT_QUBITS:
                raise RuntimeError(f"{pcirc.num_qubits} qubits is too many for a statevector")
            from qiskit.quantum_info import Statevector

            def _ising_expectation(theta_vec):
                bound = pcirc.assign_parameters(
                    {p: float(v) for p, v in zip(pcirc.parameters, theta_vec)},
                    inplace=False,
                )
                sv = Statevector.from_instruction(bound)
                return float(np.real(sv.expectation_value(op)))

            e_qiskit_ising = _ising_expectation(relaxed_initial_point)
            e_qiskit_qubo = float(e_qiskit_ising + ising_offset)
            rel_err = abs(e_qiskit_ising - energy_best_ising) / max(
                abs(energy_best_ising),
                1e-9,
            )

            print(
                f"[diag] stim energy_best Ising = {energy_best_ising:.6f}; "
                f"qiskit Statevector <H>_Ising at relaxed_initial_point = "
                f"{e_qiskit_ising:.6f}; "
                f"qiskit Statevector <H>_QUBO = {e_qiskit_qubo:.6f}; "
                f"offset = {float(ising_offset):.6f}; "
                f"rel_err = {rel_err:.3e}"
            )

            if rel_err > 1e-4:
                print(
                    "[diag] ERROR: qiskit pcirc does not reproduce stim's "
                    "Clifford state. Per-gate details (first 20):"
                )
                for i, name in enumerate(relaxed_param_names[:20]):
                    print(
                        f"    [{i:3d}] name={name!r:40s} "
                        f"applied_mult={applied_multipliers.get(name, 1.0):+.4f} "
                        f"original_mult={angle_multipliers.get(name, 1.0):+.4f} "
                        f"k={int(ks_best[i])} "
                        f"theta={relaxed_initial_point[i]:+.4f}"
                    )
                raise ValueError(
                    "SPIQ/Qiskit statevector verification exceeded the "
                    f"relative-error tolerance: {rel_err:.3e} > 1.000e-04"
                )

            verification = {
                "status": "passed",
                "relative_error": float(rel_err),
                "relative_error_tolerance": 1e-4,
                "qiskit_ising_energy": e_qiskit_ising,
                "qiskit_qubo_energy": e_qiskit_qubo,
            }
        except Exception as exc:
            raise RuntimeError(
                "SPIQ/Qiskit statevector verification failed; use "
                "--skip-statevector-verification only when this dense check "
                "is intentionally infeasible"
            ) from exc
    else:
        print(
            "[diag] statevector verification explicitly skipped by "
            "--skip-statevector-verification."
        )

    neg_mults = {
        name: angle_multipliers[name]
        for name in relaxed_param_names
        if angle_multipliers.get(name, 0.0) < 0
    }

    print(
        f"original angle_multipliers (used for vanilla conversion only): "
        f"{len(angle_multipliers)} gates, {len(neg_mults)} with negative sign."
    )

    print(
        "Vanilla QAOA initial point (in qaoa_ansatz.parameters order): ",
        initial_point,
    )

    for rep_idx in range(reps):
        rep_slice = [
            float(v)
            for v, p in zip(initial_point, qaoa_ansatz.parameters)
            if _parse_rep_index(p.name) == rep_idx
        ]
        print(f"  rep {rep_idx}: {rep_slice}")

    print(
        f"Relaxed per-gate initial point: {len(relaxed_initial_point)} angles "
        "(use with pcirc, not qaoa_ansatz)"
    )

    return {
        "initial_point": initial_point,
        "relaxed_initial_point": [float(v) for v in relaxed_initial_point],
        "relaxed_param_names": relaxed_param_names,
        "pcirc": pcirc,

        # Raw Ising-scale energy from SPIQ/CAFQA.
        # Keep this as `energy_best` because IBMQExperiments.py sanity check
        # expects this field to be Ising-scale and compares QUBO - offset to it.
        "energy_best": energy_best_ising,

        # QUBO-scale value, comparable against energy_per_iteration CSVs from
        # the SPIQ-mode IBMQ flow because that path evaluates qubo.objective.
        "energy_best_qubo": energy_best_qubo,
        "ising_offset": float(ising_offset),

        "noisy_energy_best": None if noisy_energy_best is None else float(noisy_energy_best),
        "best_cafqa_gen_fitness": (
            None
            if best_cafqa_gen_fitness is None
            else [float(v) for v in best_cafqa_gen_fitness]
            if isinstance(best_cafqa_gen_fitness, (list, np.ndarray))
            else float(best_cafqa_gen_fitness)
        ),
        "ks_best_raw": [int(k) for k in ks_best],
        "relaxed_initial_points": relaxed_initial_points,
        "candidate_energies": candidate_energies,
        "candidate_ks": candidate_ks,
        "statevector_verification": verification,
        **diversity,
    }


def evaluate_exact_ground_state_energy(qubo):
    """
    Compute theoretical ground-state energy for the join-ordering QUBO.

    Returns:
        exact Ising-scale energy, QUBO-scale energy, and Ising offset.
    """
    op, offset = qubo.to_ising()

    solver = NumPyMinimumEigensolver()
    result = solver.compute_minimum_eigenvalue(op)

    exact_ising_energy = float(result.eigenvalue.real)
    exact_qubo_energy = exact_ising_energy + float(offset)

    print("\n===== EXACT GROUND STATE ENERGY =====")
    print("Exact ground-state energy, Ising scale:", exact_ising_energy)
    print("Ising/QUBO offset:", float(offset))
    print("Exact ground-state energy, QUBO scale:", exact_qubo_energy)
    print("=====================================\n")

    return {
        "exact_ising_energy": exact_ising_energy,
        "ising_offset": float(offset),
        "exact_qubo_energy": exact_qubo_energy,
    }


def main():
    """CLI entry point: run SPIQ for one problem and write JSON + QPY + trace outputs."""
    parser = argparse.ArgumentParser()

    parser.add_argument("--input_idx", type=int, default=0, help="Problem index")
    parser.add_argument(
        "--problem-json",
        help="Custom JSON with card, pred, and pred_sel; overrides --input_idx",
    )
    parser.add_argument(
        "--label",
        help="Stable output label for a custom problem (defaults to its filename stem)",
    )
    parser.add_argument("--reps", type=int, default=1, help="QAOA reps / p")
    parser.add_argument("--n_gens", type=int, default=200, help="SPIQ generation budget")
    parser.add_argument("--n_proc", type=int, default=32, help="Number of processes for SPIQ")
    parser.add_argument("--n_starts", type=int, default=4,
                        help="Number of independent parallel GA searches (each explores its own region)")
    parser.add_argument("--n_rounds", type=int, default=1, help="Number of SPIQ rounds")
    parser.add_argument("--err", type=float, default=None, help="Optional depolarization error")
    parser.add_argument("--n_candidates", type=int, default=1, help="Spread-out SPIQ points to export as QAOA starts")
    parser.add_argument("--energy_window", type=float, default=0.25,
                        help="Multi-start candidates must have E <= E_best + energy_window*|E_best| (Ising)")
    parser.add_argument("--seed", type=int, default=0, help="Base GA seed; parallel GA m uses seed + m")
    parser.add_argument(
        "--skip-exact-ground-state",
        action="store_true",
        help="Skip the exponential exact QUBO ground-state reference (for larger workloads).",
    )
    parser.add_argument(
        "--skip-statevector-verification",
        action="store_true",
        help="Skip the optional dense CPU statevector sanity check of the SPIQ point.",
    )

    parser.add_argument(
        "--out_dir",
        type=str,
        default="spiq_init_outputs",
        help="Directory for SPIQ output files",
    )

    args = parser.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)

    qubo, card, pred, pred_sel, penalty_weight = build_problem(
        input_idx=None if args.problem_json else args.input_idx,
        problem_json=args.problem_json,
    )

    exact_ground_state = (
        None if args.skip_exact_ground_state else evaluate_exact_ground_state_energy(qubo)
    )

    shape_suffix = f"{len(card)}rel_{len(pred)}pred"
    if args.problem_json:
        default_label = os.path.splitext(os.path.basename(args.problem_json))[0]
        label = args.label or default_label
        safe_label = re.sub(r"[^A-Za-z0-9_.-]+", "_", label)
        base_stub = f"{safe_label}_reps{args.reps}_{shape_suffix}"
    else:
        base_stub = f"input{args.input_idx}_reps{args.reps}_{shape_suffix}"

    out_file = os.path.join(
        args.out_dir,
        f"spiq_trace_{base_stub}.txt",
    )

    result = run_spiq_initialization(
        qubo=qubo,
        reps=args.reps,
        n_gens=args.n_gens,
        n_proc=args.n_proc,
        n_starts=args.n_starts,
        n_rounds=args.n_rounds,
        err=args.err,
        out_file=out_file,
        n_candidates=args.n_candidates,
        energy_window=args.energy_window,
        seed=args.seed,
        verify_qiskit_statevector=not args.skip_statevector_verification,
    )

    json_out = os.path.join(
        args.out_dir,
        f"spiq_initial_point_{base_stub}.json",
    )

    pcirc_qpy = os.path.join(
        args.out_dir,
        f"spiq_pcirc_{base_stub}.qpy",
    )

    with open(pcirc_qpy, "wb") as fqpy:
        qpy_dump(result["pcirc"], fqpy)

    with open(pcirc_qpy, "rb") as fqpy:
        pcirc_qpy_sha256 = hashlib.sha256(fqpy.read()).hexdigest()

    payload = {
        "input_idx": args.input_idx if not args.problem_json else None,
        "reps": args.reps,
        "n_gens": args.n_gens,
        "problem_input": {
            "input_idx": args.input_idx if not args.problem_json else None,
            "source": args.problem_json or (
                f"ExperimentalAnalysis/IBMQ/QPUPerformance/Problems/JSON/"
                f"{args.input_idx}_predicates"
            ),
            "num_relations": len(card),
            "num_predicates": len(pred),
            "card": card,
            "pred": [list(p) for p in pred],
            "pred_sel": pred_sel,
            "penalty_weight": float(penalty_weight),
            "formulation": config.configuration["qubo-formulation"],
        },
        "initial_point": result["initial_point"],
        "relaxed_initial_point": result["relaxed_initial_point"],
        "relaxed_param_names": result["relaxed_param_names"],
        "pcirc_qpy": os.path.basename(pcirc_qpy),
        "pcirc_qpy_sha256": pcirc_qpy_sha256,

        # Raw Ising value. Keep for IBMQExperiments.py sanity check.
        "energy_best": result["energy_best"],

        # Offset-adjusted QUBO value. Use this when comparing to IBMQ
        # energy_per_iteration CSV values from the SPIQ-mode flow.
        "energy_best_qubo": result["energy_best_qubo"],
        "ising_offset": result["ising_offset"],

        "noisy_energy_best": result["noisy_energy_best"],
        "best_cafqa_gen_fitness": result["best_cafqa_gen_fitness"],
        "ks_best_raw": result["ks_best_raw"],
        # Multi-start set (index 0 == relaxed_initial_point), best first then spread-out picks.
        "relaxed_initial_points": result["relaxed_initial_points"],
        "candidate_energies": result["candidate_energies"],
        "candidate_ks": result["candidate_ks"],
        "seed": args.seed,
        "n_starts": args.n_starts,
        "energy_window": args.energy_window,
        **{k: result[k] for k in ("pool_size", "pool_distinct_states", "pool_in_energy_window",
                                  "candidate_min_hamming", "candidate_source_ga")},
        "spiq_trace_file": out_file,
        "exact_ground_state": exact_ground_state,
        "exact_ground_state_skipped": bool(args.skip_exact_ground_state),
        "qiskit_statevector_verification_skipped": bool(args.skip_statevector_verification),
        "qiskit_statevector_verification": result["statevector_verification"],
    }

    with open(json_out, "w") as f:
        json.dump(payload, f, indent=2)

    print("\n===== SPIQ INITIALIZATION COMPLETE =====")
    print(f"Input source         : {args.problem_json or args.input_idx}")
    print(f"Reps                 : {args.reps}")
    print(f"Best energy Ising    : {result['energy_best']}")
    print(f"Ising offset         : {result['ising_offset']}")
    print(f"Best energy QUBO     : {result['energy_best_qubo']}")
    print(f"SPIQ trace file      : {out_file}")
    print(f"JSON output          : {json_out}")
    print(f"Relaxed pcirc (QPY)  : {pcirc_qpy}")

    print("\nVanilla QAOA initial point (2*reps angles):\n")
    print(result["initial_point"])

    print(
        f"\nRelaxed per-gate initial point "
        f"({len(result['relaxed_initial_point'])} angles, one per relaxed gate):"
    )
    print(result["relaxed_initial_point"])
    print("========================================\n")


if __name__ == "__main__":
    main()
