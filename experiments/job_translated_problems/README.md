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
