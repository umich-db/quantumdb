# PostgreSQL execution validation

`postgres_hint_runner.py` is the execution layer for the JOB join-order
validation framework. It accepts the same integer relation IDs used by the
translation JSON (`0=k`, `1=mi`, `2=mk`, `3=t`), renders a `pg_hint_plan`
`Leading(...)` hint, and runs both the PostgreSQL default plan and the hinted
plan with:

```text
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
```

The script only reads query plans and does not change database state. It
requires a PostgreSQL database loaded with the official JOB IMDb data and the
`pg_hint_plan` extension. For a 3a candidate:

```bash
python postgres_hint_runner.py \
  --sql /path/to/3a.sql \
  --order-json '[0,2,1,3]' \
  --dbname imdb \
  --out 3a_postgres_validation.json
```

The report contains planning time, execution time, actual output rows, the
serialized plan trees, and the default/hinted execution-time ratio. Repeat
each mode several times after one warm-up run; report median and interquartile
range rather than a single timing.
