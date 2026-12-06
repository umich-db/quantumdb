"""Check that the vectorised QUBO energy in IBMQExperiments matches qubo.objective.evaluate, P1-P5, both formulations.

Run in the container (classical only, no simulation):  python3 test_vectorised_energy.py
"""
import contextlib, io, sys, time
import numpy as np

sys.argv = [sys.argv[0]]  # IBMQExperiments parses argv at import
import IBMQExperiments as E
import Scripts.ProblemGenerator as G, Scripts.QUBOGenerator as Q

rng = np.random.default_rng(0)
for i in range(5):
    card, pred, sel = G.get_join_ordering_problem(f"ExperimentalAnalysis/IBMQ/QPUPerformance/Problems/JSON/{i}_predicates")
    for f in ("qaoa", "q2o"):
        with contextlib.redirect_stdout(io.StringIO()):
            qubo, _ = Q.FORMULATIONS[f](card, pred, sel)
        n = qubo.get_num_vars()
        # qiskit-style keys (qubit 0 rightmost), one with a register space, random counts
        counts = {"".join(map(str, rng.integers(0, 2, n))): int(c) for c in rng.integers(1, 50, 2000)}
        counts[" ".join(["0" * (n // 2), "1" * (n - n // 2)])] = 7
        t = time.time()
        old = {b: qubo.objective.evaluate([int(ch) for ch in b.replace(" ", "")[::-1]]) for b in counts}
        t_old = time.time() - t
        shots = sum(counts.values())
        old_mean = sum(c / shots * old[b] for b, c in counts.items())
        t = time.time()
        samples = E._counts_to_samples(counts, qubo)
        new_mean = E._evaluate_expected_qubo_energy(counts, qubo)
        t_new = time.time() - t
        for s, b in zip(samples, counts):
            assert s["x"] == [int(ch) for ch in b.replace(" ", "")[::-1]]
            assert abs(s["fval"] - old[b]) < 1e-9, (i, f, b)
        assert abs(new_mean - old_mean) < 1e-9
        print(f"P{i+1} {f:4} n={n:2}: ok, {len(counts)} bitstrings, loop {t_old:.2f}s vs vectorised {t_new:.3f}s")
print("all ok")
