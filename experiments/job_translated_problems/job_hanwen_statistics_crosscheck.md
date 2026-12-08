# JOB translation cross-check against QDBO

This cross-check compares the 25 checked-in JOB translations with Hanwen Liu
et al.'s public [VLDB26-QDBO](https://github.com/ihanwen99/VLDB26-QDBO)
release at commit `6a7391da313e4052937e3d33c5d53e5269ec9ab8`.

## SQL identity and mapping

All 25 SQL files are identical after whitespace normalization. QDBO numbers the workload
directories sequentially:

```text
1a:q1, 1b:q2, 1c:q3, 1d:q4,
2a:q5, 2b:q6, 2c:q7, 2d:q8,
3a:q9, 3b:q10, 3c:q11,
4a:q12, 4b:q13, 4c:q14,
5a:q15, 5b:q16, 5c:q17,
6a:q18, 6b:q19, 6c:q20, 6d:q21, 6e:q22, 6f:q23,
32a:q109, 32b:q110
```

## Statistics comparison

- The maximum relative difference between filtered base cardinalities is
  `3.63e-6`, consistent with small IMDb archive/version differences.
- After excluding QDBO `q1`/JOB `1a`, the maximum relative difference between
  matching nonzero pair selectivities is `5.02e-6`.
- QDBO `q15`/JOB `5a` contains the same one zero pair selectivity found by our
  measurement.
- QDBO `q16`/JOB `5b` contains the same two zero pair selectivities found by
  our measurement.
- JOB `32a` and `32b` repeat the exact same equality predicate in their SQL.
  QDBO's pair matrix represents it once. The corrected translator also
  represents it once instead of squaring the same selectivity.

QDBO `q1`/JOB `1a` is the only graph mismatch. Its released selectivity matrix
contains eight non-unit entries, including values greater than one, although
the SQL has five distinct join edges. Our translation follows the SQL graph
and directly measured equality joins, so it intentionally does not reproduce
those extra matrix entries.

## Zero-cardinality handling

QDBO preserves zero selectivities in `q15` and `q16`. Its nonlinear model can
multiply by zero directly, whereas its QUBO and CQM implementations apply a
logarithm and do not contain an explicit zero guard.

Our generated artifacts preserve the raw zero pair cardinality for auditing
and evaluation, but use

```text
encoded_rows = max(measured_rows, 1)
```

before deriving the selectivity consumed by the logarithmic QAOA formulation.
This is the only intentional semantic difference for those three zero-pair
measurements.
