"""Check Postprocessing.plan_quality on P1-P3, both formulations (classical, no circuit simulation).

1. Uniform distribution: p_valid == (R!/2) / 2^(R(R-2)) (one encoding per left-deep order; the first two commute).
2. QUBO ground state (brute force): new formulation must decode as a valid, optimal plan; old is reported.

Run in the container:  python3 test_plan_quality.py
"""
import contextlib, io
from math import factorial
import numpy as np
import Scripts.Postprocessing as P
import Scripts.ProblemGenerator as G, Scripts.QUBOGenerator as Q

for i in range(3):
    card, pred, sel = G.get_join_ordering_problem(f"ExperimentalAnalysis/IBMQ/QPUPerformance/Problems/JSON/{i}_predicates")
    R = len(card)
    for f in ("qaoa", "q2o"):
        with contextlib.redirect_stdout(io.StringIO()):
            qubo, _ = Q.FORMULATIONS[f](card, pred, sel)
        n = qubo.get_num_vars()
        uniform = P.plan_quality(np.full(2 ** n, 2.0 ** -n), card, pred, sel)
        assert np.isclose(uniform["p_valid"], factorial(R) / 2 / 2 ** (R * (R - 2))), (i, f, uniform)
        X = ((np.arange(2 ** n)[:, None] >> np.arange(n)) & 1).astype(float)
        obj = qubo.objective
        E = obj.constant + X @ obj.linear.to_array() + np.einsum("ij,jk,ik->i", X, obj.quadratic.to_array(), X)
        ground = np.zeros(2 ** n)
        ground[np.argmin(E)] = 1.0
        g = P.plan_quality(ground, card, pred, sel)
        if f == "qaoa":
            assert g["p_valid"] == 1 and g["p_optimal_raw"] == 1, (i, g)
        print(f"P{i+1} {f:4} n={n:2}: uniform p_valid={uniform['p_valid']:.4f} p_opt={uniform['p_optimal_fallback']:.3f}; "
              f"ground state valid={g['p_valid']:.0f} optimal_raw={g['p_optimal_raw']:.0f} optimal_fallback={g['p_optimal_fallback']:.0f}")
print("all ok")
