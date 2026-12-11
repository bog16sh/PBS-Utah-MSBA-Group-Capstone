"""Role-scoped, computed business metrics for PBS Giving 360; no model fitting."""
from collections import Counter, defaultdict
import csv
import io
from datetime import date
import math

import store
import workspace

BANDS = [
    ('under50', '$0–<$50', 0, 50), ('50to150', '$50–<$150', 50, 150),
    ('150to300', '$150–<$300', 150, 300), ('300to600', '$300–<$600', 300, 600),
    ('600plus', '$600+', 600, math.inf), ('unknown', 'Unknown direct giving', None, None),
]
FILTER_KEYS = {'owner', 'band', 'status', 'tag'}
SPECIAL_STATUSES = {'permission_needed', 'restricted', 'followups', 'unreviewed'}


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def band_for(value):
    amount = number(value)
    if amount is None or amount < 0:
        return 'unknown'
    return next(key for key, _, low, high in BANDS if low is not None and low <= amount < high)


def next_step(row):
    if row['opt_out'] or row['dnc']:
        return 'Respect the restriction', 'Do not contact. Keep the household preference visible to the team.'
    if row['status'] in {'excluded', 'declined', 'paused'}:
        return 'Keep outreach paused', 'Review the recorded status before planning any further action.'
    if not row['assigned']:
        return 'Assign a household owner', 'A manager can coordinate one shared review for the household.'
    if not row['consent'] or row['channel'] == 'none':
        return 'Verify contact preferences', 'Check the approved records for permission and a preferred channel before outreach.'
    if row.get('pause_until') and row['pause_until'] >= date.today().isoformat():
        return 'Wait for the cooldown', 'Review the history internally; the contact pause is still active.'
    if row['status'] in {'follow-up needed', 'meeting scheduled'}:
        return 'Review the next follow-up', 'Check the last update and confirm the next step with the assigned owner.'
    if row['former']:
        return 'Review the giving relationship', 'Past major-donor history is context for review, not a promised future gift.'
    if row['recurring']:
        return 'Review the recurring relationship', 'Confirm the current gift arrangement before considering a conversation.'
    return 'Review giving history', 'Prepare a relevant next step using the household record and preferences.'


def validate_filters(db, filters):
    if filters is None:
        filters = {}
    if not isinstance(filters, dict) or set(filters) - FILTER_KEYS:
        raise ValueError('Unsupported workspace filter.')
    result = {key: filters.get(key, '') for key in FILTER_KEYS}
    if any(not isinstance(v, str) or len(v) > 100 for v in result.values()):
        raise ValueError('Invalid workspace filter.')
    owners = {r['id'] for r in db.execute('SELECT id FROM users')}
    if result['owner'] not in owners | {'', 'unassigned'}:
        raise ValueError('Choose an available owner.')
    if result['band'] not in {'', *(b[0] for b in BANDS)}:
        raise ValueError('Choose an available direct-giving band.')
    if result['status'] not in {'', *store.STATUSES, *SPECIAL_STATUSES}:
        raise ValueError('Choose an available status.')
    if result['tag'] not in {'', 'former', 'recurring'}:
        raise ValueError('Choose an available household tag.')
    return result


def matches(row, filters):
    owner = filters['owner']
    if owner and (bool(row['assigned']) if owner == 'unassigned' else row['assigned'] != owner):
        return False
    if filters['band'] and band_for(row.get('current_hard')) != filters['band']:
        return False
    if filters['tag'] and not row[filters['tag']]:
        return False
    status = filters['status']
    if status in SPECIAL_STATUSES:
        return {
            'permission_needed': not row['consent'] or row['channel'] == 'none',
            'restricted': row['opt_out'] or row['dnc'],
            'followups': row['status'] in {'follow-up needed', 'meeting scheduled'},
            'unreviewed': not row['last_activity'],
        }[status]
    return not status or row['status'] == status


def summarize(rows, cutoff=None):
    n = len(rows)
    amounts = [v for r in rows if (v := number(r.get('current_hard'))) is not None]
    today = date.today().isoformat()
    metrics = {
        'households': n, 'direct_giving': sum(amounts), 'direct_known': len(amounts),
        'assigned': sum(bool(r['assigned']) for r in rows),
        'unassigned': sum(not r['assigned'] for r in rows),
        'permission_gaps': sum(not r['consent'] or r['channel'] == 'none' for r in rows),
        'contact_ready': sum(r['can_contact'] for r in rows),
        'followups': sum(r['status'] in {'follow-up needed', 'meeting scheduled'} for r in rows),
        'recurring': sum(r['recurring'] for r in rows), 'former': sum(r['former'] for r in rows),
        'restricted': sum(r['opt_out'] or r['dnc'] for r in rows),
        'cooldown': sum(bool(r.get('pause_until') and r['pause_until'] >= today) for r in rows),
        'reviewed': sum(bool(r['last_activity']) for r in rows),
    }
    for numerator, key in [('assigned', 'ownership_rate'), ('recurring', 'recurring_rate'),
                           ('contact_ready', 'ready_rate')]:
        metrics[key] = metrics[numerator] / n if n else None
    counts = Counter(band_for(r.get('current_hard')) for r in rows)
    distribution = [{'key': key, 'label': label, 'households': counts[key],
                     'share': counts[key] / n if n else None} for key, label, _, _ in BANDS]
    history = defaultdict(lambda: {'recognized': 0., 'coverage': 0})
    cutoff_fy = int(cutoff[:4]) if cutoff else date.today().year
    for row in rows:
        for year, value in row.get('history', {}).items():
            try:
                year = int(year)
            except (TypeError, ValueError):
                continue
            amount = number(value)
            if year > cutoff_fy or amount is None:
                continue
            history[year]['recognized'] += amount
            history[year]['coverage'] += 1
    years = sorted(history)
    complete = []
    if years:
        for row in rows:
            values = {int(y): number(v) for y, v in row.get('history', {}).items()
                      if str(y).isdigit() and int(y) in years}
            if all(values.get(year) is not None for year in years):
                complete.append(values)
    balanced_history = [{'year': year, 'recognized': sum(r[year] for r in complete),
                         'coverage': len(complete)} for year in years] if complete else []
    owners = defaultdict(lambda: {'households': 0, 'followups': 0, 'direct_giving': 0.})
    owner_names = {}
    for row in rows:
        key = row['assigned'] or 'unassigned'
        owner_names[key] = row['fundraiser'] or 'Unassigned'
        owners[key]['households'] += 1
        owners[key]['followups'] += row['status'] in {'follow-up needed', 'meeting scheduled'}
        owners[key]['direct_giving'] += number(row.get('current_hard')) or 0
    return {
        'metrics': metrics, 'distribution': distribution,
        'history': [{'year': year, **values} for year, values in sorted(history.items())],
        'balanced_history': balanced_history, 'history_balanced_households': len(complete),
        'owners': [{'id': key, 'name': owner_names[key], **values}
                   for key, values in sorted(owners.items(), key=lambda item: -item[1]['households'])],
    }


