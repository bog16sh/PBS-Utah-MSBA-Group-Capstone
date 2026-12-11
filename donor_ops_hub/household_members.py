"""Household member evidence from saved analysis, never inferred from a spouse link."""
import csv
import hashlib
import math
from pathlib import Path


def sync_history(db, path, score_date, expected_sha256, actor='member-history'):
    """Refresh only member giving evidence from a verified, already prepared ledger.

    Future fiscal years are excluded. Missing members/years remain unknown; soft
    credit alone is never presented as evidence of a direct-paying donor.
    """
    import store
    path = Path(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha256:
        raise ValueError('Member history source hash does not match the analysis manifest.')
    cutoff = int(score_date[:4])
    people = {r['id'] for r in db.execute('SELECT id FROM people')}
    totals = {}
    seen = set()
    with path.open(newline='', encoding='utf-8') as source:
        reader = csv.DictReader(source)
        required = {'constituent_id', 'fy', 'hard_giving', 'recognized_giving'}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError('Member history source is missing prepared giving columns.')
        for raw in reader:
            person = raw['constituent_id']
            if person not in people:
                continue
            year = int(raw['fy'])
            if year > cutoff:
                continue
            key = (person, year)
            if key in seen:
                raise ValueError('Duplicate person/fiscal-year in member giving history.')
            seen.add(key)
            direct, recognized = float(raw['hard_giving']), float(raw['recognized_giving'])
            if not all(math.isfinite(v) and v >= 0 for v in (direct, recognized)):
                raise ValueError('Member giving amounts must be finite and nonnegative.')
            row = totals.setdefault(person, {'direct': 0., 'recognized': 0., 'current': None, 'last': None})
            row['direct'] += direct
            row['recognized'] += recognized
            if year == cutoff:
                row['current'] = direct
            if direct > 0:
                row['last'] = max(row['last'] or year, year)
    # Validate the whole source before changing the saved snapshot.
    db.execute('DELETE FROM member_giving')
    db.executemany('INSERT INTO member_giving VALUES (?,?,?,?,?,?,?)', [
        (person, score_date, r['direct'], r['recognized'], r['current'], r['last'], expected_sha256)
        for person, r in totals.items()
    ])
    store.audit(db, actor, 'member_history_refresh', detail={
        'members_with_history': len(totals), 'score_date': score_date,
        'source_sha256': expected_sha256, 'source': 'prepared recognized_giving_person_fy.csv',
    })
    return {'members_with_history': len(totals), 'score_date': score_date}


def people_detail(db, household, primary_person):
    """Caller must authorize the household first. No individual consent is inferred."""
    rows = db.execute('''SELECT p.id,p.name,m.score_date,m.direct_total,m.recognized_total,
        m.current_direct,m.last_direct_fy,
        coalesce(g.direct_total,0) imported_direct,g.last_direct_date
        FROM people p LEFT JOIN member_giving m ON m.person=p.id
        LEFT JOIN (SELECT person,sum(amount) direct_total,max(date) last_direct_date
          FROM gifts WHERE household=? AND kind='hard' GROUP BY person) g ON g.person=p.id
        WHERE p.household=? ORDER BY CASE WHEN p.id=? THEN 0 ELSE 1 END,p.name,p.id''',
        (household, household, primary_person)).fetchall()
    result = []
    for raw in rows:
        r = dict(raw)
        historical = (r['direct_total'] or 0) > 0
        imported = r['imported_direct'] > 0
        evidence = ('historical_and_imported' if historical and imported else
                    'historical' if historical else 'imported' if imported else
                    'credited_only' if (r['recognized_total'] or 0) > 0 else 'unconfirmed')
        result.append({
            'id': r['id'], 'name': r['name'], 'is_primary_record': r['id'] == primary_person,
            'recorded_donor': historical or imported, 'giving_evidence': evidence,
            'history_as_of': r['score_date'], 'historical_direct_total': r['direct_total'],
            'score_year_direct': r['current_direct'], 'last_direct_fy': r['last_direct_fy'],
            'imported_direct_total': r['imported_direct'], 'last_imported_direct_date': r['last_direct_date'],
            'individual_contact_verified': False,
        })
    return result
