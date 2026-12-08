#!/usr/bin/env python3
"""Convert official JOB SQL files into inputs for the ``qaoa`` formulation.

The output JSON contains the measured filtered relation cardinalities and one
pairwise selectivity per equality predicate.  It is intentionally separate
from QAOA execution: the JSON is the consumable problem input, while the
optimizer/decoder can be run later without re-reading the database archive.
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
from pathlib import Path

import duckdb

from parse_job_sql import parse_job_sql


JOB_IDS = {
    *(f"1{x}" for x in "abcd"), *(f"2{x}" for x in "abcd"),
    *(f"3{x}" for x in "abc"), *(f"4{x}" for x in "abc"),
    *(f"5{x}" for x in "abc"), *(f"6{x}" for x in "abcdef"),
    "32a", "32b",
}

# The QAOA objective represents products of cardinalities as sums of their
# logarithms, so every cardinality used by the formulation must be positive.
# A measured zero is therefore represented as a one-row *estimate* when the
# QUBO input is built.  This follows the usual database-optimizer convention
# of flooring ordinary row-count estimates at one, while the raw measured zero
# is retained in the output JSON for evaluation and auditing.
MIN_QUBO_CARDINALITY = 1


def floor_qubo_cardinality(rows: int) -> int:
    """Return a strictly positive row estimate suitable for log10 encoding."""
    return max(rows, MIN_QUBO_CARDINALITY)


def qubo_selectivity(join_rows: int, left_rows: int, right_rows: int) -> float:
    """Derive selectivity after applying the one-row QUBO estimate floor."""
    safe_join_rows = floor_qubo_cardinality(join_rows)
    safe_left_rows = floor_qubo_cardinality(left_rows)
    safe_right_rows = floor_qubo_cardinality(right_rows)
    return safe_join_rows / (safe_left_rows * safe_right_rows)


def parse_schema(schema_path: Path) -> dict[str, dict[str, str]]:
    """Read the JOB PostgreSQL schema and map it to DuckDB CSV types."""
    type_map = {
        "integer": "BIGINT", "bigint": "BIGINT", "smallint": "BIGINT",
        "character varying": "VARCHAR", "text": "VARCHAR",
        "numeric": "DOUBLE", "real": "DOUBLE", "double precision": "DOUBLE",
    }
    tables: dict[str, dict[str, str]] = {}
    pattern = re.compile(r"CREATE TABLE\s+(\w+)\s*\((.*?)\);", re.I | re.S)
    for table, body in pattern.findall(schema_path.read_text()):
        columns = {}
        for line in body.splitlines():
            line = line.strip().rstrip(",")
            m = re.match(r"(\w+)\s+(.+?)(?:\s+NOT NULL|\s+PRIMARY KEY|\s+DEFAULT\b|$)", line, re.I)
            if not m:
                continue
            name, sql_type = m.groups()
            sql_type = re.sub(r"\s+", " ", sql_type.lower()).strip()
            duck_type = next((v for k, v in type_map.items() if sql_type.startswith(k)), "VARCHAR")
            columns[name] = duck_type
        if columns:
            tables[table] = columns
    return tables


def csv_options() -> str:
    # JOB CSVs have no header and contain quoted text, NULLs and occasional
    # malformed legacy values.  Explicit columns keep join keys numeric.
    return "quote='\"', escape='" + chr(92) + "', strict_mode=false, parallel=false, null_padding=true"


def relation_filter(parsed: dict, rel_id: int) -> str:
    expressions = [x["expression"] for x in parsed["filters"] if x["relation"] == rel_id]
    return " AND ".join(expressions) or "TRUE"


def model_cost(order, cards, pred, selectivities):
    values = []
    for end in range(1, len(order) - 1):
        prefix = set(order[: end + 1])
        raw = 1.0
        for rel in prefix:
            raw *= cards[rel]
        for edge, sel in zip(pred, selectivities):
            if set(edge).issubset(prefix):
                raw *= sel
        values.append(raw)
    return sum(values)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True, help="directory containing JOB table CSVs")
    ap.add_argument("--schema", type=Path, required=True, help="schematext.sql")
    ap.add_argument("--queries", type=Path, required=True, help="directory containing official *.sql files")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    schemas = parse_schema(args.schema)
    con = duckdb.connect()
    options = csv_options()
    for table, columns in schemas.items():
        path = args.data / f"{table}.csv"
        if path.exists():
            column_sql = "{" + ", ".join(f"'{k}':'{v}'" for k, v in columns.items()) + "}"
            con.execute(
                f"CREATE VIEW {table} AS SELECT * FROM read_csv('{path}', header=false, "
                f"columns={column_sql}, {options})"
            )

    for sql_path in sorted(args.queries.glob("*.sql")):
        query_id = sql_path.stem
        if query_id not in JOB_IDS:
            continue
        parsed = parse_job_sql(sql_path.read_text(), query_id=query_id)
        tables = {r["id"]: r["table"] for r in parsed["relations"]}
        aliases = {r["id"]: r["alias"] for r in parsed["relations"]}
        measured_cards = {}
        for rel, table in tables.items():
            where = relation_filter(parsed, rel)
            measured_cards[rel] = int(con.execute(
                f"SELECT COUNT(*) FROM {table} {aliases[rel]} WHERE {where}"
            ).fetchone()[0])
        cards = {
            rel: floor_qubo_cardinality(rows)
            for rel, rows in measured_cards.items()
        }

        pred_sel = []
        pair_rows = []
        for edge, join in zip(parsed["pred"], parsed["join_predicates"]):
            left, right = edge
            ta, tb = tables[left], tables[right]
            aa, ab = aliases[left], aliases[right]
            wa, wb = relation_filter(parsed, left), relation_filter(parsed, right)
            condition = f"{join['left']} = {join['right']}"
            rows = int(con.execute(
                f"SELECT COUNT(*) FROM {ta} {aa} JOIN {tb} {ab} ON {condition} "
                f"WHERE {wa} AND {wb}"
            ).fetchone()[0])
            pair_rows.append(rows)
            pred_sel.append(qubo_selectivity(
                rows, measured_cards[left], measured_cards[right]
            ))

        adjusted_base_relations = [
            rel for rel, rows in measured_cards.items() if rows < MIN_QUBO_CARDINALITY
        ]
        adjusted_predicates = [
            index for index, rows in enumerate(pair_rows)
            if rows < MIN_QUBO_CARDINALITY
        ]
        result = {
            "benchmark": "JOB",
            "query_id": query_id,
            "formulation": "qaoa",
            "statistics_method": "filtered base-table counts; per-predicate filtered equality-join count divided by filtered-cardinality product; QUBO row estimates floored at one before deriving logarithmic coefficients",
            "relations": parsed["relations"],
            "measured_card": [measured_cards[i] for i in range(len(measured_cards))],
            "cards": cards,
            "card": [cards[i] for i in range(len(cards))],
            "pred": parsed["pred"],
            "pred_sel": pred_sel,
            "pairwise_join_rows": pair_rows,
            "qubo_pairwise_join_rows": [
                floor_qubo_cardinality(rows) for rows in pair_rows
            ],
            "cardinality_floor": MIN_QUBO_CARDINALITY,
            "cardinality_floor_adjustments": {
                "base_relation_ids": adjusted_base_relations,
                "predicate_indices": adjusted_predicates,
            },
            "num_qubits": len(cards) * (len(cards) - 2),
            "qaoa_status": "ready",
        }
        values = []
        for order in itertools.permutations(range(len(cards))):
            values.append((model_cost(order, cards, parsed["pred"], pred_sel), list(order)))
        values.sort()
        result["modeled_optimum"] = {"cost": values[0][0], "order": values[0][1]}
        (args.out / f"{query_id}.json").write_text(json.dumps(result, indent=2) + "\n")
        print(query_id, result["qaoa_status"], "relations=", len(cards), "qubits=", result["num_qubits"])


if __name__ == "__main__":
    main()
