"""Check Postprocessing.plan_quality on P1-P3, both formulations (classical, no circuit simulation).

0. Vectorised plan_quality == the original per-pattern loop (random distributions, n <= 12).
1. Uniform distribution: p_valid == (R!/2) / 2^(R(R-2)) (one encoding per left-deep order; the first two commute).
2. QUBO ground state (brute force): new formulation must decode as a valid, optimal plan; old is reported.

Run in the container:  python3 test_plan_quality.py
"""
import contextlib, io
from math import factorial
import numpy as np
import Scripts.Postprocessing as P
import Scripts.ProblemGenerator as G, Scripts.QUBOGenerator as Q


def reference(probabilities, card, pred, pred_sel):
    """The original per-pattern loop; the vectorised plan_quality must match it exactly."""
    from itertools import permutations
    R, J = len(card), len(card) - 2
    m = R * J
    pred = [tuple(p) for p in pred]
    marginal = np.bincount(np.arange(len(probabilities)) & ((1 << m) - 1), weights=probabilities, minlength=1 << m)
    card_dict = {}
    cost = lambda order: P.get_costs_for_leftdeep_tree(list(order), card, pred, pred_sel, card_dict)
    optimal = min(cost(o) for o in permutations(range(R)))
    weights = np.arange(J, 0, -1)
    out = {"p_valid": 0.0, "p_optimal_raw": 0.0, "p_optimal_fallback": 0.0, "expected_cost_ratio_fallback": 0.0}
    for pattern, p in enumerate(marginal):
        if p == 0:
            continue
        v = np.array([(pattern >> k) & 1 for k in range(m)]).reshape(R, J)
        if all(v[:, j].sum() == j + 2 for j in range(J)) and (v[:, 1:] >= v[:, :-1]).all():
            out["p_valid"] += p
        score = v @ weights
        raw = P.get_raw_join_order(score)
        repaired = P.postprocess_join_order(raw, score, R, pred)
        out["p_optimal_raw"] += p * np.isclose(cost(raw), optimal)
        fallback_cost = cost(repaired)
        out["p_optimal_fallback"] += p * np.isclose(fallback_cost, optimal)
        out["expected_cost_ratio_fallback"] += p * fallback_cost / optimal
    return out

rng = np.random.default_rng(0)
for i in range(3):
    card, pred, sel = G.get_join_ordering_problem(f"ExperimentalAnalysis/IBMQ/QPUPerformance/Problems/JSON/{i}_predicates")
    R = len(card)
    for f in ("qaoa", "q2o"):
        with contextlib.redirect_stdout(io.StringIO()):
            qubo, _ = Q.FORMULATIONS[f](card, pred, sel)
        n = qubo.get_num_vars()
        uniform = P.plan_quality(np.full(2 ** n, 2.0 ** -n), card, pred, sel)
        if n <= 12:  # vectorised == original loop on a random distribution
            dist = rng.dirichlet(np.ones(2 ** n))
            new, old = P.plan_quality(dist, card, pred, sel), reference(dist, card, pred, sel)
            assert all(np.isclose(new[k], old[k], rtol=1e-12, atol=1e-15) for k in old), (i, f, new, old)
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
