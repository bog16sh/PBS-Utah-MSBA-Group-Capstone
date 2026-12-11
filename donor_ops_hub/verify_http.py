"""Smoke-test the running synthetic demo without changing household records."""
import http.cookiejar
import argparse
import csv
import io
import json
import urllib.error
import urllib.request

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--port',type=int,default=8510)
args=parser.parse_args()
origin=f'http://127.0.0.1:{args.port}'
base=origin+'/api/'
for path in ('/', '/app.js', '/analytics.js', '/donation-value.js', '/workspace.js', '/style.css', '/analytics.css', '/workspace.css'):
    with urllib.request.urlopen(origin+path) as response:
        assert response.status==200 and len(response.read())>100
print('Application HTML, scripts and styles served successfully')
for user in ["manager","avery","analyst","admin"]:
    client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def request(path,data=None,csrf=None):
        req=urllib.request.Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers={"Content-Type":"application/json","X-CSRF-Token":csrf or ""})
        return json.load(client.open(req))
    login=request("login",{"id":user,"password":"Demo-Only-2026!"})
    rows=request("households")
    daily=request('workspace')
    assert daily['available'] and daily['review_capacity']==1000
    assert set(daily).isdisjoint({'manifest','curves','folds','intervals','specifications'})
    assert {r['id'] for r in daily['rows']}=={r['id'] for r in rows}
    assert all(set(r).isdisjoint({'method','score','ranking_score','next_hard','next_giving'}) for r in daily['rows'])
    if daily['outreach_paused']:assert all(not r['can_contact'] for r in daily['rows'])
    analytics=request('analytics')
    value=request('donation-value')
    assert value['available'] and value['manifest']['review_capacity']==1000
    assert len(value['rankings'])==len({(r['method'],r['id']) for r in value['rankings']})
    assert all(set(r).isdisjoint({'ranking_score','next_hard','hard_delta','next_giving'}) for r in value['rankings'])
    assert analytics['available']
    assert len(analytics['rows'])==len({r['id'] for r in analytics['rows']})
    assert all(max(map(int,r['history']),default=0)<=2025 for r in analytics['rows'])
    assert len(rows)==len({r["id"] for r in rows})
    print(user,len(rows),"unique households")
    if user=="manager":
        assert value['manifest']['selected_specification']=='Net hard-credit growth'
        selected_value=[r for r in value['rankings'] if r['method']==value['manifest']['selected_specification']]
        assert len(selected_value)==1000
        assert all(r['current']>=150 for r in selected_value[:125])
        value_at_1000=next(r for r in value['metrics'] if r['specification']=='Net hard-credit growth' and int(r['capacity'])==1000)
        assert round(float(value_at_1000['net_hard_change']))==34300
        assert float(value_at_1000['net_recognized_change'])<0
        assert len(analytics['rows'])==1000
        assert sum(r['current'] for r in analytics['rows'])==sum(r['current'] for r in selected_value)
        assert sum(r['current_hard'] for r in analytics['rows'])==sum(r['current_hard'] for r in selected_value)
        assert all(r['in_workspace'] for r in analytics['rows'])
        assert len(rows)==1000 and all(r['queue']=='donation_value' for r in rows)
        assert {r['id'] for r in rows}=={r['id'] for r in selected_value}
        assert {int(r['capacity']) for r in value['metrics']}=={1000}
        assert {int(r['capacity']) for r in value['folds']}=={1000}
        assert {int(r['capacity']) for r in value['intervals']}=={1000}
        assert not request('pilot')['active']
        assert request('giving-growth')['archived']
        settings=request('settings')
        assert settings['review_capacity']=='1000' and settings['review_capacity_status']=='chosen'
        policy=request('snapshot',{},login['csrf'])
        assert policy['unchanged'] and policy['review_capacity']==1000
        unassigned=next(r for r in analytics['rows'] if not r['assigned'])
        unassigned_id=unassigned['id']
        detail=request('household/'+unassigned_id)
        assert detail['people'] and not detail['consent'] and detail['channel']=='none'
        if daily['outreach_paused']:
            assert not any(r['contactable'] for r in rows)
            try:request('export',{},login['csrf']);raise AssertionError('Outreach export allowed before eligibility review')
            except urllib.error.HTTPError as error:assert error.code==400
        else:
            import csv,io
            exported=list(csv.DictReader(io.StringIO(request('export',{},login['csrf'])['csv'])))
            assert {r['id'] for r in exported}=={r['id'] for r in rows if r['contactable']}
        print('Current policy: 1,000 dollar-growth households; roster complete; capacity chosen; outreach safeguards retained')
    if user=="avery":
        assert daily['scope']=='assigned' and all(r['assigned']=='avery' for r in daily['rows'])
        assert all(r["assigned"]=="avery" for r in rows)
        assert analytics['scoped'] and all(r['assigned']=='avery' for r in analytics['rows'])
        assert value['scoped'] and all(r['assigned']=='avery' for r in value['rankings'])
        try:request('household/'+unassigned_id);raise AssertionError('Fundraiser accessed unassigned household')
        except urllib.error.HTTPError as error:assert error.code==403
    if user=="analyst":
        try:request("export",{},login["csrf"]);raise AssertionError("Analyst export allowed")
        except urllib.error.HTTPError as error:assert error.code==403
    try:request("export",{});raise AssertionError("Missing CSRF protection")
    except urllib.error.HTTPError as error:assert error.code==403
print("HTTP daily-workspace payload, contact safeguards, research separation, assignment scope, RBAC and CSRF passed")
