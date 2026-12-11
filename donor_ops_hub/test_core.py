"""Core behavior tests using isolated, synthetic SQLite fixtures."""
import csv
import io
import tempfile
import unittest
from datetime import date,timedelta
from pathlib import Path

import store


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=store.connect(Path(self.tmp.name)/"test.sqlite3");store.initialize(self.db)
        self.manager={"id":"boss","role":"manager"};self.staff={"id":"staff","role":"fundraiser"};self.analyst={"id":"analyst","role":"analyst"}
        for id,role in [("boss","manager"),("staff","fundraiser"),("other","fundraiser"),("analyst","analyst")]:
            self.db.execute("INSERT INTO users VALUES (?,?,?,?)",(id,id,role,store.password_hash("test-password")))
        for n in range(30):
            hid=f"h{n}"
            self.db.execute("INSERT INTO households(id,name,primary_person,current,previous,consent,assigned) VALUES (?,?,?,?,?,?,?)",(hid,hid,f"p{n}",600-n,500,1,"staff" if n%2 else "other"))
            self.db.execute("INSERT INTO people VALUES (?,?,?)",(f"p{n}",hid,"Person"))
            self.db.execute("INSERT INTO candidates VALUES (?,?,?,?,?)",(hid,"major","Major",600-n,"baseline"))
        store.snapshot(self.db,"seed");self.db.commit()

    def tearDown(self):self.db.close();self.tmp.cleanup()

    def payment(self,rows):
        return "payment_id,person_id,date,amount,kind,recurring\n"+rows

    def test_bad_import_is_atomic(self):
        with self.assertRaises(ValueError):
            with self.db:store.import_csv(self.db,self.manager,"payments",self.payment(f"one,p1,{date.today()},20,hard,0\ntwo,unknown,{date.today()},30,hard,0\n"))
        self.assertEqual(self.db.execute("SELECT count(*) FROM gifts").fetchone()[0],0)

    def test_duplicates_and_soft_credits(self):
        text=self.payment(f"a,p1,{date.today()},20,soft,0\nb,p1,{date.today()},20,soft,0\n")
        with self.db:r=store.import_csv(self.db,self.manager,"payments",text)
        self.assertEqual(r,{"inserted":1,"duplicates":1})
        with self.db:r=store.import_csv(self.db,self.manager,"payments",text)
        self.assertEqual(r["inserted"],0)

    def test_invalid_amounts(self):
        for amount in ["-1","0","nan","inf"]:
            with self.assertRaises(ValueError):
                with self.db:store.import_csv(self.db,self.manager,"payments",self.payment(f"a,p1,{date.today()},{amount},hard,0\n"))

    def test_roles_and_assignment_scope(self):
        with self.assertRaises(PermissionError):store.update_household(self.db,self.analyst,"h1",{"status":"ready"})
        with self.assertRaises(PermissionError):store.detail(self.db,self.staff,"h0")
        with self.assertRaises(PermissionError):store.update_household(self.db,self.staff,"h1",{"assigned":"other"})
        self.assertEqual(len(store.list_households(self.db,self.staff)),15)

    def test_optout_suppresses_export_and_contact(self):
        with self.db:store.update_household(self.db,self.manager,"h1",{"opt_out":1})
        rows=list(csv.DictReader(io.StringIO(store.export_list(self.db,self.manager))))
        self.assertNotIn("h1",[r["id"] for r in rows])
        with self.assertRaises(ValueError):store.activity(self.db,self.manager,"h1","contacted","Call")

    def test_cooldown_prevents_second_outreach(self):
        with self.db:store.activity(self.db,self.manager,"h1","contacted","Call")
        with self.assertRaises(ValueError):store.activity(self.db,self.manager,"h1","contacted","Second call")
        self.assertFalse(store.eligible(store.detail(self.db,self.manager,"h1")))

    def test_monthly_stability(self):
        first=store.latest_run(self.db)["id"]
        self.db.execute("UPDATE households SET current=1000 WHERE id='h29'")
        self.assertTrue(store.snapshot(self.db,"boss")["unchanged"])
        self.assertEqual(store.latest_run(self.db)["id"],first)
        ranks=[r["household"] for r in self.db.execute("SELECT household FROM memberships WHERE run=? ORDER BY rank",(first,))]
        self.assertEqual(ranks[-1],"h29")

    def test_holdout_cannot_export_or_receive_contact(self):
        with self.db:store.create_experiment(self.db,self.manager,"major",.2)
        hid=self.db.execute("SELECT household FROM arms WHERE arm='holdout' LIMIT 1").fetchone()[0]
        with self.assertRaises(ValueError):store.activity(self.db,self.manager,hid,"contacted","Call")
        self.assertNotIn(hid,[r["id"] for r in csv.DictReader(io.StringIO(store.export_list(self.db,self.manager)))])

    def test_household_uniqueness_and_auth(self):
        rows=store.list_households(self.db,self.manager)
        self.assertEqual(len(rows),len({r["id"] for r in rows}))
        self.assertIsNone(store.authenticate(self.db,"staff","wrong"))
        self.assertEqual(store.authenticate(self.db,"staff","test-password")["role"],"fundraiser")

    def test_nonreciprocal_household_matching(self):
        mapping=store.match_households([("b","a"),("b","c"),("c",None),("z",None)])
        self.assertEqual(mapping["a"],mapping["b"])
        self.assertEqual(mapping["c"],mapping["a"])
        self.assertNotEqual(mapping["a"],mapping["z"])

    def test_no_channel_suppresses_contact(self):
        with self.db:store.update_household(self.db,self.manager,"h1",{"channel":"none"})
        self.assertFalse(store.eligible(store.detail(self.db,self.manager,"h1")))

    def test_measurement_ignores_soft_and_pre_experiment_gifts(self):
        with self.db:store.create_experiment(self.db,self.manager,"major",.2)
        self.db.execute("INSERT INTO gifts VALUES ('old','p1','h1','2020-01-01',500,'hard',0)")
        self.db.execute("INSERT INTO gifts VALUES ('soft','p1','h1',?,500,'soft',0)",(str(date.today()),))
        rows=store.measurement(self.db,self.manager)
        self.assertEqual(sum(r["hard_giving"] for r in rows),0)


    def test_pilot_exact_capacity_and_frozen_enrollment(self):
        with self.db:result=store.start_pilot(self.db,self.manager,capacity=20)
        self.assertEqual(result["outreach"],20)
        self.assertEqual(result["holdout"],5)
        self.assertEqual(result["major_reserve"],5)
        first=self.db.execute("SELECT * FROM arms ORDER BY household").fetchall()
        with self.db:again=store.start_pilot(self.db,self.manager,capacity=20)
        self.assertTrue(again["unchanged"])
        self.assertEqual(first,self.db.execute("SELECT * FROM arms ORDER BY household").fetchall())
        with self.db:store.snapshot(self.db,"boss",day=date(2030,1,1))
        self.assertEqual(store.pilot_summary(self.db,self.manager)["source_run"],result["source_run"])

    def test_pilot_export_and_contact_gates(self):
        with self.db:store.start_pilot(self.db,self.manager,capacity=20)
        rows=store.list_households(self.db,self.manager)
        reserve=next(r for r in rows if r["pilot_state"]=="reserve")
        held=next(r for r in rows if r["pilot_state"]=="holdout")
        for row in [reserve,held]:
            with self.assertRaises(ValueError):store.activity(self.db,self.manager,row["id"],"contacted","Call")
        exported=list(csv.DictReader(io.StringIO(store.export_list(self.db,self.manager))))
        self.assertEqual(len(exported),20)
        self.assertTrue(all(r["arm"]=="outreach" for r in exported))
        with self.assertRaises(ValueError):store.create_experiment(self.db,self.manager,"major",.2)

    def test_pilot_optouts_do_not_crossover_or_top_up(self):
        with self.db:store.start_pilot(self.db,self.manager,capacity=20)
        outreach=self.db.execute("SELECT household FROM arms WHERE arm='outreach' LIMIT 1").fetchone()[0]
        with self.db:store.update_household(self.db,self.manager,outreach,{"opt_out":1})
        summary=store.pilot_summary(self.db,self.manager)
        self.assertEqual(summary["outreach"],20)
        self.assertEqual(summary["ready"],19)
        self.assertEqual(summary["holdout"],5)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(store.export_list(self.db,self.manager))))),19)
        with self.assertRaises(PermissionError):store.start_pilot(self.db,self.analyst,capacity=20)

    def test_pilot_insufficient_pool_is_atomic(self):
        with self.assertRaises(ValueError):
            with self.db:store.start_pilot(self.db,self.manager,capacity=500)
        self.assertEqual(self.db.execute("SELECT count(*) FROM pilots").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM arms").fetchone()[0],0)


    def test_revised_target_requires_capacity_review(self):
        with self.db:
            self.db.execute("INSERT INTO settings VALUES ('outreach_mode','giving_growth_review')")
        self.assertFalse(any(r['contactable'] for r in store.list_households(self.db,self.manager)))
        with self.assertRaises(ValueError):store.export_list(self.db,self.manager)
        with self.assertRaises(ValueError):store.start_pilot(self.db,self.manager,capacity=20)
        with self.assertRaises(ValueError):store.activity(self.db,self.manager,'h1','contacted','Call')
        with self.db:store.activity(self.db,self.manager,'h1','note','Review the new target')


if __name__=="__main__":unittest.main()
