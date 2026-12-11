"""Score-date-safe portfolio analytics over existing synthetic model artifacts.

No fitting, enrollment, assignment, or changes to the operational roster occur here.
The portfolio previews the fixed 1,000-household dollar-growth review ranking.
"""
import csv
import hashlib
import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import donation_value_bridge
import store

OUTPUT=donation_value_bridge.OUTPUT


@lru_cache(maxsize=2)
def artifacts(directory, fingerprint):
    root = Path(directory)
    manifest = json.loads((root / 'manifest.json').read_text())
    digest = hashlib.sha256((root / 'household_rankings.csv').read_bytes()).hexdigest()
    if not manifest.get('synthetic') or digest != manifest['rankings_sha256']:
        raise ValueError('Analytics requires verified synthetic ranking artifacts.')
    def read(name):
        with (root / name).open() as file:
            return list(csv.DictReader(file))
    ranking = read('household_rankings.csv')
    ids = {row['household_id'] for row in ranking[:1000]}
    if len(ids) != len(ranking[:1000]):
        raise ValueError('Duplicate household in ranking artifact.')
    history = defaultdict(dict)
    score_fy = int(ranking[0]['score_fy']) if ranking else int(manifest['score_date'][:4])
    for row in read('household_history.csv'):
        if row['household_id'] in ids and int(row['fy']) <= score_fy:
            history[row['household_id']][int(row['fy'])] = float(row['recognized_giving'])
    return {
        'manifest': manifest, 'ranking': ranking, 'history': dict(history),
        'curves': read('cv_average.csv'), 'folds': read('fold_metrics.csv'),
        'intervals': read('bootstrap_intervals.csv'),
        'history_sha256': hashlib.sha256((root / 'household_history.csv').read_bytes()).hexdigest(),
    }


def dashboard(db, user):
    root = OUTPUT
    names = ('manifest.json', 'household_rankings.csv', 'household_history.csv',
             'cv_average.csv', 'fold_metrics.csv', 'bootstrap_intervals.csv')
    if not all((root / name).exists() for name in names):
        return {'available': False, 'reason': 'Run the donation-value analysis to create dashboard artifacts.'}
    data = artifacts(str(root), tuple((root / name).stat().st_mtime_ns for name in names))
    known = {row['id']: dict(row) for row in db.execute('''
        SELECT h.*,u.name fundraiser FROM households h LEFT JOIN users u ON u.id=h.assigned
    ''')}
    rows = []
    for raw in data['ranking'][:1000]:
        hid = raw['household_id']
        op = known.get(hid)
        if user['role'] == 'fundraiser' and (not op or op['assigned'] != user['id']):
            continue
        rows.append({
            'id': hid, 'name': op['name'] if op else 'Demo household ' + hid,
            'rank': int(raw['rank']), 'current': float(raw['current']),
            'current_hard': float(raw['current_hard']),
            'previous': float(raw['previous']) if raw['previous'] else None,
            'method': raw.get('method','Net hard-credit growth'), 'former': bool(int(raw['prior_major'])),
            'recurring': bool(int(raw['is_recurring_t'])),
            'history': data['history'].get(hid, {}),
            'in_workspace': op is not None,
            'assigned': op['assigned'] if op else None,
            'fundraiser': op['fundraiser'] if op else None,
            'status': op['status'] if op else 'not imported',
            'last_activity': op['last_activity'] if op else None,
            'pause_until': op['pause_until'] if op else None,
            'consent': bool(op and op['consent']),
            'restricted': bool(op and (op['opt_out'] or op['dnc'] or op['channel'] == 'none')),
            'operationally_eligible': bool(op and store.eligible(op)),
        })
    boundaries = []
    for capacity in (1000,):
        ranked = data['ranking']
        if len(ranked) >= capacity:
            score = ranked[capacity - 1]['ranking_score']
            ties = [int(r['rank']) for r in ranked if r['ranking_score'] == score]
            boundaries.append({'capacity': capacity, 'tie_first': min(ties), 'tie_last': max(ties),
                               'crosses_boundary': min(ties) <= capacity < max(ties)})
    return {
        'available': True, 'rows': rows, 'scoped': user['role'] == 'fundraiser',
        'manifest': data['manifest'], 'curves': data['curves'], 'folds': data['folds'],
        'intervals': data['intervals'], 'boundaries': boundaries,
        'history_sha256': data['history_sha256'], 'loaded_at': store.now(),
        'review_required': store.review_hold(db),
    }
