"""Transactional household operations. All source data in this MVP is synthetic."""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import math
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB = BASE / "local" / "demo.sqlite3"
STATUSES = {"ready", "contacted", "meeting scheduled", "declined", "donated", "follow-up needed", "paused", "excluded"}
ROLES = {"administrator", "manager", "fundraiser", "analyst"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path=DB):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT, role TEXT, password TEXT);
    CREATE TABLE IF NOT EXISTS households(id TEXT PRIMARY KEY, name TEXT, primary_person TEXT,
      current REAL, previous REAL, recurring INTEGER, former INTEGER, assigned TEXT REFERENCES users(id),
      status TEXT DEFAULT 'ready', channel TEXT DEFAULT 'phone', consent INTEGER DEFAULT 0,
      opt_out INTEGER DEFAULT 0, dnc INTEGER DEFAULT 0, last_activity TEXT, pause_until TEXT,
      flags TEXT DEFAULT '', history TEXT DEFAULT '[]');
    CREATE TABLE IF NOT EXISTS people(id TEXT PRIMARY KEY, household TEXT REFERENCES households(id), name TEXT);
    CREATE TABLE IF NOT EXISTS candidates(household TEXT PRIMARY KEY REFERENCES households(id),
      queue TEXT, tier TEXT, score REAL, method TEXT);
    CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, created TEXT, period TEXT, kind TEXT, metadata TEXT);
    CREATE TABLE IF NOT EXISTS memberships(run TEXT REFERENCES runs(id), household TEXT REFERENCES households(id),
      queue TEXT, tier TEXT, rank INTEGER, score REAL, method TEXT, PRIMARY KEY(run,household));
    CREATE TABLE IF NOT EXISTS activities(id TEXT PRIMARY KEY, household TEXT REFERENCES households(id),
      created TEXT, kind TEXT, note TEXT, actor TEXT);
    CREATE TABLE IF NOT EXISTS gifts(id TEXT PRIMARY KEY, person TEXT REFERENCES people(id),
      household TEXT REFERENCES households(id), date TEXT, amount REAL CHECK(amount>0), kind TEXT, recurring INTEGER);
    CREATE TABLE IF NOT EXISTS member_giving(person TEXT PRIMARY KEY REFERENCES people(id),
      score_date TEXT NOT NULL, direct_total REAL NOT NULL, recognized_total REAL NOT NULL,
      current_direct REAL, last_direct_fy INTEGER, source_sha256 TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS activity_people(activity TEXT PRIMARY KEY REFERENCES activities(id),
      person TEXT NOT NULL REFERENCES people(id));
    CREATE UNIQUE INDEX IF NOT EXISTS gift_event ON gifts(person,date,amount,kind);
    CREATE TABLE IF NOT EXISTS audits(id INTEGER PRIMARY KEY, created TEXT, actor TEXT, action TEXT, target TEXT, detail TEXT);
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY, created TEXT, queue TEXT, fraction REAL, owner TEXT);
    CREATE TABLE IF NOT EXISTS arms(experiment TEXT REFERENCES experiments(id), household TEXT REFERENCES households(id),
      arm TEXT, assigned TEXT, PRIMARY KEY(experiment,household), UNIQUE(household));
    CREATE TABLE IF NOT EXISTS pilots(id TEXT PRIMARY KEY REFERENCES experiments(id),
      source_run TEXT REFERENCES runs(id), capacity INTEGER, created TEXT,
      review_date TEXT, status TEXT DEFAULT 'active');
    """)
    for key, value in {"contact_days": "14", "donation_days": "30", "major_gift": "1200", "data_mode": "synthetic"}.items():
        db.execute("INSERT OR IGNORE INTO settings VALUES (?,?)", (key, value))
    db.commit()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200000).hex()


def authenticate(db, user_id, password):
    user = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if user is None:
        from demo_team import LOGIN_ALIASES
        alias = LOGIN_ALIASES.get(user_id)
        if alias:
            user = db.execute("SELECT * FROM users WHERE id=?", (alias,)).fetchone()
    if not user or not hmac.compare_digest(user["password"], password_hash(password, user["password"].split(":")[0])):
        return None
    return {key: user[key] for key in ("id", "name", "role")}


def audit(db, actor, action, target="", detail=None):
    db.execute("INSERT INTO audits(created,actor,action,target,detail) VALUES (?,?,?,?,?)", (now(), actor, action, target, json.dumps(detail or {})))


def require(user, roles):
    if user["role"] not in roles:
        raise PermissionError("Your role cannot perform this action.")


def scoped(db, user, household):
    row = db.execute("SELECT * FROM households WHERE id=?", (household,)).fetchone()
    if not row:
        raise ValueError("Household not found.")
    if user["role"] == "fundraiser" and row["assigned"] != user["id"]:
        raise PermissionError("This household is assigned to another fundraiser.")
    return dict(row)


def eligible(household, today=None):
    today = today or date.today().isoformat()
    return (bool(household["consent"]) and household["channel"] != "none" and not household["opt_out"] and not household["dnc"]
            and household["status"] not in {"excluded", "paused", "declined"}
            and (not household["pause_until"] or household["pause_until"] < today))


def match_households(links):
    """Connected components reconcile non-reciprocal spouse links deterministically."""
    parent={}
    def root(person):
        parent.setdefault(person,person)
        while person!=parent[person]:
            parent[person]=parent[parent[person]];person=parent[person]
        return person
    for person,spouse in links:
        a=root(str(person))
        if spouse is not None:
            b=root(str(spouse));parent[max(a,b)]=min(a,b)
    return {person:root(person) for person in parent}


def settings(db):
    return {row["key"]: row["value"] for row in db.execute("SELECT * FROM settings")}


def review_hold(db):
    rules = settings(db)
    demo_workflow = rules.get('data_mode') == 'synthetic' and rules.get('demo_workflow_enabled') == '1'
    return rules.get('outreach_mode') == 'giving_growth_review' and not demo_workflow


def latest_run(db):
    return db.execute("SELECT * FROM runs WHERE kind='monthly' ORDER BY created DESC,rowid DESC LIMIT 1").fetchone()


def active_pilot(db):
    return db.execute("SELECT * FROM pilots WHERE status='active' ORDER BY created DESC LIMIT 1").fetchone()


def pilot_allows_contact(db, household):
    if review_hold(db):
        return False
    pilot=active_pilot(db)
    if not pilot:
        return True
    return bool(db.execute("SELECT 1 FROM arms WHERE experiment=? AND household=? AND arm='outreach'",(pilot['id'],household)).fetchone())


def snapshot(db, actor, force=False, day=None):
    day = day or date.today()
    period = day.strftime("%Y-%m")
    existing = db.execute("SELECT id FROM runs WHERE kind='monthly' AND period=?", (period,)).fetchone()
    if existing and not force:
        return {"run": existing["id"], "unchanged": True}
    run_id = secrets.token_hex(8)
    rows = [dict(row) for row in db.execute("SELECT c.*,h.current FROM candidates c JOIN households h ON h.id=c.household")]
    chosen = []
    # A single global household membership prevents repeated cross-queue outreach.
    for tier, cap in [("$1–$50 to $100+",20),("$150–$299 to $500+",20),("$300–$600 to $1,200+",125)]:
        selected = sorted([r for r in rows if r["tier"] == tier], key=lambda r: (-r["score"],r["household"]))[:cap]
        chosen.extend(selected)
    used = {r["household"] for r in chosen}
    major = sorted([r for r in rows if r["queue"] == "major" and r["household"] not in used and 50 < r["current"] < 1200], key=lambda r: (-r["current"],r["household"]))[:1000]
    chosen.extend(major)
    db.execute("INSERT INTO runs VALUES (?,?,?,?,?)", (run_id, now(), period, "monthly", json.dumps({"as_of":str(day),"mode":"synthetic","policy":"growth first, disjoint households; current giving major baseline","members":len(chosen)})))
    ranks = {}
    for row in chosen:
        ranks[row["queue"]] = ranks.get(row["queue"],0)+1
        score = row["current"] if row["queue"] == "major" else row["score"]
        db.execute("INSERT INTO memberships VALUES (?,?,?,?,?,?,?)", (run_id,row["household"],row["queue"],row["tier"],ranks[row["queue"]],score,row["method"]))
    audit(db,actor,"monthly_score",run_id,{"members":len(chosen),"forced":force})
    return {"run":run_id,"members":len(chosen),"unchanged":False}


def list_households(db, user):
    if settings(db).get('review_capacity_status')=='chosen':
        from analytics import dashboard
        data=dashboard(db,user)
        if not data.get('available'):return []
        hold = review_hold(db)
        pilot = active_pilot(db)
        arms = {r['household']: dict(r) for r in db.execute('SELECT * FROM arms')}
        preferences = {r['id']: dict(r) for r in db.execute('SELECT * FROM households')}
        rows = []
        for r in data['rows']:
            op = preferences.get(r['id'])
            arm = arms.get(r['id'], {})
            pilot_state = (arm.get('arm') if arm.get('experiment') == pilot['id'] else 'reserve') if pilot else None
            permitted = bool(op and eligible(op) and not hold and arm.get('arm') != 'holdout'
                             and (not pilot or pilot_state == 'outreach'))
            rows.append({**r, 'queue': 'donation_value', 'tier': '1,000-household dollar-growth review',
                         'channel': op['channel'] if op else 'none',
                         'contactable': permitted, 'target_review_required': True,
                         'arm': arm.get('arm'), 'pilot_state': pilot_state,
                         'experiment': arm.get('experiment')})
        return rows
    pilot=active_pilot(db)
    run = db.execute("SELECT * FROM runs WHERE id=?",(pilot['source_run'],)).fetchone() if pilot else latest_run(db)
    if not run:
        return []
    rows = db.execute("""SELECT h.*,m.queue,m.tier,m.rank,m.score,m.method,
      u.name fundraiser, a.arm, a.experiment FROM memberships m JOIN households h ON h.id=m.household
      LEFT JOIN users u ON u.id=h.assigned LEFT JOIN arms a ON a.household=h.id WHERE m.run=? ORDER BY m.queue,m.rank""",(run["id"],)).fetchall()
    review_required=review_hold(db)
    output=[]
    for raw in rows:
        row=dict(raw)
        if user["role"] == "fundraiser" and row["assigned"] != user["id"]:
            continue
        row.pop("history",None)
        row["pilot_state"] = (row["arm"] if row["experiment"]==pilot["id"] else "reserve") if pilot else None
        row['target_review_required']=review_required
        row["contactable"] = not review_required and eligible(row) and row["arm"] != "holdout" and (not pilot or row["pilot_state"]=="outreach")
        output.append(row)
    return output


def detail(db,user,household):
    row=scoped(db,user,household)
    from household_members import people_detail
    row["people"]=people_detail(db,household,row['primary_person'])
    row['member_count']=len(row['people'])
    row['recorded_donor_count']=sum(p['recorded_donor'] for p in row['people'])
    row["activities"]=[dict(a) for a in db.execute('''SELECT a.*,p.id person_id,p.name person_name
        FROM activities a LEFT JOIN activity_people ap ON ap.activity=a.id
        LEFT JOIN people p ON p.id=ap.person WHERE a.household=? ORDER BY a.created DESC,a.rowid DESC''',(household,))]
    row["gifts"]=[dict(g) for g in db.execute("SELECT date,amount,kind,recurring FROM gifts WHERE household=? ORDER BY date DESC",(household,))]
    row["history"]=json.loads(row["history"])
    return row


def update_household(db,user,household,data):
    require(user,{"administrator","manager","fundraiser"})
    old=scoped(db,user,household)
    allowed={"status","channel","consent","opt_out","dnc"}
    if user["role"] in {"administrator","manager"}:
        allowed.add("assigned")
    if set(data)-allowed:
        raise PermissionError("Unsupported field or assignment requires manager access.")
    if "status" in data and data["status"] not in STATUSES:
        raise ValueError("Invalid contact status.")
    if "channel" in data and data["channel"] not in {"phone","email","mail","none"}:
        raise ValueError("Unknown preference.")
    for key in ("consent","opt_out","dnc"):
        if key in data and data[key] not in (0,1,False,True):
            raise ValueError("Preference flags must be boolean.")
    if "assigned" in data and data["assigned"]:
        staff=db.execute("SELECT role FROM users WHERE id=?",(data["assigned"],)).fetchone()
        if not staff or staff["role"] not in {"manager","fundraiser","administrator"}:
            raise ValueError("Choose an active fundraiser.")
    if data.get('assigned')=='' and 'assigned' in data:data['assigned']=None
    if data.get("status") in {"contacted","meeting scheduled","follow-up needed"}:
        if not eligible(old) or not pilot_allows_contact(db,household) or db.execute("SELECT 1 FROM arms WHERE household=? AND arm='holdout'",(household,)).fetchone():
            raise ValueError("Contact blocked by pilot enrollment, consent, holdout, exclusion, or cooldown.")
        data["pause_until"]=(date.today()+timedelta(days=int(settings(db)["contact_days"]))).isoformat()
    if data:
        for key,value in data.items():
            db.execute(f"UPDATE households SET {key}=? WHERE id=?",(value,household))
        audit(db,user["id"],"household_update",household,{"before":{k:old.get(k) for k in data},"after":data})


def activity(db,user,household,kind,note,activity_id=None,created=None,person=None):
    require(user,{"administrator","manager","fundraiser"})
    scoped(db,user,household)
    if person is not None and (not isinstance(person,str) or not db.execute(
            'SELECT 1 FROM people WHERE id=? AND household=?',(person,household)).fetchone()):
        raise ValueError('Choose a person linked to this household.')
    if kind not in STATUSES|{"note"} or len(note)>4000:
        raise ValueError("Invalid outcome or note exceeds 4,000 characters.")
    if kind!="note":
        update_household(db,user,household,{"status":kind})
    created=created or now()
    if kind in {"contacted","meeting scheduled","follow-up needed","donated"}:
        cooldown="donation_days" if kind=="donated" else "contact_days"
        until=(date.fromisoformat(created[:10])+timedelta(days=int(settings(db)[cooldown]))).isoformat()
        db.execute("UPDATE households SET pause_until=? WHERE id=?",(until,household))
    activity_id=activity_id or secrets.token_hex(8)
    db.execute("INSERT INTO activities VALUES (?,?,?,?,?,?)",(activity_id,household,created,kind,note,user["id"]))
    if person is not None:
        db.execute('INSERT INTO activity_people VALUES (?,?)',(activity_id,person))
    db.execute("UPDATE households SET last_activity=max(coalesce(last_activity,''),?) WHERE id=?",(created,household))
    audit(db,user["id"],"activity",household,{"kind":kind,**({'person':person} if person else {})})


def import_csv(db,user,kind,text):
    require(user,{"administrator","manager"})
    reader=csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    fields={"payments":{"payment_id","person_id","date","amount","kind","recurring"},
            "activities":{"activity_id","household_id","date","outcome","note"},
            "preferences":{"household_id","consent","opt_out","dnc","channel"}}
    if kind not in fields or not fields[kind].issubset(reader.fieldnames or []):
        raise ValueError("CSV columns do not match the selected import template.")
    rows=list(reader)
    if not rows or len(rows)>50000:
        raise ValueError("Use a CSV with 1 to 50,000 rows.")
    inserted=duplicates=0
    for n,row in enumerate(rows,2):
        try:
            if kind=="payments":
                person=db.execute("SELECT household FROM people WHERE id=?",(row["person_id"],)).fetchone()
                if not person: raise ValueError("Person does not link to a household")
                amount=float(row["amount"])
                if not math.isfinite(amount) or amount<=0: raise ValueError("Amount must be positive and finite")
                when=date.fromisoformat(row["date"])
                if when>date.today(): raise ValueError("Future payment date")
                if row["kind"] not in {"hard","soft"} or row["recurring"] not in {"0","1"}: raise ValueError("Invalid kind or recurring flag")
                if not row["payment_id"]: raise ValueError("Missing payment ID")
                existing=db.execute("SELECT * FROM gifts WHERE id=?",(row["payment_id"],)).fetchone()
                if existing:
                    if (existing["person"],existing["date"],existing["amount"],existing["kind"],existing["recurring"])!=(row["person_id"],row["date"],amount,row["kind"],int(row["recurring"])):
                        raise ValueError("Payment ID conflicts with an existing event")
                    duplicates+=1; continue
                event=db.execute("SELECT 1 FROM gifts WHERE person=? AND date=? AND amount=? AND kind=?",(row["person_id"],row["date"],amount,row["kind"])).fetchone()
                if event: duplicates+=1; continue
                db.execute("INSERT INTO gifts VALUES (?,?,?,?,?,?,?)",(row["payment_id"],row["person_id"],person["household"],row["date"],amount,row["kind"],int(row["recurring"])))
                fiscal=when.year+(when.month>=7)
                # Live FY totals only include payments in the current operating fiscal year.
                operating=date.today().year+(date.today().month>=7)
                if fiscal==operating and settings(db).get('review_capacity_status')!='chosen':
                    db.execute("UPDATE households SET current=current+? WHERE id=? AND primary_person=?",(amount,person["household"],row["person_id"]))
                pause=(when+timedelta(days=int(settings(db)["donation_days"]))).isoformat()
                flag="Major new gift" if amount>=float(settings(db)["major_gift"]) else "New donation"
                if row["recurring"]=="1": flag+=" · Recurring signup"
                db.execute("UPDATE households SET pause_until=max(coalesce(pause_until,''),?),flags=?,recurring=max(recurring,?) WHERE id=?",(pause,flag,int(row["recurring"]),person["household"]))
                audit(db,user["id"],"donation",person["household"],{"amount":amount,"payment":row["payment_id"]})
            elif kind=="activities":
                date.fromisoformat(row["date"])
                if row["date"]>date.today().isoformat(): raise ValueError("Future activity date")
                if db.execute("SELECT 1 FROM activities WHERE id=?",(row["activity_id"],)).fetchone(): duplicates+=1; continue
                activity(db,user,row["household_id"],row["outcome"],row["note"],row["activity_id"],row["date"])
            else:
                if any(row[k] not in {"0","1"} for k in ("consent","opt_out","dnc")): raise ValueError("Flags must be 0 or 1")
                update_household(db,user,row["household_id"],{**{k:int(row[k]) for k in ("consent","opt_out","dnc")},"channel":row["channel"]})
            inserted+=1
        except (ValueError,sqlite3.IntegrityError) as error:
            raise ValueError(f"Row {n}: {error}. Entire import rolled back.") from error
    audit(db,user["id"],"import",kind,{"inserted":inserted,"duplicates":duplicates,"checks":["person linkage","household linkage","positive amounts","unique payments","soft-credit deduplication"]})
    return {"inserted":inserted,"duplicates":duplicates}


def create_experiment(db,user,queue,fraction):
    require(user,{"administrator","manager"})
    if settings(db).get('outreach_mode')=='giving_growth_review':
        raise ValueError('The 1,000-household dollar-growth review policy is selected. Replacement enrollment requires verified roster, consent and an experiment protocol.')
    if active_pilot(db):
        raise ValueError("An outreach pilot is active. Its assignments are frozen; do not randomize it again.")
    if queue not in {"major","growth"} or not .05<=fraction<=.5: raise ValueError("Choose a queue and a 5%–50% holdout.")
    rows=[r for r in list_households(db,user) if r["queue"]==queue and r["contactable"] and not r["experiment"] and r["status"]=="ready"]
    if len(rows)<10: raise ValueError("At least 10 eligible uncontacted households required.")
    secrets.SystemRandom().shuffle(rows)
    experiment=secrets.token_hex(8); cutoff=max(1,round(len(rows)*fraction))
    db.execute("INSERT INTO experiments VALUES (?,?,?,?,?)",(experiment,now(),queue,fraction,user["id"]))
    for i,row in enumerate(rows):
        db.execute("INSERT INTO arms VALUES (?,?,?,?)",(experiment,row["id"],"holdout" if i<cutoff else "outreach",row["assigned"]))
    audit(db,user["id"],"randomize",experiment,{"queue":queue,"households":len(rows),"holdout":cutoff})
    return {"experiment":experiment,"households":len(rows),"holdout":cutoff}


def start_pilot(db,user,capacity=1000,holdout_fraction=.2):
    """Freeze top eligible major prospects, then randomize within giving/assignee strata.

    Starting again is idempotent. There is no automatic replacement of opt-outs
    or crossover from holdout, preserving intention-to-treat attribution.
    """
    require(user,{"administrator","manager"})
    if settings(db).get('outreach_mode')=='giving_growth_review':
        raise ValueError('The previous pilot is archived. The 1,000-household dollar-growth capacity is chosen; a replacement needs roster, consent and experiment review.')
    if settings(db).get("data_mode")!="synthetic":
        raise ValueError("This MVP pilot supports synthetic data only.")
    existing=active_pilot(db)
    if existing:
        return {"id":existing["id"],"unchanged":True,**pilot_summary(db,user)}
    if capacity<1 or not .05<=holdout_fraction<=.5:
        raise ValueError("Choose positive contact capacity and a 5%–50% holdout fraction.")
    pool_size=math.ceil(capacity/(1-holdout_fraction))
    pool=[r for r in list_households(db,user) if r["queue"]=="major" and r["contactable"] and not r["experiment"] and r["status"]=="ready"]
    pool=sorted(pool,key=lambda r:(r["rank"],r["id"]))[:pool_size]
    if len(pool)<pool_size:
        raise ValueError(f"Pilot needs {pool_size} eligible, ready, experiment-free major households; only {len(pool)} available.")
    experiment=secrets.token_hex(8);created=now();review=str(date.today()+timedelta(days=90));run=latest_run(db)
    db.execute("INSERT INTO experiments VALUES (?,?,?,?,?)",(experiment,created,"major",holdout_fraction,user["id"]))
    db.execute("INSERT INTO pilots VALUES (?,?,?,?,?,?)",(experiment,run["id"],capacity,created,review,"active"))
    # Balance treatment/holdout counts by fundraiser and giving band, then use
    # largest remainders to obtain exactly the requested contact capacity.
    strata={}
    for r in pool:
        band="600+" if r["current"]>=600 else "300–599" if r["current"]>=300 else "51–299"
        strata.setdefault((r["assigned"],band),[]).append(r)
    holdout_n=pool_size-capacity
    allocation={key:len(rows)*holdout_n//pool_size for key,rows in strata.items()}
    remainder=holdout_n-sum(allocation.values())
    ordered=sorted(strata,key=lambda key:(-(len(strata[key])*holdout_n%pool_size),str(key)))
    for key in ordered[:remainder]:allocation[key]+=1
    rng=secrets.SystemRandom()
    for key,rows in strata.items():
        rng.shuffle(rows)
        for i,r in enumerate(rows):
            arm="holdout" if i<allocation[key] else "outreach"
            db.execute("INSERT INTO arms VALUES (?,?,?,?)",(experiment,r["id"],arm,r["assigned"]))
    audit(db,user["id"],"pilot_started",experiment,{"source_run":run["id"],"eligible_pool":pool_size,"outreach":capacity,"holdout":holdout_n,"review_date":review,"strata":"fundraiser at enrollment × giving band","ranking":"current-giving baseline","replacement":"none","synthetic":True})
    return {"id":experiment,"unchanged":False,**pilot_summary(db,user)}


def pilot_summary(db,user):
    pilot=active_pilot(db)
    if not pilot:return {"active":False}
    rows=list_households(db,user)
    outreach=[r for r in rows if r["pilot_state"]=="outreach"]
    return {"active":True,"id":pilot["id"],"created":pilot["created"],"review_date":pilot["review_date"],
      "source_run":pilot["source_run"],"capacity":pilot["capacity"],"outreach":len(outreach),
      "ready":sum(r["contactable"] for r in outreach),"holdout":sum(r["pilot_state"]=="holdout" for r in rows),
      "major_reserve":sum(r["queue"]=="major" and r["pilot_state"]=="reserve" for r in rows),
      "contacted":sum(r["status"]=="contacted" for r in outreach),"scoped":user["role"]=="fundraiser"}


def measurement(db,user):
    require(user,{"administrator","manager","analyst"})
    return [dict(r) for r in db.execute("""SELECT a.experiment,e.queue,a.arm,u.name fundraiser,count(*) households,
      sum(CASE WHEN EXISTS(SELECT 1 FROM activities x WHERE x.household=a.household AND x.kind='contacted' AND x.created>=e.created) THEN 1 ELSE 0 END) contacted,
      sum(CASE WHEN EXISTS(SELECT 1 FROM gifts g WHERE g.household=a.household AND g.kind='hard' AND g.date>=substr(e.created,1,10)) THEN 1 ELSE 0 END) donors,
      sum(coalesce((SELECT sum(g.amount) FROM gifts g WHERE g.household=a.household AND g.kind='hard' AND g.date>=substr(e.created,1,10)),0)) hard_giving
      FROM arms a JOIN experiments e ON e.id=a.experiment LEFT JOIN users u ON u.id=a.assigned
      GROUP BY a.experiment,e.queue,a.arm,a.assigned""")]


def export_list(db,user):
    require(user,{"administrator","manager","fundraiser"})
    if review_hold(db):
        raise ValueError('The 1,000-household review list is selected. Outreach exports remain on hold pending roster, consent and accounting review.')
    rows=[r for r in list_households(db,user) if r["contactable"]]
    output=io.StringIO(); fields=["id","name","queue","tier","rank","current","former","fundraiser","channel","status","last_activity","experiment","arm"]
    writer=csv.DictWriter(output,fieldnames=fields,extrasaction="ignore"); writer.writeheader()
    for row in rows:
        safe={k:("'"+v if isinstance(v,str) and v.startswith(("=","+","-","@")) else v) for k,v in row.items()}
        writer.writerow(safe)
    audit(db,user["id"],"export",detail={"households":len(rows)})
    return output.getvalue()
