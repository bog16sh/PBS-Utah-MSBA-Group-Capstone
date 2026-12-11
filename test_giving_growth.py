"""Giving-growth target, household aggregation and evaluation safeguards."""
import unittest
import numpy as np
import pandas as pd
from giving_growth_modeling import FEATURES,build_panel,evaluate,fractional_weights,household_mapping


class GivingGrowthTests(unittest.TestCase):
    def data(self):
        people=pd.DataFrame([{'constituent_id':'a','spouse_id':'b','household_id':'old-a','score_fy':y,
          'is_recurring_t':0,'score_year_payment_count':1,'score_year_max_payment':50,
          'payment_count_to_score':y-2020,'modern_years_active':y-2020,'has_daf_history':0,
          'has_legacy_history':0,'legacy_years_active':0,'tenure_years':3,
          'passport_titles_prior':0,'passport_observed_prior':0,'prior_campaign_record_count':0,
          'campaign_observed_prior':0} for y in [2021,2022,2023]])
        giving=pd.DataFrame([('a',2021,50,0,50),('a',2022,60,0,60),('a',2023,70,0,70),('a',2024,80,0,80),
                             ('b',2021,40,0,40),('b',2022,30,0,30),('b',2023,50,0,50),('b',2024,80,0,80)],
                            columns=['constituent_id','fy','hard_giving','soft_giving','recognized_giving'])
        return people,giving

    def test_target_sums_both_members_not_either_person(self):
        p,g=self.data();h,_=build_panel(p,g);r=h.loc[h.score_fy.eq(2021)].iloc[0]
        self.assertEqual(r.current,90)
        self.assertEqual(r.next_giving,90)
        self.assertEqual(r.increased,0) # a rose but b declined by the same amount.
        self.assertFalse(h.duplicated(['household_id','score_fy']).any())

    def test_future_changes_never_enter_features(self):
        p,g=self.data();one,_=build_panel(p,g)
        g.loc[g.fy.eq(2024),['hard_giving','recognized_giving']]=100000
        two,_=build_panel(p,g)
        pd.testing.assert_frame_equal(one.loc[:,FEATURES],two.loc[:,FEATURES])
        self.assertNotEqual(one.iloc[-1].delta,two.iloc[-1].delta)

    def test_missing_future_year_is_not_zero_outcome(self):
        p,g=self.data();h,_=build_panel(p,g.loc[g.fy.le(2023)])
        self.assertNotIn(2023,set(h.score_fy))

    def test_meaningful_growth_requires_both_conditions(self):
        p,g=self.data();h,_=build_panel(p,g)
        r=h.loc[h.score_fy.eq(2023)].iloc[0]
        self.assertEqual(r.meaningful,1) # household 120 to 160: +40 exceeds $25 and 10%.

    def test_ties_and_negative_changes_are_counted(self):
        f=pd.DataFrame({'increased':[1,0], 'meaningful':[1,0], 'lapsed':[0,1],
           'delta':[50,-100], 'hard_delta':[40,-100], 'current':[50,100], 'next_giving':[100,0]})
        result=evaluate(f,[.5,.5],1)
        self.assertEqual(result['increases'],.5)
        self.assertEqual(result['net_recognized_change'],-25)
        self.assertEqual(result['declines'],-50)
        self.assertEqual(fractional_weights([.5,.5],1).sum(),1)

    def test_labels_and_ids_not_features(self):
        self.assertFalse(set(FEATURES)&{'household_id','constituent_id','next_giving','delta','increased','next_hard'})


if __name__=='__main__':unittest.main()
