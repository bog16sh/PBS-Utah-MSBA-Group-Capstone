"""Read-only analytics bridge and auditable retirement of the old-target pilot."""
import csv
import hashlib
import itertools
import json
from pathlib import Path

import store

OUTPUT=Path(__file__).resolve().parents[1]/'outputs/giving_growth'


def read_csv(name):
    with (OUTPUT/name).open() as file:
        return list(csv.DictReader(file))


def analysis(db,user):
    if not (OUTPUT/'manifest.json').exists():return {'available':False}
    manifest=json.loads((OUTPUT/'manifest.json').read_text())
    known={r['id']:dict(r) for r in db.execute('SELECT h.id,h.name,h.assigned,u.name fundraiser FROM households h LEFT JOIN users u ON u.id=h.assigned')}
    ranking=[]
    with (OUTPUT/'household_rankings.csv').open() as file:
        for row in itertools.islice(csv.DictReader(file),1000):
            existing=known.get(row['household_id'],{})
            if user['role']=='fundraiser' and existing.get('assigned')!=user['id']:continue
            ranking.append({'id':row['household_id'],'name':existing.get('name','Demo household '+row['household_id']),
                'rank':int(row['rank']),'current':float(row['current']),
                'previous':float(row['previous']) if row['previous'] else None,
                'ranking_score':float(row['ranking_score']),'method':row['method'],
                'former':int(row['prior_major']),'recurring':int(row['is_recurring_t']),
                'fundraiser':existing.get('fundraiser')})
    return {'available':True,'review_required':store.settings(db).get('outreach_mode')=='giving_growth_review',
        'manifest':manifest,'metrics':[r for r in read_csv('cv_average.csv') if int(r['capacity']) in (500,1000)],
        'intervals':read_csv('bootstrap_intervals.csv'),'stress':read_csv('stress_metrics.csv'),
        'specifications':read_csv('specifications.csv'),'rankings':ranking}


def stage(db,actor='manager'):
    if store.settings(db).get('review_capacity_status')=='chosen':
        raise ValueError('Growth-frequency staging is archived. Use the current 1,000-household donation-value policy.')
    manifest=json.loads((OUTPUT/'manifest.json').read_text())
    rank_hash=hashlib.sha256((OUTPUT/'household_rankings.csv').read_bytes()).hexdigest()
    if rank_hash!=manifest['rankings_sha256'] or not manifest['synthetic']:
        raise ValueError('Unverified or non-synthetic ranking artifact.')
    current=store.settings(db)
    if current.get('growth_analysis_hash')==rank_hash:
        return {'unchanged':True,'mode':current.get('outreach_mode')}
    retired=[dict(r) for r in db.execute("SELECT * FROM pilots WHERE status='active'")]
    db.execute("UPDATE pilots SET status='superseded_growth_target' WHERE status='active'")
    for key,value in [('outreach_mode','giving_growth_review'),('growth_analysis_hash',rank_hash)]:
        db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(key,value))
    run=store.secrets.token_hex(8)
    metadata={'target':manifest['target'],'specification':manifest['selected_specification'],
        'score_date':manifest['score_date'],'rankings_sha256':rank_hash,
        'retired_pilots':[r['id'] for r in retired],'capacity':'pending 500 versus 1000 decision',
        'status':'review only; no new randomization or contact export'}
    db.execute('INSERT INTO runs VALUES (?,?,?,?,?)',(run,store.now(),manifest['score_date'],'giving_growth_review',json.dumps(metadata)))
    store.audit(db,actor,'giving_growth_target_review',run,metadata)
    return {'unchanged':False,'run':run,**metadata}


if __name__=='__main__':
    db=store.connect();store.initialize(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        print(json.dumps(stage(db),indent=2))
