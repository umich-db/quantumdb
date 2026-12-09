"""Zero cardinalities/selectivities: both formulations reject them, and the clamped problem builds a valid QUBO.

Classical only (brute force over 2^8 / 2^12 states). Run from base/:  python3 test_zero_cardinality.py
"""
import contextlib, io, itertools
import numpy as np
import Scripts.Postprocessing as P
import Scripts.ProblemGenerator as G
import Scripts.QUBOGenerator as Q

# 4-table chain; the 1-2 join is empty (measured selectivity 0), table 3 is empty after filtering.
card, pred, sel = [1000, 500, 200, 0], [(0, 1), (1, 2), (2, 3)], [0.01, 0.0, 0.05]

for f, build in Q.FORMULATIONS.items():
    for c, s in ((card, [0.01, 0.01, 0.05]), ([1000, 500, 200, 50], sel)):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                build(c, pred, s)
            raise AssertionError(f"{f} accepted a zero input: {c} {s}")
        except ValueError:
            pass

card_c, sel_c = G.clamp_to_one_row(card, pred, sel)
assert card_c == [1000, 500, 200, 1] and sel_c == [0.01, 1 / (500 * 200), 0.05], (card_c, sel_c)

R, J = len(card_c), len(card_c) - 2
plans = list(itertools.permutations(range(R)))
cost = lambda o: P.get_costs_for_leftdeep_tree(list(o), card_c, pred, sel_c, {})
optimal = min(map(cost, plans))
for f, build in Q.FORMULATIONS.items():
    with contextlib.redirect_stdout(io.StringIO()):
        qubo, _ = build(card_c, pred, sel_c)
    obj = qubo.objective
    lin, quad = obj.linear.to_array(), obj.quadratic.to_array()
    assert np.isfinite(lin).all() and np.isfinite(quad).all() and np.isfinite(obj.constant), f
    n = qubo.get_num_vars()
    X = ((np.arange(2 ** n)[:, None] >> np.arange(n)) & 1).astype(float)
    E = obj.constant + X @ lin + np.einsum("ij,jk,ik->i", X, quad, X)
    ground = np.zeros(2 ** n); ground[np.argmin(E)] = 1
    q = P.plan_quality(ground, card_c, pred, sel_c)
    print(f"{f:4} n={n:2}: ground state valid={q['p_valid']:.0f} optimal_fallback={q['p_optimal_fallback']:.0f}")
    if f == "qaoa":
        assert q["p_valid"] == 1 and q["p_optimal_raw"] == 1, q
print("all ok")
