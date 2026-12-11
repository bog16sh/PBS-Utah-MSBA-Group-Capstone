"""Verified, scoped previews for the exploratory donation-dollar comparison."""
import csv
import hashlib
import json
from pathlib import Path

import store

OUTPUT = Path(__file__).resolve().parents[1] / 'outputs/donation_value'


def analysis(db, user):
    manifest_path = OUTPUT / 'manifest.json'
    if not manifest_path.exists():
        return {'available': False}
    manifest = json.loads(manifest_path.read_text())
    for filename, key in [('household_rankings.csv','rankings_sha256'),
                          ('all_ranking_previews.csv','previews_sha256')]:
        if not manifest.get('synthetic') or hashlib.sha256((OUTPUT/filename).read_bytes()).hexdigest() != manifest.get(key):
            raise ValueError('Donation-value preview requires verified synthetic artifacts.')
    def read(name):
        with (OUTPUT/name).open() as file:
            return list(csv.DictReader(file))
    known = {r['id']:dict(r) for r in db.execute('''
        SELECT h.id,h.name,h.assigned,u.name fundraiser FROM households h
        LEFT JOIN users u ON u.id=h.assigned
    ''')}
    rows = []
    for raw in read('all_ranking_previews.csv'):
        existing = known.get(raw['household_id'], {})
        if user['role']=='fundraiser' and existing.get('assigned') != user['id']:
            continue
        rows.append({'id':raw['household_id'], 'name':existing.get('name','Demo household '+raw['household_id']),
                     'rank':int(raw['rank']), 'method':raw['method'],
                     'current':float(raw['current']), 'current_hard':float(raw['current_hard']),
                     'previous':float(raw['previous']) if raw['previous'] else None,
                     'former':bool(int(raw['prior_major'])), 'recurring':bool(int(raw['is_recurring_t'])),
                     'assigned':existing.get('assigned'), 'fundraiser':existing.get('fundraiser'),
                     'in_workspace':bool(existing)})
    return {'available':True, 'manifest':manifest, 'rankings':rows,
            'metrics':[r for r in read('cv_average.csv') if int(r.get('capacity',1000))==1000],
            'folds':[r for r in read('fold_metrics.csv') if int(r.get('capacity',1000))==1000],
            'intervals':[r for r in read('bootstrap_intervals.csv') if int(r.get('capacity',1000))==1000],
            'specifications':read('specifications.csv'),
            'scoped':user['role']=='fundraiser',
            'review_required':store.review_hold(db)}


def stage(db, actor='manager'):
    """Record the chosen review policy without enrolling or contacting anyone."""
    data=analysis(db, {'id':actor,'role':'manager'})
    if not data['available']:raise ValueError('Build the current donation-value analysis first.')
    manifest=data['manifest']
    if manifest.get('review_capacity')!=1000:
        raise ValueError('Regenerate artifacts for the fixed 1,000-household policy.')
    primary=[r for r in data['rankings'] if r['method']==manifest['selected_specification']]
    if len(primary)!=1000 or len({r['id'] for r in primary})!=1000:
        raise ValueError('The chosen review policy requires exactly 1,000 unique households.')
    policy={key:manifest[key] for key in ('policy_version','review_capacity','selected_specification','rankings_sha256')}
    digest=hashlib.sha256(json.dumps(policy,sort_keys=True).encode()).hexdigest()
    current=store.settings(db)
    if current.get('review_policy_digest')==digest:
        return {'unchanged':True,**policy}
    db.execute("UPDATE pilots SET status='superseded_dollar_growth_policy' WHERE status='active'")
    for key,value in [('review_policy_digest',digest),('review_capacity','1000'),
                      ('review_objective','net_hard_credit_growth'),('review_capacity_status','chosen'),
                      ('outreach_mode','giving_growth_review')]:
        db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(key,value))
    run=store.secrets.token_hex(8)
    metadata={**policy,'score_date':manifest['score_date'],
              'status':'Review only; verify roster, consent and credit mix before replacement enrollment',
              'source':'outputs/donation_value/manifest.json'}
    db.execute('INSERT INTO runs VALUES (?,?,?,?,?)',(run,store.now(),manifest['score_date'],'donation_value_review',json.dumps(metadata)))
    store.audit(db,actor,'review_policy_selected',run,metadata)
    return {'unchanged':False,'run':run,**metadata}


if __name__=='__main__':
    db=store.connect();store.initialize(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        print(json.dumps(stage(db),indent=2))
