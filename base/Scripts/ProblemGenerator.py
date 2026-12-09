"""Load a join-ordering problem (the query graph of paper Fig. 1) from disk.

A problem directory contains three JSON files:
    card.txt      relation cardinalities, e.g. [10, 15, 20]
    pred.txt      join predicates as relation-index pairs, e.g. [[0, 1], [1, 2]]
    pred_sel.txt  predicate selectivities aligned with pred.txt, e.g. [0.1, 0.1]
"""

import json
import os


def get_join_ordering_problem(problem_path):
    """Return (card, pred, pred_sel) for the problem stored in `problem_path`; predicates become tuples."""
    card = load_from_path(problem_path + "/card.txt")
    pred = [tuple(p) for p in load_from_path(problem_path + "/pred.txt")]
    pred_sel = load_from_path(problem_path + "/pred_sel.txt")
    return card, pred, pred_sel


def load_from_path(problem_path):
    """Load a JSON file; returns None if it does not exist."""
    data_file = os.path.abspath(problem_path)
    if os.path.exists(data_file):
        with open(data_file) as file:
            return json.load(file)


def clamp_to_one_row(card, pred, pred_sel):
    """Return (card, pred_sel) with every table and every pairwise join assumed to give at least one row.

    Measured cardinalities can be 0 (an empty filtered table, or a join with no matching rows), which the
    log-space QUBOs cannot encode. Like PostgreSQL's clamp_row_est: a table of 0 rows counts as 1, and a
    selectivity below 1 / (card_a * card_b) is raised to it. That floor also keeps the "qaoa" penalty weight
    valid: one predicate can lower the energy by at most log10(card_a), below 1.1 * max log10(card).
    Lossy: an empty join still ranks as cheap, but no longer as "infinitely" cheap.
    """
    card = [max(c, 1) for c in card]
    pred_sel = [max(s, 1 / (card[a] * card[b])) for (a, b), s in zip(pred, pred_sel)]
    return card, pred_sel
