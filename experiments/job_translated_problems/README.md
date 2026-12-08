# JOB translated problems

This directory contains a small, dependency-free SQL-to-graph prototype for the Join Order Benchmark (JOB).

The prototype intentionally keeps SQL translation separate from database statistics. For query `3a`,
`3a/translation_measured.json` records statistics measured from the official IMDb archive rather than
guessed from SQL text. The measured `card` values are filtered base-table cardinalities. Each `pred_sel`
is the corresponding filtered pairwise equality-join count divided by the product of the two filtered
cardinalities. This is the same independent-selectivity model consumed by the repository's cost code;
it is useful for comparing candidate join orders, but should not be confused with a full correlated
cardinality estimator.

For join-order quality, enumerate all left-deep permutations and report:

* modeled cost (lower is better),
* approximation ratio (`candidate_cost / optimal_cost`),
* relative regret (`(candidate_cost - optimal_cost) / optimal_cost`), and
* rank among all permutations (ties are retained).

## Left-deep enumeration

For an order such as `k -> mk -> mi -> t`, the execution tree is left-deep:

```text
(((k JOIN mk) JOIN mi) JOIN t)
```

The implementation enumerates every permutation of the relation IDs. For each
prefix, it multiplies the filtered cardinalities of the relations in that
prefix and applies every join selectivity whose edge is fully contained in the
prefix. The modeled cost is the sum of the intermediate prefix cardinalities
(excluding the final result). The lowest-cost permutation is the model
baseline; it is then rendered as a nested `Leading(...)` hint for PostgreSQL.

The checked-in SQL files `3a/query.sql`, `3b/query.sql`, and `3c/query.sql`
are the official JOB queries from the
[gregrahn/join-order-benchmark](https://github.com/gregrahn/join-order-benchmark)
repository. Filtered CSVs, measured statistics, and timing outputs remain
outside Git.

The measured 3a query returns 206 rows on the official archive. Its best modeled orders are
`k -> mk -> mi -> t` and `mk -> k -> mi -> t`, with cost `14703.0936` under the repository model.

## New-formulation JOB inputs

`run_job_qaoa_translation.py` converts the 25 official JOB queries (1a--1d,
2a--2d, 3a--3c, 4a--4c, 5a--5c, 6a--6f, 32a--32b) into measured inputs for
the new `qaoa` formulation.  The generated files are in `qaoa_inputs/` and
the corresponding SQL files are in `queries/`.  The command is:

```bash
python run_job_qaoa_translation.py \
  --data /path/to/imdb \
  --schema /path/to/imdb/schematext.sql \
  --queries queries \
  --out qaoa_inputs
```

The conversion produces 25 ready inputs (3 queries with 8 qubits, 20 with 15
qubits, and 2 with 24 qubits).  Because the formulation logarithmically encodes
cardinalities, it applies a documented one-row floor to zero row-count
estimates before deriving `card` and `pred_sel`.  The raw measurements remain
available as `measured_card` and `pairwise_join_rows`; `5a` and `5b`, for
example, retain their measured zero joins while using one-row estimates in the
QUBO.  `cardinality_floor_adjustments` identifies every changed input.

Exact repeated SQL equalities are removed before measurement. This affects
JOB `32a` and `32b`, which repeat `mk.movie_id = t1.id`; distinct equality
predicates on the same relation pair remain separate. See
`job_hanwen_statistics_crosscheck.md` for a 25-query comparison with the QDBO
release.

## JoinGym objective validation

`evaluate_joingym_objectives.py` validates the sum-log and bottleneck-aware
objectives on all 700 JoinGym queries with at most six relations. It checks the
raw SQL parser, exhaustively enumerates connected left-deep plans, evaluates
greedy and width-three decoders, and computes an exact uniform-random Top-3
baseline. It now reports the exact-prefix objectives separately from Divya's
pairwise-factorized reduced-QUBO energy; these are not interchangeable. See
`joingym_bottleneck_objective_study.md` for formulas and results.

```bash
python evaluate_joingym_objectives.py /path/to/JoinGym/imdb/joingym \
  --max-relations 6 \
  --output /tmp/joingym-700-objectives.json
```
