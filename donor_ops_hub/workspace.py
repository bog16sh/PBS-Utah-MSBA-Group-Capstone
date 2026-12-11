"""Daily staff workspace: scoped households and actionable contact restrictions.

Model evidence stays in separate research endpoints. Contact permission remains
the domain service's decision and is rechecked on every attempted contact.
"""
import json
from datetime import date

import analytics
import store


def dashboard(db, user):
    source=store.list_households(db,user)
    prefs={row['id']:dict(row) for row in db.execute('SELECT * FROM households')}
    rules=store.settings(db)
    path=analytics.OUTPUT/'manifest.json'
    manifest=json.loads(path.read_text()) if path.exists() else {}
    paused=store.review_hold(db)
    member_counts={r['household']:r['members'] for r in db.execute(
        'SELECT household,count(*) members FROM people GROUP BY household')}
    rows=[]
    today=date.today().isoformat()
    for row in source:
        op=prefs.get(row['id'],{})
        reasons=[]
        if op.get('opt_out') or op.get('dnc'):reasons.append('Do not contact')
        if op.get('status') in {'excluded','declined','paused'}:
            reasons.append({'excluded':'Excluded from outreach','declined':'Declined further outreach','paused':'Household paused'}[op['status']])
        if not op.get('consent'):reasons.append('Contact permission needed')
        if op.get('channel','none')=='none':reasons.append('Contact preference needed')
        if op.get('pause_until') and op['pause_until']>=today:
            reasons.append('Contact paused through '+op['pause_until'])
        if row.get('arm')=='holdout':reasons.append('Reserved comparison household; do not contact')
        if paused:reasons.append('Demo outreach is paused')
        rows.append({
            'id':row['id'],'name':row['name'],'rank':row['rank'],
            'current_hard':row.get('current_hard'), 'current':row.get('current'),
            'previous':row.get('previous'), 'history':row.get('history',{}),
            'former':bool(row.get('former')),'recurring':bool(row.get('recurring')),
            'assigned':row.get('assigned'),'fundraiser':row.get('fundraiser'),
            'status':op.get('status','ready'),'last_activity':op.get('last_activity'),
            'pause_until':op.get('pause_until'),'channel':op.get('channel','none'),
            'consent':bool(op.get('consent')),'opt_out':bool(op.get('opt_out')),
            'dnc':bool(op.get('dnc')),'in_workspace':bool(op),
            'can_contact':bool(row.get('contactable')),'contact_blockers':reasons,
            'member_count':member_counts.get(row['id'],0),
        })
    return {'available':bool(manifest),'rows':rows,'scope':'assigned' if user['role']=='fundraiser' else 'team',
            'synthetic':rules.get('data_mode')=='synthetic','review_capacity':1000,
            'giving_as_of':manifest.get('score_date'),'loaded_at':store.now(),'outreach_paused':paused}
