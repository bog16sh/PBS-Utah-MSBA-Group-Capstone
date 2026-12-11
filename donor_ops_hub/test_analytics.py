"""Analytics access, artifact integrity and score-date boundaries."""
import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import analytics
import donation_value_bridge
import store


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = store.connect(self.root / 'demo.db')
        store.initialize(self.db)
        self.manager = {'id': 'boss', 'role': 'manager'}
        for uid in ('avery', 'jordan'):
            self.db.execute('INSERT INTO users VALUES (?,?,?,?)', (uid, uid, 'fundraiser', 'unused'))
        for hid, uid in [('h1', 'avery'), ('h2', 'jordan')]:
            self.db.execute('''INSERT INTO households
                (id,name,current,consent,assigned,status) VALUES (?,?,?,?,?,?)''',
                (hid, hid, 999, 1, uid, 'ready'))
        self.write('household_rankings.csv', [
            {'rank': n, 'household_id': 'h'+str(n), 'score_fy': 2025,
             'current': 5, 'previous': 10, 'current_hard': 4,
             'ranking_score': .8, 'prior_major': 1, 'is_recurring_t': 0}
            for n in range(1, 4)
        ])
        self.write('household_history.csv', [
            {'household_id':'h1','fy':2024,'recognized_giving':10},
            {'household_id':'h1','fy':2025,'recognized_giving':5},
            {'household_id':'h1','fy':2026,'recognized_giving':8000},
            {'household_id':'outside','fy':2025,'recognized_giving':999},
        ])
        for name in ('cv_average.csv','fold_metrics.csv','bootstrap_intervals.csv'):
            self.write(name,[{'metric':'synthetic fixture'}])
        self.manifest = {'synthetic': True, 'score_date': '2025-06-30',
                         'rankings_sha256': hashlib.sha256((self.root/'household_rankings.csv').read_bytes()).hexdigest()}
        self.save_manifest()
        self.location = patch('analytics.OUTPUT', self.root)
        self.location.start()

    def write(self, name, rows):
        with (self.root/name).open('w') as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)

    def save_manifest(self):
        (self.root/'manifest.json').write_text(json.dumps(self.manifest))

    def tearDown(self):
        self.location.stop(); analytics.artifacts.cache_clear()
        self.db.close(); self.tmp.cleanup()

    def test_fundraiser_only_receives_assigned_ranked_households(self):
        data = analytics.dashboard(self.db, {'id':'avery','role':'fundraiser'})
        self.assertEqual([r['id'] for r in data['rows']], ['h1'])
        self.assertTrue(data['scoped'])

    def test_household_values_come_from_revised_artifact(self):
        data = analytics.dashboard(self.db, self.manager)
        self.assertEqual(len(data['rows']), 3)
        self.assertEqual(sum(r['current'] for r in data['rows']), 15)
        self.assertEqual(data['rows'][0]['current_hard'], 4)
        self.assertEqual(data['rows'][0]['current'], 5)  # DB's older person value is 999.
        self.assertFalse(data['rows'][2]['in_workspace'])
        self.assertFalse(data['rows'][2]['consent'])

    def test_history_excludes_future_outcomes_and_other_households(self):
        data = analytics.dashboard(self.db, self.manager)
        self.assertEqual(data['rows'][0]['history'], {2024:10, 2025:5})
        self.assertNotIn('outside', [r['id'] for r in data['rows']])

    def test_preview_is_read_only_and_preserves_review_hold(self):
        self.db.execute("INSERT INTO settings VALUES ('outreach_mode','giving_growth_review')")
        before = self.db.total_changes
        data = analytics.dashboard(self.db, self.manager)
        self.assertTrue(data['review_required'])
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM households').fetchone()[0], 2)

    def test_artifact_tampering_is_rejected(self):
        with (self.root/'household_rankings.csv').open('a') as f:
            f.write('\n')
        with self.assertRaisesRegex(ValueError, 'verified synthetic'):
            analytics.dashboard(self.db, self.manager)

    def test_real_data_is_not_silently_presented_as_demo(self):
        self.manifest['synthetic'] = False; self.save_manifest()
        with self.assertRaises(ValueError):
            analytics.dashboard(self.db, self.manager)

    def test_missing_analysis_does_not_block_workflow(self):
        (self.root/'cv_average.csv').unlink()
        self.assertFalse(analytics.dashboard(self.db, self.manager)['available'])

    def value_fixture(self):
        with (self.root/'household_rankings.csv').open() as file:
            rows=list(csv.DictReader(file))
        for row in rows:row['method']='Net hard-credit growth'
        self.write('all_ranking_previews.csv',rows)
        self.manifest['previews_sha256']=hashlib.sha256((self.root/'all_ranking_previews.csv').read_bytes()).hexdigest()
        self.save_manifest()
        self.write('specifications.csv',[{'specification':'Net hard-credit growth'}])

    def test_dollar_preview_is_scoped_and_omits_forecasts_and_outcomes(self):
        self.value_fixture()
        with patch.object(donation_value_bridge,'OUTPUT',self.root):
            result=donation_value_bridge.analysis(self.db,{'id':'avery','role':'fundraiser'})
        self.assertEqual([r['id'] for r in result['rankings']],['h1'])
        self.assertTrue(set(result['rankings'][0]).isdisjoint({'ranking_score','next_hard','hard_delta','next_giving'}))
        self.assertEqual(result['rankings'][0]['current_hard'],4)

    def test_dollar_preview_checks_comparison_ranking_integrity(self):
        self.value_fixture()
        with (self.root/'all_ranking_previews.csv').open('a') as file:file.write('\n')
        with patch.object(donation_value_bridge,'OUTPUT',self.root):
            with self.assertRaisesRegex(ValueError,'verified synthetic'):
                donation_value_bridge.analysis(self.db,self.manager)

    def test_policy_stage_is_idempotent_and_does_not_enroll_contacts(self):
        fixture={'available':True,'manifest':{'review_capacity':1000,'policy_version':'test-v1',
                 'selected_specification':'Net hard-credit growth','rankings_sha256':'verified',
                 'score_date':'2025-06-30'},
                 'rankings':[{'id':f'h{i}','method':'Net hard-credit growth'} for i in range(1000)]}
        with patch.object(donation_value_bridge,'analysis',return_value=fixture):
            with self.db:first=donation_value_bridge.stage(self.db,'boss')
            with self.db:second=donation_value_bridge.stage(self.db,'boss')
        self.assertFalse(first['unchanged']);self.assertTrue(second['unchanged'])
        self.assertEqual(store.settings(self.db)['review_capacity'],'1000')
        self.assertEqual(store.settings(self.db)['review_capacity_status'],'chosen')
        self.assertEqual(self.db.execute('SELECT count(*) FROM runs').fetchone()[0],1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM experiments').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM arms').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM households').fetchone()[0],2)

    def test_policy_stage_rejects_short_review_list(self):
        fixture={'available':True,'manifest':{'review_capacity':1000,'selected_specification':'model'},
                 'rankings':[{'id':'one','method':'model'}]}
        with patch.object(donation_value_bridge,'analysis',return_value=fixture):
            with self.assertRaisesRegex(ValueError,'1,000 unique'):
                donation_value_bridge.stage(self.db,'boss')


if __name__ == '__main__':
    unittest.main()
