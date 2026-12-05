#!/usr/bin/env python3
"""Measure and export three same-schema JOB queries (3a, 3b, 3c).

The generated CSVs are test data and must remain outside Git.  This script
records filtered cardinalities, pairwise selectivities, exhaustive modeled
orders, and the exact SQL result for each query.
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
from pathlib import Path

import duckdb

from parse_job_sql import parse_job_sql

SPECS = {
    "keyword": "{'id':'BIGINT','keyword':'VARCHAR','phonetic_code':'VARCHAR'}",
    "movie_info": "{'id':'BIGINT','movie_id':'BIGINT','info_type_id':'BIGINT','info':'VARCHAR','note':'VARCHAR'}",
    "movie_keyword": "{'id':'BIGINT','movie_id':'BIGINT','keyword_id':'BIGINT'}",
    "title": "{'id':'VARCHAR','title':'VARCHAR','imdb_index':'VARCHAR','kind_id':'VARCHAR','production_year':'VARCHAR','imdb_id':'VARCHAR','phonetic_code':'VARCHAR','episode_of_id':'VARCHAR','season_nr':'VARCHAR','episode_nr':'VARCHAR','series_years':'VARCHAR','md5sum':'VARCHAR'}",
}


def model_cost(order, cards, pred, selectivities):
    vals = []
    for end in range(1, len(order) - 1):
        prefix = set(order[: end + 1])
        raw = 1
        for rel in order[: end + 1]:
            raw *= cards[rel]
        sel = 1.0
        for edge, value in zip(pred, selectivities):
            if set(edge).issubset(prefix):
                sel *= value
        vals.append(raw * sel)
    return sum(vals), vals


def duck_filter(expr: str) -> str:
    # The legacy title CSV has a handful of malformed integer fields, so the
    # DuckDB ingest keeps columns textual. Years remain numerically comparable
    # after this explicit cast.
    return re.sub(r"(\b\w+\.production_year)\s*>", r"TRY_CAST(\1 AS BIGINT) >", expr)


def duck_sql(sql: str) -> str:
    sql = re.sub(r"(\b\w+\.production_year)\s*>", r"TRY_CAST(\1 AS BIGINT) >", sql)
    return re.sub(r"\b(t|AT)\.id\b", r"TRY_CAST(\1.id AS BIGINT)", sql, flags=re.I)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--queries", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--export", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True); args.export.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    kw = "quote='\"', escape='" + chr(92) + "', strict_mode=false, parallel=false, null_padding=true"
    for table, columns in SPECS.items():
        con.execute(f"CREATE VIEW {table} AS SELECT * FROM read_csv('{args.data / (table + '.csv')}', delim=',', header=false, columns={columns}, {kw})")
    for sql_path in sorted(args.queries.glob("*.sql")):
        query_id = sql_path.stem
        parsed = parse_job_sql(sql_path.read_text(), query_id=query_id)
        (args.export / query_id).mkdir(parents=True, exist_ok=True)
        aliases = {r["id"]: r["alias"] for r in parsed["relations"]}
        tables = {r["id"]: r["table"] for r in parsed["relations"]}
        filters = {r: [] for r in tables}
        for item in parsed["filters"]:
            filters[item["relation"]].append(item["expression"])
        cards = {}
        for rel, table in tables.items():
            where = " AND ".join(duck_filter(x) for x in filters[rel]) or "TRUE"
            cards[rel] = con.execute(f"SELECT COUNT(*) FROM {table} {aliases[rel]} WHERE {where}").fetchone()[0]
            # Export only the filtered base relation. Keep all columns so the
            # original SQL remains executable in PostgreSQL.
            con.execute(f"COPY (SELECT * FROM {table} {aliases[rel]} WHERE {where}) TO '{args.export / query_id / (table + '.csv')}' (HEADER, DELIMITER ',')")
        pred_sel = []
        join_rows = []
        for edge, join in zip(parsed["pred"], parsed["join_predicates"]):
            a, b = edge; ta, tb = tables[a], tables[b]
            aa, ab = aliases[a], aliases[b]
            cond = duck_sql(f"{join['left']} = {join['right']}")
            wa = " AND ".join(duck_filter(x) for x in filters[a]) or "TRUE"
            wb = " AND ".join(duck_filter(x) for x in filters[b]) or "TRUE"
            n = con.execute(f"SELECT COUNT(*) FROM {ta} {aa} JOIN {tb} {ab} ON {cond} WHERE {wa} AND {wb}").fetchone()[0]
            pred_sel.append(n / (cards[a] * cards[b])); join_rows.append(n)
        actual = con.execute(duck_sql(sql_path.read_text())).fetchall()
        modeled = []
        for order in itertools.permutations(range(len(tables))):
            cost, steps = model_cost(order, cards, parsed["pred"], pred_sel)
            modeled.append({"order": list(order), "cost": cost, "steps": steps})
        modeled.sort(key=lambda x: x["cost"])
        for rank, row in enumerate(modeled, 1): row["rank"] = rank; row["approximation_ratio"] = row["cost"] / modeled[0]["cost"]
        result = {"query_id": query_id, "relations": parsed["relations"], "cards": cards,
                  "pred": parsed["pred"], "pred_sel": pred_sel, "pairwise_join_rows": join_rows,
                  "query_result": actual, "modeled_orders": modeled}
        (args.out / f"{query_id}.json").write_text(json.dumps(result, indent=2, default=str) + "\n")
        print(query_id, "cards=", cards, "result=", actual, "best=", modeled[0])


if __name__ == "__main__": main()
