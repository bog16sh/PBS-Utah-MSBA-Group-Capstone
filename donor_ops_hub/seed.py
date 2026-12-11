"""Synchronize the current synthetic 1,000-household review roster safely."""
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import store
from demo_team import sync_staff

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from review_policy import REVIEW_CAPACITY


def sync_member_history(db, manifest):
    from household_members import sync_history
    source=manifest['sources']['giving']
    return sync_history(db,ROOT/source['path'],manifest['score_date'],source['sha256'],actor='seed')


def sync_roster(db, ranking, history, mapping, actor='seed'):
    """Preserve staff work and reject person links that require a real merge."""
    if len(ranking)!=REVIEW_CAPACITY or not ranking.household_id.is_unique:
        raise ValueError('Roster requires exactly 1,000 unique review households.')
    ids=set(ranking.household_id.astype(str))
    members={}
    for person,hid in mapping.items():
        if hid in ids:members.setdefault(hid,[]).append(person)
    existing_people={r['id']:r['household'] for r in db.execute('SELECT id,household FROM people')}
    for hid in ids:
        if not members.get(hid):raise ValueError('Review household has no valid person links.')
        if any(person in existing_people and existing_people[person]!=hid for person in members[hid]):
            raise ValueError('Person link conflicts with an existing household; merge review required.')
    added=0
    for row in ranking.to_dict('records'):
        hid=str(row['household_id'])
        values=(float(row['current']),float(row['previous']) if pd.notna(row['previous']) else None,
                int(row['is_recurring_t']),int(row['prior_major']),json.dumps(history.get(hid,[])))
        existing=db.execute('SELECT 1 FROM households WHERE id=?',(hid,)).fetchone()
        if not existing:
            db.execute('''INSERT INTO households
                (id,name,primary_person,current,previous,recurring,former,history,consent,channel,flags)
                VALUES (?,?,?,?,?,?,?,?,0,'none',?)''',
                (hid,'Demo household '+hid,min(members[hid]),*values,
                 'Synthetic roster; contact consent, channel and assignment require review.'))
            added+=1
        else:
            db.execute('''UPDATE households SET current=?,previous=?,recurring=max(coalesce(recurring,0),?),
                former=?,history=? WHERE id=?''',(*values,hid))
        for person in members[hid]:
            db.execute('INSERT OR IGNORE INTO people VALUES (?,?,?)',(person,hid,'Demo member '+person))
    store.audit(db,actor,'review_roster_sync',detail={'review_households':len(ids),'added':added,
                'new_contact_preferences':'unknown; consent false and channel none',
                'existing_assignments_notes_preferences':'preserved'})
    return {'review_households':len(ids),'added':added}


def seed(path=store.DB):
    from donation_value_bridge import OUTPUT, analysis, stage
    import giving_growth_modeling as features
    db=store.connect(path);store.initialize(db)
    with db:
        sync_staff(db, 'seed')
        db.execute("INSERT OR REPLACE INTO settings VALUES ('demo_workflow_enabled','1')")
    verified=analysis(db,{'id':'seed','role':'manager'})
    if not verified.get('available') or verified['manifest'].get('review_capacity')!=REVIEW_CAPACITY:
        raise ValueError('Render group_modeling.qmd before synchronizing the current roster.')
    manifest=verified['manifest']
    review_path=OUTPUT/'household_review_list.csv'
    if hashlib.sha256(review_path.read_bytes()).hexdigest()!=manifest['review_list_sha256']:
        raise ValueError('Review list artifact hash mismatch.')
    digest=manifest['review_list_sha256']
    if store.settings(db).get('review_roster_digest')==digest:
        with db:
            result=stage(db,'seed')
            sync_member_history(db,manifest)
        db.close();print('Current review roster unchanged; preferences and notes preserved.')
        return result
    # Back up an existing local demo before its one-time roster migration.
    if db.execute('SELECT count(*) FROM households').fetchone()[0]:
        backup=Path(path).parent/'backups'/('before_review_roster_'+store.now().replace(':','-')+'.sqlite3')
        backup.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(backup) as destination:db.backup(destination)
    people=pd.read_csv(ROOT/'outputs/modeling_v1/person_year_features_v1.csv',
                       usecols=['constituent_id','spouse_id'],dtype='string')
    mapping=features.household_mapping(people)
    ranking=pd.read_csv(review_path,dtype={'household_id':'string'})
    history_frame=pd.read_csv(OUTPUT/'household_history.csv',dtype={'household_id':'string'})
    cutoff=int(manifest['score_date'][:4])
    history={}
    for row in history_frame.loc[history_frame.fy.le(cutoff)].itertuples(index=False):
        history.setdefault(row.household_id,[]).append({'year':int(row.fy),'giving':float(row.recognized_giving)})
    with db:
        db.execute('BEGIN IMMEDIATE')
        result=sync_roster(db,ranking,history,mapping)
        sync_member_history(db,manifest)
        db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('review_roster_digest',digest))
        stage(db,'seed')
    db.close();print(json.dumps(result,indent=2))
    return result


if __name__=='__main__':seed()
