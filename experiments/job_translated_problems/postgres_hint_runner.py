#!/usr/bin/env python3
"""Run a JOB query with a PostgreSQL pg_hint_plan Leading hint.

This is intentionally dependency-free: it invokes the local ``psql`` client.
The PostgreSQL database must already contain the JOB IMDb schema and the
``pg_hint_plan`` extension.  The script does not mutate database state.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from pathlib import Path


ALIASES = {0: "k", 1: "mi", 2: "mk", 3: "t"}


def leading_hint(order: list[int]) -> str:
    """Render a left-deep order as pg_hint_plan's Leading expression."""
    if not order:
        raise ValueError("join order cannot be empty")
    expr = ALIASES[order[0]]
    for rel in order[1:]:
        expr = f"({expr} {ALIASES[rel]})"
    return f"/*+ Leading({expr}) */"


def sql_with_hint(sql: str, order: list[int]) -> str:
    return leading_hint(order) + "\n" + sql


def run_psql(sql: str, args: argparse.Namespace) -> tuple[str, float]:
    # Unaligned output is required because FORMAT JSON contains embedded
    # newlines; aligned psql output adds `+` continuation markers.
    cmd = ["psql", "--no-psqlrc", "--quiet", "--tuples-only", "--no-align", "--pset", "pager=off"]
    if args.dbname:
        cmd += ["--dbname", args.dbname]
    if args.host:
        cmd += ["--host", args.host]
    if args.port:
        cmd += ["--port", str(args.port)]
    if args.user:
        cmd += ["--username", args.user]
    start = time.perf_counter()
    proc = subprocess.run(cmd, input=sql, text=True, capture_output=True)
    elapsed = time.perf_counter() - start
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or "psql failed")
    return proc.stdout.strip(), elapsed


def explain(sql: str, args: argparse.Namespace) -> dict:
    output, wall = run_psql("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)\n" + sql, args)
    payload = json.loads(output)
    plan = payload[0]["Plan"]
    return {
        "wall_seconds": wall,
        "planning_ms": payload[0].get("Planning Time"),
        "execution_ms": payload[0].get("Execution Time"),
        "actual_rows": plan.get("Actual Rows"),
        "plan": plan,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sql", type=Path, required=True)
    parser.add_argument("--order", type=Path, help="JSON file containing e.g. [0, 2, 1, 3]")
    parser.add_argument("--order-json", help="Inline order JSON, e.g. '[0,2,1,3]'")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dbname")
    parser.add_argument("--host")
    parser.add_argument("--port")
    parser.add_argument("--user")
    args = parser.parse_args()
    if bool(args.order) == bool(args.order_json):
        parser.error("provide exactly one of --order or --order-json")
    order = json.loads(args.order.read_text() if args.order else args.order_json)
    order = [int(x) for x in order]
    sql = args.sql.read_text()
    default = explain(sql, args)
    hinted_sql = sql_with_hint(sql, order)
    hinted = explain(hinted_sql, args)
    result = {"order": order, "hint": leading_hint(order), "default": default, "hinted": hinted,
              "execution_speedup": (default["execution_ms"] / hinted["execution_ms"]
                                     if hinted["execution_ms"] else None)}
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("order", "hint", "execution_speedup")}, indent=2))


if __name__ == "__main__":
    main()
