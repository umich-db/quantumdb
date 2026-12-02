#!/usr/bin/env python3
"""Focused tests for GPU-runner optimizer dispatch and reproducibility."""

import unittest

import numpy as np

from experiments.gpu_qaoa_refinement import OPTIMIZERS, _budget_kind, _run_optimizer


def quadratic(point):
    point = np.asarray(point, dtype=float)
    return float(np.sum((point - 0.25) ** 2))


class OptimizerDispatchTest(unittest.TestCase):
    def test_all_supported_optimizers_return_finite_results(self):
        budgets = {"cobyla": 8, "nft": 8, "spsa": 1, "aqgd": 1}
        initial = np.asarray([0.5, -0.5], dtype=float)

        for name in OPTIMIZERS:
            with self.subTest(optimizer=name):
                result = _run_optimizer(
                    name, quadratic, initial, budgets[name], seed=7
                )
                self.assertTrue(np.isfinite(result.fun))
                self.assertEqual(np.asarray(result.x).shape, initial.shape)

    def test_budget_kind_distinguishes_calls_from_iterations(self):
        self.assertEqual(_budget_kind("cobyla"), "function_evaluations")
        self.assertEqual(_budget_kind("nft"), "function_evaluations")
        self.assertEqual(_budget_kind("spsa"), "iterations")
        self.assertEqual(_budget_kind("aqgd"), "iterations")

    def test_spsa_seed_is_reproducible(self):
        initial = np.asarray([0.5, -0.5], dtype=float)
        first = _run_optimizer("spsa", quadratic, initial, 2, seed=19)
        second = _run_optimizer("spsa", quadratic, initial, 2, seed=19)
        np.testing.assert_allclose(first.x, second.x, rtol=0.0, atol=0.0)
        self.assertEqual(first.fun, second.fun)


if __name__ == "__main__":
    unittest.main()
