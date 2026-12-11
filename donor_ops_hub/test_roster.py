"""Current review roster migration preserves staff work and unknown consent."""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

import seed
import store


class RosterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=store.connect(Path(self.tmp.name)/'test.db')
        store.initialize(self.db)
        self.db.execute("INSERT INTO users VALUES ('staff','Staff','fundraiser','unused')")
        self.db.execute("""INSERT INTO households
            (id,name,primary_person,current,assigned,consent,opt_out,channel,status)
            VALUES ('h0','Existing alias','h0',99,'staff',1,1,'mail','paused')""")
        self.ranking=pd.DataFrame({'household_id':[f'h{i}' for i in range(1000)],
            'current':[5.]*1000,'previous':[4.]*1000,'is_recurring_t':[0]*1000,'prior_major':[0]*1000})
        self.mapping={f'h{i}':f'h{i}' for i in range(1000)}
        self.db.commit()

    def tearDown(self):
        self.db.close();self.tmp.cleanup()

    def test_sync_adds_missing_households_with_unknown_preferences(self):
        with self.db:result=seed.sync_roster(self.db,self.ranking,{},self.mapping)
        self.assertEqual(result,{'review_households':1000,'added':999})
        old=dict(self.db.execute("SELECT * FROM households WHERE id='h0'").fetchone())
        self.assertEqual((old['name'],old['assigned'],old['consent'],old['opt_out'],old['channel'],old['status']),
                         ('Existing alias','staff',1,1,'mail','paused'))
        new=dict(self.db.execute("SELECT * FROM households WHERE id='h1'").fetchone())
        self.assertEqual((new['assigned'],new['consent'],new['channel']),(None,0,'none'))
        self.assertEqual(self.db.execute('SELECT count(*) FROM people').fetchone()[0],1000)
        self.assertEqual(self.db.execute('SELECT count(*) FROM experiments').fetchone()[0],0)

    def test_person_conflict_is_rejected_before_roster_writes(self):
        with self.db:self.db.execute("INSERT INTO people VALUES ('h2','h0','Existing member')")
        with self.assertRaisesRegex(ValueError,'conflicts'):
            with self.db:seed.sync_roster(self.db,self.ranking,{},self.mapping)
        self.assertEqual(self.db.execute('SELECT count(*) FROM households').fetchone()[0],1)
        self.assertEqual(self.db.execute("SELECT household FROM people WHERE id='h2'").fetchone()[0],'h0')

    def test_repeat_sync_preserves_assignments(self):
        with self.db:seed.sync_roster(self.db,self.ranking,{},self.mapping)
        with self.db:self.db.execute("UPDATE households SET assigned='staff',consent=1 WHERE id='h1'")
        with self.db:result=seed.sync_roster(self.db,self.ranking,{},self.mapping)
        self.assertEqual(result['added'],0)
        self.assertEqual(self.db.execute("SELECT consent FROM households WHERE id='h1'").fetchone()[0],1)

    def test_short_list_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'1,000 unique'):
            seed.sync_roster(self.db,self.ranking.head(999),{},self.mapping)

    def test_manager_can_keep_assignment_unassigned(self):
        with self.db:store.update_household(self.db,{'id':'boss','role':'manager'},'h0',{'assigned':''})
        self.assertIsNone(self.db.execute("SELECT assigned FROM households WHERE id='h0'").fetchone()[0])


if __name__=='__main__':unittest.main()