def dashboard(db, user, filters=None):
    filters = validate_filters(db, filters)
    source = workspace.dashboard(db, user)
    rows = []
    for original in source['rows']:
        if matches(original, filters):
            row = dict(original)
            row['next_step'], row['next_step_detail'] = next_step(row)
            row['band'] = band_for(row.get('current_hard'))
            rows.append(row)
    result = summarize(rows, source['giving_as_of'])
    ids = {r['id'] for r in rows}
    names = {r['id']: r['name'] for r in rows}
    recent = []
    # Restrict before returning anything; even the feed never exposes another owner's record.
    for activity in db.execute('SELECT household,created,kind FROM activities ORDER BY created DESC LIMIT 5000'):
        if activity['household'] in ids:
            recent.append({**dict(activity), 'name': names[activity['household']]})
            if len(recent) >= 6:
                break
    metrics = result['metrics']
    actions = []
    if user['role'] in {'manager', 'administrator'} and metrics['unassigned']:
        actions.append({'key': 'ownership', 'title': 'Give each household a clear owner',
                        'count': metrics['unassigned'], 'label': 'households unassigned',
                        'detail': 'Coordinate one review and one shared plan per household.',
                        'view': 'team', 'filter': {'owner': 'unassigned'}, 'tone': 'amber'})
    for count, key, title, label, detail, fil in [
        (metrics['permission_gaps'], 'preferences', 'Resolve permission gaps before outreach',
         'households need preferences checked', 'Verify the approved records. Giving history does not imply consent.', {'status': 'permission_needed'}),
        (metrics['followups'], 'followups', 'Close the loop on planned follow-ups',
         'households have a next step', 'Review the last update with the assigned fundraiser.', {'status': 'followups'}),
        (metrics['former'], 'former', 'Bring past major-donor history into the review',
         'households carry a former-major tag', 'Use relationship context without assuming a future gift.', {'tag': 'former'}),
        (metrics['recurring'], 'recurring', 'Review recurring relationships thoughtfully',
         'households have recurring-gift history', 'Confirm the current arrangement before proposing changes.', {'tag': 'recurring'}),
    ]:
        if count:
            actions.append({'key': key, 'title': title, 'count': count, 'label': label,
                            'detail': detail, 'view': 'households', 'filter': fil,
                            'tone': 'amber' if key == 'preferences' else 'teal'})
    result.update({key: source[key] for key in ('available', 'synthetic', 'scope', 'giving_as_of',
                                               'loaded_at', 'outreach_paused', 'review_capacity')})
    result.update({'rows': rows, 'filters': filters, 'actions': actions, 'recent': recent,
                   'scope_total': len(source['rows']),
                   'accounting_note': 'Direct giving is a historical positive-payment hard-credit proxy. Recognized giving includes soft credits. Neither is a revenue forecast.',
                   'refresh_note': 'Giving history is frozen at the scoring cutoff. Imported gifts and preferences update operations separately; live-year scoring and unattended scheduling still require deployment work.'})
    return result


def export_review(db, user, filters=None, search=''):
    """A review worksheet, never a contact-address export or permission override."""
    data = dashboard(db, user, filters)
    if not isinstance(search, str) or len(search) > 200:
        raise ValueError('Use a search of at most 200 characters.')
    rows = [r for r in data['rows'] if search.casefold() in
            (r['name'] + ' ' + r['id'] + ' ' + (r['fundraiser'] or '')).casefold()]
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(['household_id', 'priority', 'annual_direct_giving', 'giving_as_of',
                     'owner', 'status', 'next_review_step', 'review_only', 'contact_permitted'])
    for row in rows:
        writer.writerow([row['id'], row['rank'], row['current_hard'], data['giving_as_of'],
                         row['fundraiser'] or 'Unassigned', row['status'], row['next_step'],
                         1, int(row['can_contact'])])
    store.audit(db, user['id'], 'review_export', detail={'households': len(rows), 'review_only': True})
    return {'csv': output.getvalue(), 'households': len(rows), 'review_only': True}
