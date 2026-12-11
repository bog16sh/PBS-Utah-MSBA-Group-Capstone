"""Numerical and temporal invariants for the frozen-model forecast diagnostic."""
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import prediction_accuracy as audit


class PredictionAccuracyTests(unittest.TestCase):
    def test_known_errors_and_fractional_weights(self):
        # Errors are +3 and -4: weighted MAE=3.75, MSE=14.25, bias=-2.25.
        r = audit.error_metrics([10, 20], [13, 16], [.25, .75])
        self.assertAlmostEqual(r['mae'], 3.75)
        self.assertAlmostEqual(r['rmse'], np.sqrt(14.25))
        self.assertAlmostEqual(r['bias'], -2.25)
        self.assertEqual(r['actual_total_change'], 17.5)

    def test_unchanged_giving_means_zero_growth_including_declines(self):
        r = audit.error_metrics([-50, 0, 100], [0, 0, 0])
        self.assertEqual(r['mae'], 50)
        self.assertAlmostEqual(r['rmse'], np.sqrt(12500 / 3))

    def test_training_constants_never_use_evaluation_outcomes(self):
        train = pd.DataFrame({'hard_delta': [-10, 0, 100]})
        future = pd.DataFrame({'hard_delta': [9000, 9000]})
        with patch('donation_value_modeling.fit_predict', return_value=np.array([2., 3.])):
            result = audit.forecasts(train, future, 'Net hard-credit growth')
        np.testing.assert_array_equal(result[audit.ZERO], [0, 0])
        np.testing.assert_array_equal(result[audit.MEAN], [30, 30])
        np.testing.assert_array_equal(result[audit.MEDIAN], [0, 0])

    def test_equal_fold_rmse_comes_from_mse_not_mean_rmse(self):
        rows = []
        for fy, actual in [(2022, 1), (2023, 9)]:
            for method in [audit.MODEL, audit.ZERO]:
                rows.append({'scope': 'test', 'method': method, 'score_fy': fy,
                             **audit.error_metrics([actual], [0])})
        result = audit.summarize(pd.DataFrame(rows))
        np.testing.assert_allclose(result.rmse, np.sqrt(41))
        np.testing.assert_allclose(result.mae, 5)
        self.assertTrue(result.folds.eq(2).all())

    def test_invalid_or_misaligned_arrays_fail(self):
        for actual, predicted, weights in [([1], [1, 2], None), ([np.nan], [1], None),
                                            ([1], [1], [0]), ([1], [1], [-1])]:
            with self.assertRaises(ValueError):
                audit.error_metrics(actual, predicted, weights)

    def test_paired_intervals_exclude_previously_observed_stress(self):
        rows = [{'household_id': person, 'score_fy': fy, 'phase': 'validation',
                 'model_predicted_change': 1., 'hard_delta': 1., 'selected_weight': 1.}
                for fy in audit.FOLDS for person in ['a', 'b']]
        rows.append({'household_id': 'a', 'score_fy': 2025, 'phase': 'previously_observed_stress',
                     'model_predicted_change': -99999., 'hard_delta': 99999., 'selected_weight': 1.})
        result = audit.paired_error_intervals(pd.DataFrame(rows), draws=10)
        self.assertTrue(result.low_95.eq(-1).all())
        self.assertTrue(result.high_95.eq(-1).all())


if __name__ == '__main__':
    unittest.main()
