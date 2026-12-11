"""Daily staff payload keeps role scope and contact rules without research data."""
import json
import tempfile
import unittest
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch

import store
import workspace


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.db=store.connect(self.root/'test.db');store.initialize(self.db)
        for uid,role in [('boss','manager'),('staff','fundraiser'),('other','fundraiser'),('analyst','analyst')]:
            self.db.execute('INSERT INTO users VALUES (?,?,?,?)',(uid,uid,role,'unused'))
        for n,owner in [(0,'staff'),(1,'other'),(2,'staff')]:
            self.db.execute('''INSERT INTO households
                (id,name,current,previous,assigned,consent,channel) VALUES (?,?,?,?,?,1,'phone')''',
                (f'h{n}',f'Household {n}',600-n,500,owner))
            self.db.execute('INSERT INTO candidates VALUES (?,?,?,?,?)',(f'h{n}','major','Major',600-n,'baseline'))
        store.snapshot(self.db,'test');self.db.commit()
        (self.root/'manifest.json').write_text(json.dumps({'score_date':'2025-06-30'}))
        self.path=patch('analytics.OUTPUT',self.root);self.path.start()
        self.manager={'id':'boss','role':'manager'}

    def tearDown(self):
        self.path.stop();self.db.close();self.tmp.cleanup()

    def test_fundraiser_only_receives_assigned_households(self):
        result=workspace.dashboard(self.db,{'id':'staff','role':'fundraiser'})
        self.assertEqual({r['id'] for r in result['rows']},{'h0','h2'})
        self.assertEqual(result['scope'],'assigned')

    def test_daily_payload_does_not_include_model_evaluation(self):
        result=workspace.dashboard(self.db,self.manager)
        self.assertTrue(set(result).isdisjoint({'manifest','curves','folds','intervals','specifications'}))
        for row in result['rows']:
            self.assertTrue(set(row).isdisjoint({'method','score','ranking_score','next_hard','next_giving'}))

    def test_outreach_pause_is_preserved(self):
        self.db.execute("INSERT INTO settings VALUES ('outreach_mode','giving_growth_review')")
        result=workspace.dashboard(self.db,self.manager)
        self.assertTrue(result['outreach_paused'])
        self.assertTrue(all(not r['can_contact'] for r in result['rows']))
        self.assertTrue(all('Demo outreach is paused' in r['contact_blockers'] for r in result['rows']))

    def test_enabled_demo_workflow_removes_global_pause(self):
        self.db.execute("INSERT INTO settings VALUES ('outreach_mode','giving_growth_review')")
        self.db.execute("INSERT INTO settings VALUES ('demo_workflow_enabled','1')")
        result=workspace.dashboard(self.db,self.manager)
        self.assertFalse(result['outreach_paused'])
        self.assertTrue(all(r['can_contact'] for r in result['rows']))
        self.assertTrue(all('Demo outreach is paused' not in r['contact_blockers'] for r in result['rows']))

    def test_demo_workflow_still_checks_each_household(self):
        self.db.execute("INSERT INTO settings VALUES ('outreach_mode','giving_growth_review')")
        self.db.execute("INSERT INTO settings VALUES ('demo_workflow_enabled','1')")
        until=(date.today()+timedelta(days=3)).isoformat()
        for fields in [{'dnc':1},{'opt_out':1},{'consent':0},{'channel':'none'},
                       {'status':'excluded'},{'status':'paused'},{'pause_until':until}]:
            with self.subTest(fields=fields):
                self.db.execute("UPDATE households SET dnc=0,opt_out=0,consent=1,channel='phone',status='ready',pause_until=NULL WHERE id='h0'")
                for key,value in fields.items():
                    self.db.execute(f"UPDATE households SET {key}=? WHERE id='h0'",(value,))
                row=next(r for r in workspace.dashboard(self.db,self.manager)['rows'] if r['id']=='h0')
                self.assertFalse(row['can_contact'])
                self.assertTrue(row['contact_blockers'])

    def test_demo_override_does_not_clear_real_data_review_hold(self):
        self.db.execute("UPDATE settings SET value='real' WHERE key='data_mode'")
        self.db.execute("INSERT INTO settings VALUES ('outreach_mode','giving_growth_review')")
        self.db.execute("INSERT INTO settings VALUES ('demo_workflow_enabled','1')")
        self.assertTrue(store.review_hold(self.db))
        self.assertFalse(any(r['can_contact'] for r in workspace.dashboard(self.db,self.manager)['rows']))

    def test_chosen_list_keeps_holdouts_and_consent_guards(self):
        for key,value in [('outreach_mode','giving_growth_review'),('review_capacity_status','chosen'),('demo_workflow_enabled','1')]:
            self.db.execute('INSERT INTO settings VALUES (?,?)',(key,value))
        self.db.execute("INSERT INTO experiments VALUES ('e',?,'major',0.2,'boss')",(store.now(),))
        self.db.execute("INSERT INTO arms VALUES ('e','h1','holdout','other')")
        self.db.execute("UPDATE households SET consent=0 WHERE id='h2'")
        with patch('analytics.dashboard',return_value={'available':True,'rows':[{'id':f'h{n}'} for n in range(3)]}):
            rows={r['id']:r for r in store.list_households(self.db,self.manager)}
        self.assertTrue(rows['h0']['contactable'])
        self.assertFalse(rows['h1']['contactable'])
        self.assertEqual(rows['h1']['arm'],'holdout')
        self.assertFalse(rows['h2']['contactable'])
        with self.assertRaises(ValueError):
            store.activity(self.db,self.manager,'h1','contacted','Must remain blocked')

    def test_optout_and_missing_permission_are_explained(self):
        self.db.execute("UPDATE households SET opt_out=1 WHERE id='h0'")
        self.db.execute("UPDATE households SET consent=0,channel='none' WHERE id='h1'")
        rows={r['id']:r for r in workspace.dashboard(self.db,self.manager)['rows']}
        self.assertIn('Do not contact',rows['h0']['contact_blockers'])
        self.assertFalse(rows['h0']['can_contact'])
        self.assertIn('Contact permission needed',rows['h1']['contact_blockers'])
        self.assertIn('Contact preference needed',rows['h1']['contact_blockers'])

    def test_cooldown_overrides_ready_status(self):
        until=(date.today()+timedelta(days=3)).isoformat()
        self.db.execute("UPDATE households SET pause_until=? WHERE id='h0'",(until,))
        row=next(r for r in workspace.dashboard(self.db,self.manager)['rows'] if r['id']=='h0')
        self.assertFalse(row['can_contact'])
        self.assertIn('Contact paused through '+until,row['contact_blockers'])

    def test_missing_direct_giving_is_not_replaced_with_credited_total(self):
        row=workspace.dashboard(self.db,self.manager)['rows'][0]
        self.assertIsNone(row['current_hard'])
        self.assertGreater(row['current'],0)

    def test_reading_workspace_does_not_mutate_outreach_state(self):
        before=self.db.total_changes
        workspace.dashboard(self.db,self.manager)
        self.assertEqual(self.db.total_changes,before)


if __name__=='__main__':unittest.main()
