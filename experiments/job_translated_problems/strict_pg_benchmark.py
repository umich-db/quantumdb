#!/usr/bin/env python3
"""Interleaved PostgreSQL default-vs-hinted timing benchmark."""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import time
from pathlib import Path

from postgres_hint_runner import leading_hint


def psql(sql: str, args: argparse.Namespace) -> dict:
    cmd = ["psql", "--no-psqlrc", "--quiet", "--tuples-only", "--no-align", "--pset", "pager=off"]
    for flag, value in (("--dbname", args.dbname), ("--host", args.host), ("--port", args.port), ("--username", args.user)):
        if value:
            cmd += [flag, str(value)]
    start = time.perf_counter()
    proc = subprocess.run(cmd, input="EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)\n" + sql,
                          text=True, capture_output=True, check=True)
    wall = time.perf_counter() - start
    payload = json.loads(proc.stdout.strip())[0]
    return {"execution_ms": payload.get("Execution Time"), "planning_ms": payload.get("Planning Time"),
            "wall_seconds": wall, "plan": payload["Plan"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sql", type=Path, required=True)
    ap.add_argument("--order-json", required=True)
    ap.add_argument("--dbname", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261205)
    ap.add_argument("--host")
    ap.add_argument("--port")
    ap.add_argument("--user")
    args = ap.parse_args()
    sql = args.sql.read_text()
    order = [int(x) for x in json.loads(args.order_json)]
    hinted_sql = leading_hint(order) + "\n" + sql
    # One warm-up per mode before random interleaving.
    psql(sql, args); psql(hinted_sql, args)
    schedule = ["default"] * args.runs + ["hinted"] * args.runs
    random.Random(args.seed).shuffle(schedule)
    samples = []
    for mode in schedule:
        value = psql(sql if mode == "default" else hinted_sql, args)
        samples.append({"mode": mode, **{k: value[k] for k in ("execution_ms", "planning_ms", "wall_seconds")}})
    result = {"order": order, "runs_per_mode": args.runs, "seed": args.seed,
              "cache_protocol": "one warm-up per mode, then randomized interleaving; PostgreSQL and OS cache are not cleared",
              "samples": samples}
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    for mode in ("default", "hinted"):
        values = [x["execution_ms"] for x in samples if x["mode"] == mode]
        values.sort(); n = len(values)
        median = values[n // 2] if n % 2 else (values[n//2-1] + values[n//2]) / 2
        q1, q3 = values[n//4], values[(3*n)//4]
        print(mode, "median_ms=", round(median, 3), "q1_ms=", round(q1, 3), "q3_ms=", round(q3, 3), "min_ms=", round(values[0], 3), "max_ms=", round(values[-1], 3))


if __name__ == "__main__":
    main()
