#!/usr/bin/env python3
"""Regression tests for JOB join-predicate extraction."""
from pathlib import Path
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parse_job_sql import parse_job_sql


class ParseJobSqlTest(unittest.TestCase):
    def test_exact_and_reversed_duplicate_is_removed(self):
        parsed = parse_job_sql("""
            SELECT 1 FROM a AS x, b AS y
            WHERE x.id = y.a_id
              AND x.id = y.a_id
              AND y.a_id = x.id;
        """)
        self.assertEqual([[0, 1]], parsed["pred"])
        self.assertEqual(2, len(parsed["duplicate_join_predicates"]))

    def test_distinct_predicates_on_same_pair_are_retained(self):
        parsed = parse_job_sql("""
            SELECT 1 FROM a AS x, b AS y
            WHERE x.id = y.a_id
              AND x.region = y.region;
        """)
        self.assertEqual([[0, 1], [0, 1]], parsed["pred"])
        self.assertEqual([], parsed["duplicate_join_predicates"])

    def test_job_32a_duplicate_is_removed(self):
        sql_path = Path(__file__).with_name("queries") / "32a.sql"
        parsed = parse_job_sql(sql_path.read_text(), query_id="32a")
        self.assertEqual(5, len(parsed["pred"]))
        self.assertEqual(1, len(parsed["duplicate_join_predicates"]))


class GeneratedInputsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.input_dir = Path(__file__).with_name("qaoa_inputs")
        cls.inputs = {
            path.stem: json.loads(path.read_text())
            for path in cls.input_dir.glob("*.json")
            if path.stem != "qaoa_decoder_validation"
        }

    def test_all_25_inputs_are_ready(self):
        self.assertEqual(25, len(self.inputs))
        self.assertTrue(all(
            item["qaoa_status"] == "ready" for item in self.inputs.values()
        ))

    def test_job_32_duplicate_is_not_encoded_twice(self):
        for query_id in ("32a", "32b"):
            problem = self.inputs[query_id]
            self.assertEqual(5, len(problem["pred"]))
            self.assertEqual(1, problem["pred"].count([2, 4]))

    def test_zero_rows_are_preserved_and_floored_for_qubo(self):
        expected_zero_counts = {"5a": 1, "5b": 2}
        for query_id, expected in expected_zero_counts.items():
            problem = self.inputs[query_id]
            zero_indices = [
                index for index, rows in enumerate(problem["pairwise_join_rows"])
                if rows == 0
            ]
            self.assertEqual(expected, len(zero_indices))
            self.assertTrue(all(
                problem["qubo_pairwise_join_rows"][index] == 1
                for index in zero_indices
            ))


if __name__ == "__main__":
    unittest.main()
