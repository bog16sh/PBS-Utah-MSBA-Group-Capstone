"""Member donor evidence, person-specific notes and shared household contact checks."""
import hashlib
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import household_members
import store


class HouseholdMemberTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = store.connect(self.root / 'test.db')
        store.initialize(self.db)
        self.db.execute("INSERT INTO users VALUES ('owner','Owner','fundraiser','unused')")
        for hid, owner in [('h1', 'owner'), ('h2', None)]:
            self.db.execute('''INSERT INTO households
                (id,name,primary_person,assigned,consent,channel) VALUES (?,?,?,?,1,'phone')''',
                (hid, hid, 'a' if hid == 'h1' else 'z', owner))
        for person, household in [('a', 'h1'), ('b', 'h1'), ('c', 'h1'), ('d', 'h1'), ('z', 'h2')]:
            self.db.execute('INSERT INTO people VALUES (?,?,?)', (person, household, 'Member ' + person))
        self.manager = {'id': 'manager', 'role': 'manager'}
        self.staff = {'id': 'owner', 'role': 'fundraiser'}
        self.source = self.root / 'prepared.csv'
        self.source.write_text('constituent_id,fy,hard_giving,recognized_giving\n'
                               'a,2024,20,20\na,2025,30,30\nb,2025,0,100\n'
                               'c,2026,9000,9000\nz,2025,500,500\n')
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def sync(self):
        with self.db:
            return household_members.sync_history(self.db, self.source, '2025-06-30',
                hashlib.sha256(self.source.read_bytes()).hexdigest())

    def test_donor_evidence_excludes_soft_credit_future_and_missing_members(self):
        self.sync()
        result = store.detail(self.db, self.manager, 'h1')
        people = {p['id']: p for p in result['people']}
        self.assertEqual(result['member_count'], 4)
        self.assertEqual(result['recorded_donor_count'], 1)
        self.assertEqual(people['a']['historical_direct_total'], 50)
        self.assertEqual(people['a']['score_year_direct'], 30)
        self.assertTrue(people['a']['is_primary_record'])
        self.assertEqual(people['b']['giving_evidence'], 'credited_only')
        self.assertFalse(people['b']['recorded_donor'])
        self.assertIsNone(people['c']['historical_direct_total'])
        self.assertIsNone(people['d']['score_year_direct'])
        self.assertNotIn('z', people)
        self.assertTrue(all(not p['individual_contact_verified'] for p in people.values()))

    def test_imported_direct_evidence_is_separate_and_soft_credit_is_not_a_donor(self):
        self.sync()
        self.db.execute("INSERT INTO gifts VALUES ('g1','d','h1','2026-01-01',80,'hard',0)")
        self.db.execute("INSERT INTO gifts VALUES ('g2','b','h1','2026-01-01',90,'soft',0)")
        people = {p['id']: p for p in store.detail(self.db, self.manager, 'h1')['people']}
        self.assertTrue(people['d']['recorded_donor'])
        self.assertIsNone(people['d']['historical_direct_total'])
        self.assertEqual(people['d']['imported_direct_total'], 80)
        self.assertFalse(people['b']['recorded_donor'])

    def test_person_notes_persist_without_changing_household_permission(self):
        with self.db:
            self.db.execute("UPDATE households SET consent=0 WHERE id='h1'")
            store.activity(self.db, self.staff, 'h1', 'note', 'No answer; review next step.', person='b')
        result = store.detail(self.db, self.staff, 'h1')
        self.assertEqual(result['activities'][0]['person_id'], 'b')
        self.assertEqual(result['activities'][0]['person_name'], 'Member b')
        self.assertEqual(result['consent'], 0)
        self.assertFalse(store.eligible(result))

    def test_other_person_does_not_bypass_permission_cooldown_or_holdout(self):
        cases = ["UPDATE households SET consent=0 WHERE id='h1'",
                 "UPDATE households SET dnc=1 WHERE id='h1'",
                 "UPDATE households SET pause_until='2999-01-01' WHERE id='h1'"]
        for statement in cases:
            with self.subTest(statement=statement):
                with self.db:
                    self.db.execute("UPDATE households SET consent=1,dnc=0,pause_until=NULL WHERE id='h1'")
                    self.db.execute(statement)
                    with self.assertRaisesRegex(ValueError, 'Contact blocked'):
                        store.activity(self.db, self.staff, 'h1', 'contacted', 'Attempt', person='b')
        self.db.execute("UPDATE households SET consent=1,dnc=0,pause_until=NULL WHERE id='h1'")
        self.db.execute("INSERT INTO experiments VALUES ('e',?,'major',0.2,'manager')", (store.now(),))
        self.db.execute("INSERT INTO arms VALUES ('e','h1','holdout','owner')")
        with self.assertRaisesRegex(ValueError, 'Contact blocked'):
            store.activity(self.db, self.staff, 'h1', 'contacted', 'Attempt', person='b')
        self.assertEqual(self.db.execute('SELECT count(*) FROM activities').fetchone()[0], 0)

    def test_contact_with_one_member_cools_down_the_whole_household(self):
        with self.db:
            store.activity(self.db, self.staff, 'h1', 'contacted', 'Conversation', person='a')
        with self.assertRaisesRegex(ValueError, 'Contact blocked'):
            store.activity(self.db, self.staff, 'h1', 'contacted', 'Second conversation', person='b')
        self.assertEqual(self.db.execute('SELECT count(*) FROM activities').fetchone()[0], 1)

    def test_wrong_household_person_and_role_scope_are_rejected(self):
        for person in ['z', 'missing', [], 3]:
            with self.assertRaises(ValueError):
                store.activity(self.db, self.staff, 'h1', 'note', 'Test', person=person)
        with self.assertRaises(PermissionError):
            store.detail(self.db, self.staff, 'h2')
        with self.assertRaises(PermissionError):
            store.activity(self.db, self.staff, 'h2', 'note', 'Test', person='z')

    def test_bad_source_is_rejected_without_replacing_snapshot(self):
        self.sync()
        before = list(self.db.execute('SELECT * FROM member_giving'))
        with self.assertRaisesRegex(ValueError, 'hash'):
            household_members.sync_history(self.db, self.source, '2025-06-30', 'wrong')
        self.source.write_text(self.source.read_text() + 'a,2025,30,30\n')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.sync()
        self.assertEqual(list(self.db.execute('SELECT * FROM member_giving')), before)

    def test_legacy_household_notes_still_work(self):
        with self.db:
            store.activity(self.db, self.manager, 'h1', 'note', 'Whole-household note')
            store.initialize(self.db)
        note = store.detail(self.db, self.manager, 'h1')['activities'][0]
        self.assertIsNone(note['person_id'])
        self.assertEqual(note['note'], 'Whole-household note')


if __name__ == '__main__':
    unittest.main()
