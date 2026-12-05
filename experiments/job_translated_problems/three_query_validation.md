# Three-query JOB validation

This research experiment validates the model-selected join order against a real
PostgreSQL execution for three official JOB queries: `3a`, `3b`, and `3c`.
They use the same four-relation graph (`keyword`, `movie_info`,
`movie_keyword`, `title`) but different filters, so the experiment tests how
the measured selectivities affect the selected order.

## Pipeline

```text
official JOB SQL
  -> parse_job_sql.py
  -> filtered cardinalities and pairwise selectivities
  -> exhaustive left-deep model baseline
  -> Leading(...) PostgreSQL hint
  -> EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
```

The experiment uses PostgreSQL 17 with `pg_hint_plan`, identical indexes, and
the official IMDb archive. The filtered relations are materialized only to
make the three-query comparison reproducible; the original predicates remain
in the executed SQL. Raw databases and result files are intentionally kept
outside Git.

## Model-selected orders

| Query | Filtered cardinalities (`k, mi, mk, t`) | Model-selected order | Model cost | Query result |
|---|---|---|---:|---|
| 3a | 30, 153,897, 4,523,930, 1,012,919 | `k -> mk -> mi -> t` | 14,703.0936 | `2 Days in New York` |
| 3b | 30, 2,287, 4,523,930, 391,666 | `mi -> t -> mk -> k` | 227.0001 | `300: Rise of an Empire` |
| 3c | 30, 706,674, 4,523,930, 1,749,031 | `k -> mk -> t -> mi` | 20,802.6509 | `& Teller 2` |

## PostgreSQL execution

The following are randomized, interleaved warm-cache medians after one warm-up
per mode. Each mode has ten measured executions. `speedup` is
`default_execution_ms / hinted_execution_ms`.

| Query | PostgreSQL default | Leading hint | Speedup |
|---|---:|---:|---:|
| 3a | 37.424 ms | 34.130 ms | 1.096x |
| 3b | 16.319 ms | 6.207 ms | 2.629x |
| 3c | 57.047 ms | 49.744 ms | 1.147x |

These results are an initial execution validation, not a claim that the
quantum method universally beats PostgreSQL. The candidate orders here are
the exhaustive model optima, not stochastic QAOA samples. A full evaluation
should repeat the same protocol across all selected JOB queries and report
win/tie/loss counts and timing dispersion.
