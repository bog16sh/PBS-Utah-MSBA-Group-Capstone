"""Check the running synthetic app over HTTP, optionally exercising local AI.

Run against a clean extracted demo: python3 donor_ops_hub/verify_giving360.py
--url http://127.0.0.1:8522 [--ai]. Does not change household records.
"""
import argparse
import csv
from http.cookiejar import CookieJar
import io
import json
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener


class Client:
    def __init__(self, root):
        self.root = root.rstrip('/')
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.csrf = ''

    def request(self, path, body=None, csrf=True):
        request = Request(self.root + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={'Content-Type': 'application/json', 'X-CSRF-Token': self.csrf if csrf else ''})
        with self.opener.open(request, timeout=50) as response:
            data = response.read()
            return json.loads(data) if 'application/json' in response.headers.get('Content-Type', '') else data.decode()

    def login(self, name):
        self.csrf = self.request('/api/login', {'id': name, 'password': 'Demo-Only-2026!'})['csrf']


def denied(client, path, body=None, csrf=True, code=403):
    try:
        client.request(path, body, csrf)
    except HTTPError as error:
        assert error.code == code, (path, error.code)
    else:
        raise AssertionError('Expected access rejection: ' + path)


def verify(root, ai=False):
    anonymous = Client(root)
    assert 'Giving 360' in anonymous.request('/')
    assert 'workspace.js' in anonymous.request('/classic')
    denied(anonymous, '/api/giving360')
    manager = Client(root)
    manager.login('manager')
    data = manager.request('/api/giving360', {'filters': {}})
    assert data['synthetic'] and data['metrics']['households'] == 1000
    assert data['metrics']['contact_ready'] == sum(r['can_contact'] for r in data['rows'])
    if data['outreach_paused']:
        assert data['metrics']['contact_ready'] == 0
    assert sum(r['households'] for r in data['distribution']) == 1000
    assert sum(r['households'] for r in data['owners']) == 1000
    assert all(r['year'] <= 2025 for r in data['history'])
    if data['balanced_history']:
        assert {r['coverage'] for r in data['balanced_history']} == {data['history_balanced_households']}
    hid = next(r['id'] for r in data['rows'] if not r['can_contact'])
    denied(manager, '/api/activity', {'household': hid, 'kind': 'note', 'note': 'Must not be saved'}, csrf=False)
    before = manager.request('/api/household/' + hid)
    denied(manager, '/api/assistant', {'task': 'donor_message', 'household': hid}, code=400)
    assert manager.request('/api/household/' + hid)['activities'] == before['activities']
    staff = Client(root)
    staff.login('avery')
    own = staff.request('/api/giving360', {'filters': {}})
    assert own['scope'] == 'assigned' and own['rows']
    assert all(r['assigned'] == 'avery' for r in own['rows'])
    forbidden = next(r['id'] for r in data['rows'] if r['assigned'] != 'avery')
    denied(staff, '/api/household/' + forbidden)
    denied(staff, '/api/assistant', {'task': 'household_brief', 'household': forbidden})
    export = staff.request('/api/giving360/export', {'filters': {}})
    csv_rows = list(csv.DictReader(io.StringIO(export['csv'])))
    assert {r['household_id'] for r in csv_rows} == {r['id'] for r in own['rows']}
    permissions = {r['id']: str(int(r['can_contact'])) for r in own['rows']}
    assert all(r['review_only'] == '1' and r['contact_permitted'] == permissions[r['household_id']] for r in csv_rows)
    analyst = Client(root)
    analyst.login('analyst')
    denied(analyst, '/api/update', {'household': hid, 'fields': {'consent': 1}})
    denied(analyst, '/api/assistant', {'task': 'review_plan', 'household': hid})
    local = manager.request('/api/assistant/status')
    generated = None
    if ai:
        brief = manager.request('/api/assistant', {'task': 'weekly_brief', 'filters': {'owner': 'avery'}})
        assert brief['scope_count'] == own['metrics']['households']
        assert brief['text'] and brief['evidence']
        if local['available']:
            assert brief['mode'] == 'local_ai', brief.get('reason')
        generated = brief['mode']
    print(json.dumps({'passed': True, 'team_households': data['metrics']['households'],
        'global_pause': data['outreach_paused'], 'household_checks_passed': data['metrics']['contact_ready'],
        'fundraiser_households': own['metrics']['households'],
        'balanced_history_households': data['history_balanced_households'],
        'checks': ['authentication', 'CSRF', 'role scope', 'filter aggregates', 'review export',
                   'analyst read-only', 'blocked donor-message generation', 'household contact restrictions'],
        'local_ai': local, 'generated_brief_mode': generated}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8522')
    parser.add_argument('--ai', action='store_true')
    args = parser.parse_args()
    verify(args.url, args.ai)
