"""Value ranking checks, using isolated synthetic fixtures."""
import unittest

import numpy as np
import pandas as pd

import donation_value_modeling as value
import giving_growth_modeling as growth


class DonationValueTests(unittest.TestCase):
    def frame(self):
        return pd.DataFrame({
            'household_id':['b','a','c'], 'score_fy':[2025]*3,
            'current':[600.,5.,100.], 'previous':[500.,5.,100.],
            'current_hard':[100.,5.,100.], 'next_hard':[200.,6.,0.],
            'delta':[-100.,1.,-100.], 'hard_delta':[100.,1.,-100.],
            'increased':[0,1,0], 'meaningful':[0,0,0], 'lapsed':[0,0,1],
            'next_giving':[500.,6.,0.], 'prior_major':[0,0,0], 'is_recurring_t':[0,0,0],
        })

    def test_evaluation_keeps_declines_and_separates_credit_types(self):
        result=value.evaluate(self.frame(), [3,2,1], 3)
        self.assertEqual(result['net_hard_change'],1)
        self.assertEqual(result['net_recognized_change'],-199)
        self.assertEqual(result['next_hard_giving'],206)
        self.assertEqual(result['soft_dominant'],1)
        self.assertEqual(result['current_hard_150plus'],0)
        self.assertEqual(result['net_hard_without_largest_growth'],-99)

    def test_boundary_ties_are_fractional(self):
        result=value.evaluate(self.frame(), [1,1,1], 1)
        self.assertAlmostEqual(result['net_hard_change'],1/3)
        self.assertAlmostEqual(result['current_150plus'],1/3)
        self.assertAlmostEqual(result['selected_households'],1)

    def test_export_has_no_future_outcomes_and_has_deterministic_ties(self):
        ranked=value.make_ranking(self.frame(), [1,1,0], 'test')
        self.assertEqual(ranked.household_id.tolist(),['a','b','c'])
        self.assertTrue(set(ranked.columns).isdisjoint({'next_hard','hard_delta','next_giving','increased'}))

    def test_signed_regression_does_not_clip_negative_growth(self):
        train=pd.DataFrame({feature:np.zeros(600) for feature in growth.FEATURES})
        train['hard_delta']=-50.
        scores=value.fit_predict(train,train.iloc[:3],'Net hard-credit growth')
        np.testing.assert_allclose(scores,[-50.,-50.,-50.])

    def test_regression_features_exclude_all_outcomes(self):
        self.assertTrue(set(growth.FEATURES).isdisjoint({
            'delta','hard_delta','next_giving','next_hard','increased','meaningful','household_id'}))

    def test_sensitivity_is_excluded_from_primary_candidate_set(self):
        self.assertTrue(set(value.SPECS).isdisjoint(value.SENSITIVITIES))
        self.assertEqual(len(value.SPECS),6)

    def test_current_policy_has_one_review_capacity(self):
        self.assertEqual(value.CAPACITIES,(1000,))


if __name__=='__main__':
    unittest.main()
