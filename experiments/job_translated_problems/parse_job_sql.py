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
    pred = []
    seen_edges = set()
    for match in _EQ_RE.finditer(where):
        left_alias, right_alias = match.group("left"), match.group("right")
        if left_alias.lower() not in alias_to_id or right_alias.lower() not in alias_to_id:
            continue
        edge = tuple(sorted((alias_to_id[left_alias.lower()], alias_to_id[right_alias.lower()])))
        join_predicates.append({
            "left": f"{left_alias}.{match.group('lcol')}",
            "right": f"{right_alias}.{match.group('rcol')}",
            "relations": list(edge),
        })
        if edge not in seen_edges:
            seen_edges.add(edge)
            pred.append(list(edge))

    filters = []
    residual = _EQ_RE.sub("", where)
    for relation in relations:
        alias = relation["alias"]
        expressions = [x.strip() for x in re.split(r"\s+AND\s+", residual, flags=re.I) if x.strip()]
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
