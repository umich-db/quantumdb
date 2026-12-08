# JOB inputs for the new QAOA formulation

The JSON files in this directory are measured inputs for
`QUBOGenerator.generate_qaoa_qubo_left_deep` (the `qaoa` formulation).  They
were generated from the official JOB SQL files in `../queries/` and the
official IMDb CSV archive.

Each ready file contains:

- `card`: filtered base-relation cardinalities;
- `pred`: one edge per distinct equality predicate; exact repeated SQL
  equalities (including reversed repeats) are removed, while different column
  equalities on the same relation pair are retained;
- `pred_sel`: the corresponding filtered pairwise join selectivity;
- `num_qubits = R * (R - 2)`.

All 25 instances are ready. `5a` and `5b` contain respectively one and two
measured zero-row pair joins. The raw zeros remain in
`pairwise_join_rows`; only the logarithmic formulation input uses a documented
one-row floor, recorded in `qubo_pairwise_join_rows` and
`cardinality_floor_adjustments`.

JOB `32a` and `32b` repeat the exact clause `mk.movie_id = t1.id` in the SQL.
The translator applies that equality once, matching SQL's idempotent semantics
and Hanwen Liu et al.'s released relation-pair statistics.

Expected qubit counts are 8 for the three 4-relation queries, 15 for the
twenty 5-relation queries, and 24 for the two 6-relation queries (`32a`,
`32b`).

The files are checked-in generated artifacts so reviewers can audit the exact
25 inputs consumed by the experiment. Regenerate them with the command in the
parent directory's README.

`../decode_qaoa_inputs.py --exact-model` runs the repository's QAOA decoder
against the classical model-optimum bitstring for every ready input. This is a
decoder/encoding consistency check; it is not an optimizer run or a claim that
QAOA returns the optimum with probability one.
