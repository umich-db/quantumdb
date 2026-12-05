#!/usr/bin/env python3
"""End-to-end JOB 3a validation (model optimum versus actual DuckDB execution).

The IMDb archive is deliberately kept outside the repository.  This script materializes
the four filtered relations, enumerates the repository's independent-selectivity model,
and executes selected explicit join orders with DuckDB EXPLAIN ANALYZE.
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
import time
from pathlib import Path

import duckdb


REL = {
    0: ("k", "keyword"),
    1: ("mi", "movie_info"),
    2: ("mk", "movie_keyword"),
    3: ("t", "title"),
}
PRED = {(1, 3): "mi.movie_id = TRY_CAST(t.id AS BIGINT)", (2, 3): "mk.movie_id = TRY_CAST(t.id AS BIGINT)",
        (1, 2): "mi.movie_id = mk.movie_id", (0, 2): "k.id = mk.keyword_id"}
FILTER = {0: "keyword LIKE '%sequel%'",
          1: "info IN ('Sweden','Norway','Germany','Denmark','Swedish','Denish','Norwegian','German')",
          2: "TRUE", 3: "TRY_CAST(production_year AS BIGINT) > 2005"}


def model_cost(order, cards, pred_sel):
    vals = []
    for end in range(1, len(order) - 1):
        prefix = set(order[: end + 1])
        raw = 1
        for rel in order[: end + 1]:
            raw *= cards[rel]
        sel = 1.0
        for edge, value in pred_sel.items():
            if set(edge).issubset(prefix):
                sel *= value
        vals.append(raw * sel)
    return sum(vals), vals


def edge_condition(prefix, new_rel):
    clauses = []
    for edge, cond in PRED.items():
        if new_rel in edge and edge[0] in prefix and edge[1] in prefix:
            clauses.append(cond)
    return " AND ".join(clauses) or None


def nested_join_sql(order, filtered=False):
    """Return an explicit left-deep SQL expression; CROSS JOIN is intentional."""
    first_table = ("f_" if filtered else "") + REL[order[0]][1]
    first = first_table + " " + REL[order[0]][0]
    sql = first
    prefix = {order[0]}
    for rel in order[1:]:
        alias, table = REL[rel]
        table = ("f_" if filtered else "") + table
        cond = edge_condition(prefix, rel)
        if cond:
            sql = f"({sql} JOIN {table} {alias} ON {cond})"
        else:
            sql = f"({sql} CROSS JOIN {table} {alias})"
        prefix.add(rel)
    return sql


def create_views(con, root: Path):
    kw = "quote='\"', escape='" + chr(92) + "', strict_mode=false, parallel=false, null_padding=true"
    specs = {
        "keyword": "{'id':'BIGINT','keyword':'VARCHAR','phonetic_code':'VARCHAR'}",
        "movie_info": "{'id':'BIGINT','movie_id':'BIGINT','info_type_id':'BIGINT','info':'VARCHAR','note':'VARCHAR'}",
        "movie_keyword": "{'id':'BIGINT','movie_id':'BIGINT','keyword_id':'BIGINT'}",
        # A few legacy escaped title rows do not conform to the declared
        # PostgreSQL integer types. Keep title columns textual at ingest and
        # cast only the fields used by this query.
        "title": "{'id':'VARCHAR','title':'VARCHAR','imdb_index':'VARCHAR','kind_id':'VARCHAR','production_year':'VARCHAR','imdb_id':'VARCHAR','phonetic_code':'VARCHAR','episode_of_id':'VARCHAR','season_nr':'VARCHAR','episode_nr':'VARCHAR','series_years':'VARCHAR','md5sum':'VARCHAR'}",
    }
    for name, columns in specs.items():
        con.execute(f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_csv('{root / (name + '.csv')}', delim=',', header=false, columns={columns}, {kw})")


def materialize_filtered(con):
    for rel, (_, table) in REL.items():
        con.execute(f"CREATE OR REPLACE TEMP TABLE f_{table} AS SELECT * FROM {table} WHERE {FILTER[rel]}")


def filtered_cards(con):
    return {rel: con.execute(f"SELECT COUNT(*) FROM f_{table}").fetchone()[0]
            for rel, (_, table) in REL.items()}


def pairwise_selectivities(con, cards):
    out = {}
    for edge, cond in PRED.items():
        a, b = edge
        ta, tb = REL[a][1], REL[b][1]
        n = con.execute(f"SELECT COUNT(*) FROM f_{ta} {REL[a][0]} JOIN f_{tb} {REL[b][0]} ON {cond}").fetchone()[0]
        out[edge] = n / (cards[a] * cards[b])
    return out


def actual_prefix_rows(con, order):
    rows = []
    for end in range(1, len(order)):
        rels = order[: end + 1]
        # Recompute each prefix directly. This avoids relying on the optimizer's
        # internal intermediate result and gives a deterministic cardinality check.
        first = REL[rels[0]][1] + " " + REL[rels[0]][0]
        sql = first
        prefix = {rels[0]}
        for rel in rels[1:]:
            alias, table = REL[rel]
            cond = edge_condition(prefix, rel)
            sql = f"({sql} JOIN f_{table} {alias} ON {cond})" if cond else f"({sql} CROSS JOIN f_{table} {alias})"
            prefix.add(rel)
        rows.append(con.execute(f"SELECT COUNT(*) FROM {sql}").fetchone()[0])
    return rows


def timed_final_query(con, order, disable_optimizer=True):
    if disable_optimizer:
        con.execute("PRAGMA disable_optimizer")
    expression = nested_join_sql(order, filtered=True)
    query = f"SELECT min(t.title) FROM {expression} WHERE {FILTER[0].replace('keyword', 'k.keyword')} AND {FILTER[1].replace('info', 'mi.info')} AND {FILTER[3].replace('production_year', 'TRY_CAST(t.production_year AS BIGINT)')}"
    start = time.perf_counter()
    result = con.execute("EXPLAIN ANALYZE " + query).fetchall()
    elapsed = time.perf_counter() - start
    plan = "\n".join(str(row[-1]) for row in result)
    total_match = re.search(r"Total Time: ([0-9.]+)s", plan)
    return {"order": list(order), "result": con.execute(query).fetchone()[0],
            "wall_seconds": elapsed, "explain_total_seconds": float(total_match.group(1)) if total_match else None,
            "explain": plan}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("job_3a_validation.json"))
    args = ap.parse_args()
    con = duckdb.connect()
    create_views(con, args.data)
    materialize_filtered(con)
    cards = filtered_cards(con)
    sels = pairwise_selectivities(con, cards)
    modeled = []
    for order in itertools.permutations(range(4)):
        cost, steps = model_cost(order, cards, sels)
        modeled.append({"order": list(order), "cost": cost, "steps": steps})
    modeled.sort(key=lambda x: x["cost"])
    optimum = modeled[0]["cost"]
    for rank, item in enumerate(modeled, 1):
        item["rank"] = rank
        item["approximation_ratio"] = item["cost"] / optimum
        item["relative_regret"] = item["cost"] / optimum - 1
    # Execute the optimum and the best non-optimal equivalence class.  Do not
    # execute the worst cross-product order: it is useful for modeled ranking
    # but can materialize billions of rows on the real archive.
    selected = [tuple(modeled[0]["order"]), tuple(modeled[2]["order"])]
    execution = []
    for order in selected:
        entry = timed_final_query(con, order)
        entry["modeled"] = next(x for x in modeled if x["order"] == list(order))
        entry["actual_prefix_rows"] = actual_prefix_rows(con, order)
        execution.append(entry)
    result = {"query": "3a", "cards": cards, "pred_sel": {"%d-%d" % edge: value for edge, value in sels.items()},
              "query_result": execution[0]["result"], "modeled_orders": modeled, "executed_orders": execution}
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"cards": cards, "query_result": result["query_result"], "best": modeled[0], "executed": [{"order": x["order"], "seconds": x["explain_total_seconds"], "prefix_rows": x["actual_prefix_rows"]} for x in execution]}, indent=2))


if __name__ == "__main__":
    main()
