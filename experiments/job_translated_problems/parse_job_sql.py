"""Extract a JOB query's relation graph and filters.

This is deliberately a first-stage parser for the comma-separated SQL style used
by the official JOB query files. It does not estimate cardinalities.
"""
from __future__ import annotations

import json
import re
from pathlib import Path


_FROM_RE = re.compile(r"\bFROM\b(?P<body>.*?)(?=\bWHERE\b|\Z)", re.I | re.S)
_WHERE_RE = re.compile(r"\bWHERE\b(?P<body>.*?)(?=\bGROUP\s+BY\b|\bORDER\s+BY\b|\bLIMIT\b|;?\s*\Z)", re.I | re.S)
_TABLE_RE = re.compile(r"(?P<table>[A-Za-z_][\w]*)\s*(?:AS\s+)?(?P<alias>[A-Za-z_][\w]*)?", re.I)
_EQ_RE = re.compile(r"(?P<left>[A-Za-z_]\w*)\.(?P<lcol>[A-Za-z_]\w*)\s*=\s*(?P<right>[A-Za-z_]\w*)\.(?P<rcol>[A-Za-z_]\w*)", re.I)


def parse_job_sql(sql: str, query_id: str | None = None) -> dict:
    from_match = _FROM_RE.search(sql)
    if not from_match:
        raise ValueError("Could not find FROM clause")
    relations = []
    alias_to_id = {}
    for item in from_match.group("body").split(","):
        item = item.strip()
        match = _TABLE_RE.fullmatch(item)
        if not match:
            raise ValueError(f"Unsupported FROM item: {item!r}")
        table = match.group("table")
        alias = match.group("alias") or table
        if alias in alias_to_id:
            raise ValueError(f"Duplicate relation alias: {alias}")
        alias_to_id[alias.lower()] = len(relations)
        relations.append({"id": len(relations), "table": table, "alias": alias})

    where_match = _WHERE_RE.search(sql)
    where = where_match.group("body") if where_match else ""
    join_predicates = []
    duplicate_join_predicates = []
    pred = []
    seen_join_predicates = set()
    for match in _EQ_RE.finditer(where):
        left_alias, right_alias = match.group("left"), match.group("right")
        if left_alias.lower() not in alias_to_id or right_alias.lower() not in alias_to_id:
            continue
        left_endpoint = f"{left_alias}.{match.group('lcol')}"
        right_endpoint = f"{right_alias}.{match.group('rcol')}"
        # Equality is commutative.  JOB 32a/32b repeat the exact same
        # ``mk.movie_id = t1.id`` clause; applying its selectivity twice would
        # change the SQL semantics.  Keep different column equalities on the
        # same relation pair, but remove exact (including reversed) repeats.
        predicate_key = tuple(sorted(
            (left_endpoint.lower(), right_endpoint.lower())
        ))
        if predicate_key in seen_join_predicates:
            duplicate_join_predicates.append({
                "left": left_endpoint,
                "right": right_endpoint,
            })
            continue
        seen_join_predicates.add(predicate_key)
        edge = tuple(sorted((alias_to_id[left_alias.lower()], alias_to_id[right_alias.lower()])))
        join_predicates.append({
            "left": left_endpoint,
            "right": right_endpoint,
            "relations": list(edge),
        })
        # Distinct equality predicates on the same relation pair remain
        # separate selectivity factors in the per-predicate JOB model.
        pred.append(list(edge))

    filters = []
    residual = _EQ_RE.sub("", where)
    # ``AND`` inside a BETWEEN predicate is not a boolean-clause separator.
    # Protect it while splitting the remaining filter clauses.
    between_parts = []
    def _protect_between(match):
        between_parts.append(match.group(0))
        return f"__JOB_BETWEEN_{len(between_parts) - 1}__"
    residual = re.sub(
        r"\b\w+\.\w+\s+BETWEEN\s+[^\s]+\s+AND\s+[^\s]+",
        _protect_between,
        residual,
        flags=re.I,
    )
    for relation in relations:
        alias = relation["alias"]
        expressions = [x.strip() for x in re.split(r"\s+AND\s+", residual, flags=re.I) if x.strip()]
        expressions = [
            re.sub(r"__JOB_BETWEEN_(\d+)__", lambda m: between_parts[int(m.group(1))], x)
            for x in expressions
        ]
        for expression in expressions:
            if re.search(rf"\b{re.escape(alias)}\.", expression, re.I) and not re.search(r"\.[A-Za-z_]\w*\s*=\s*[A-Za-z_]\w*\.", expression):
                filters.append({"relation": relation["id"], "alias": alias, "expression": expression})

    return {
        "benchmark": "JOB",
        "query_id": query_id,
        "translation_status": "graph_extracted_statistics_pending",
        "num_relations": len(relations),
        "relations": relations,
        "pred": pred,
        "join_predicates": join_predicates,
        "duplicate_join_predicates": duplicate_join_predicates,
        "filters": filters,
        "card": None,
        "pred_sel": None,
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("sql", type=Path)
    parser.add_argument("--query-id")
    args = parser.parse_args()
    print(json.dumps(parse_job_sql(args.sql.read_text(), query_id=args.query_id), indent=2))
