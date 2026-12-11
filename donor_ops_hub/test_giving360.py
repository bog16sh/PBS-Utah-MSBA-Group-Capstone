"""Business denominators, scope, exports and local-assistant safety boundaries."""
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import assistant
import giving360
import store


class Giving360Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = store.connect(Path(self.temp.name) / 'test.db')
        store.initialize(self.db)
        for uid, role in [('boss', 'manager'), ('one', 'fundraiser'), ('two', 'fundraiser'), ('reader', 'analyst')]:
            self.db.execute('INSERT INTO users VALUES (?,?,?,?)', (uid, uid, role, 'unused'))
        self.manager = {'id': 'boss', 'role': 'manager'}
        self.rows = []
        for n, owner, direct in [(1, 'one', 40.), (2, 'two', 200.), (3, None, None)]:
            self.db.execute('INSERT INTO households (id,name,assigned,consent,channel) VALUES (?,?,?,0,\'none\')',
                            (str(n), 'Demo household ' + str(n), owner))
            self.rows.append({'id': str(n), 'name': 'Demo household ' + str(n), 'rank': n,
                'current_hard': direct, 'current': (direct or 0) + 100, 'previous': 80.,
                'history': {'2023': 100., '2024': 120., '2025': 90., '2026': 99999.},
                'former': n == 2, 'recurring': n != 3, 'assigned': owner,
                'fundraiser': owner, 'status': 'ready', 'last_activity': None,
                'pause_until': None, 'channel': 'none', 'consent': False, 'opt_out': n == 2,
                'dnc': False, 'in_workspace': True, 'can_contact': False,
                'contact_blockers': ['Contact permission needed', 'Demo outreach is paused']})
        self.db.commit()
        self.patch = patch('workspace.dashboard', side_effect=self.source)
        self.patch.start()
        assistant.REQUESTS.clear()

    def source(self, db, user):
        rows = self.rows if user['role'] != 'fundraiser' else [r for r in self.rows if r['assigned'] == user['id']]
        return {'available': True, 'synthetic': True, 'scope': 'assigned' if user['role'] == 'fundraiser' else 'team',
                'rows': rows, 'giving_as_of': '2025-06-30', 'loaded_at': store.now(),
                'outreach_paused': True, 'review_capacity': 1000}

    def tearDown(self):
        self.patch.stop()
        self.db.close()
        self.temp.cleanup()

    def test_same_scope_drives_rows_metrics_and_history(self):
        result = giving360.dashboard(self.db, self.manager, {'owner': 'one'})
        self.assertEqual([r['id'] for r in result['rows']], ['1'])
        self.assertEqual(result['metrics']['direct_giving'], 40)
        self.assertEqual(result['metrics']['households'], 1)
        self.assertEqual(result['metrics']['recurring_rate'], 1)
        self.assertEqual([r['recognized'] for r in result['history']], [100, 120, 90])
        self.assertNotIn(2026, [r['year'] for r in result['history']])

    def test_unknown_direct_is_not_recognized_credit_or_zero_band(self):
        result = giving360.dashboard(self.db, self.manager)
        self.assertEqual(result['metrics']['direct_giving'], 240)
        self.assertEqual(result['metrics']['direct_known'], 2)
        buckets = {r['key']: r for r in result['distribution']}
        self.assertEqual(buckets['unknown']['households'], 1)
        self.assertEqual(buckets['under50']['households'], 1)
        self.assertAlmostEqual(sum(r['share'] for r in result['distribution']), 1)

    def test_band_boundaries_are_disjoint(self):
        self.assertEqual([giving360.band_for(n) for n in [0, 49.99, 50, 150, 300, 600, None]],
                         ['under50', 'under50', '50to150', '150to300', '300to600', '600plus', 'unknown'])

    def test_balanced_history_uses_the_same_observed_households(self):
        del self.rows[0]['history']['2023']
        result = giving360.dashboard(self.db, self.manager)
        self.assertEqual(result['history_balanced_households'], 2)
        self.assertEqual([r['coverage'] for r in result['history']], [2, 3, 3])
        self.assertEqual([r['coverage'] for r in result['balanced_history']], [2, 2, 2])
        self.assertEqual([r['recognized'] for r in result['balanced_history']], [200, 240, 180])

    def test_fundraiser_cannot_expand_scope_with_owner_filter(self):
        user = {'id': 'one', 'role': 'fundraiser'}
        result = giving360.dashboard(self.db, user, {'owner': 'two'})
        self.assertEqual(result['rows'], [])
        self.assertEqual(result['owners'], [])
        self.assertEqual(result['metrics']['households'], 0)
        self.assertIsNone(result['metrics']['ownership_rate'])
        self.assertEqual(result['scope_total'], 1)

    def test_overlapping_restrictions_are_not_a_funnel(self):
        result = giving360.dashboard(self.db, self.manager)
        self.assertEqual(result['metrics']['permission_gaps'], 3)
        self.assertEqual(result['metrics']['restricted'], 1)
        self.assertEqual(result['metrics']['contact_ready'], 0)
        self.assertEqual(sum(r['households'] for r in result['owners']), 3)

    def test_invalid_filters_fail(self):
        for filters in [{'capacity': 2000}, {'owner': 'missing'}, {'band': []}, {'status': 'anything'}, None]:
            if filters is None:
                giving360.dashboard(self.db, self.manager, filters)
            else:
                with self.assertRaises(ValueError):
                    giving360.dashboard(self.db, self.manager, filters)

    def test_export_is_scoped_and_audited_review_only(self):
        result = giving360.export_review(self.db, {'id': 'one', 'role': 'fundraiser'})
        rows = list(csv.DictReader(io.StringIO(result['csv'])))
        self.assertEqual([r['household_id'] for r in rows], ['1'])
        self.assertEqual(rows[0]['review_only'], '1')
        self.assertEqual(rows[0]['contact_permitted'], '0')
        self.assertEqual(self.db.execute("SELECT count(*) FROM audits WHERE action='review_export'").fetchone()[0], 1)

    def test_ai_context_has_no_other_owner_or_staff_note(self):
        self.db.execute("INSERT INTO activities VALUES ('secret','2',?,'note','PRIVATE STAFF NOTE','two')", (store.now(),))
        with patch('assistant.generate', return_value='Review the approved preferences before planning outreach.') as model:
            result = assistant.answer(self.db, {'id': 'one', 'role': 'fundraiser'}, {'task': 'weekly_brief'})
        facts = model.call_args.args[2]
        self.assertEqual(facts['metrics']['households'], 1)
        self.assertNotIn('PRIVATE STAFF NOTE', json.dumps(facts))
        self.assertNotIn('rows', facts)
        self.assertEqual(result['mode'], 'local_ai')
        self.assertEqual(result['scope_count'], 1)

    def test_review_export_follows_table_search(self):
        result = giving360.export_review(self.db, self.manager, search='household 2')
        rows = list(csv.DictReader(io.StringIO(result['csv'])))
        self.assertEqual([r['household_id'] for r in rows], ['2'])

    def test_hidden_household_cannot_be_sent_to_model(self):
        with patch('assistant.generate') as model:
            with self.assertRaises(PermissionError):
                assistant.answer(self.db, {'id': 'one', 'role': 'fundraiser'}, {'task': 'household_brief', 'household': '2'})
            model.assert_not_called()

    def test_blocked_donor_message_never_calls_model(self):
        with patch('assistant.generate') as model:
            with self.assertRaisesRegex(ValueError, 'blocked'):
                assistant.answer(self.db, self.manager, {'task': 'donor_message', 'household': '2'})
            model.assert_not_called()

    def test_analyst_cannot_create_review_plan(self):
        with self.assertRaises(PermissionError):
            assistant.answer(self.db, {'id': 'reader', 'role': 'analyst'}, {'task': 'review_plan', 'household': '1'})

    def test_failure_returns_honest_rules_brief_and_private_audit(self):
        question = 'A private staff question'
        with patch('assistant.generate', side_effect=OSError('offline')):
            result = assistant.answer(self.db, self.manager, {'task': 'question', 'question': question})
        self.assertEqual(result['mode'], 'rules')
        self.assertIn('Rules-based', result['label'])
        audit = self.db.execute("SELECT * FROM audits WHERE action='assistant_brief'").fetchone()
        self.assertNotIn(question, audit['detail'])
        self.assertNotIn(result['text'], audit['detail'])
        self.assertEqual(json.loads(audit['detail'])['scoped_households'], 3)

    def test_generated_numerical_claim_is_rejected(self):
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(json.dumps({'message': {'content': 'You will raise $999.'}}).encode())
        with patch('assistant.urlopen', return_value=response):
            with self.assertRaises(ValueError):
                assistant.generate('weekly_brief', '', {})

    def test_cannot_edit_rank_through_assistant(self):
        with self.assertRaises(ValueError):
            assistant.answer(self.db, self.manager, {'task': 'change_rank', 'household': '1'})


if __name__ == '__main__':
    unittest.main()
