"""Build a portable synthetic dashboard ZIP without raw data or a private DB.

Run from the project root: python3 donor_ops_hub/package_dashboard.py
The builder reads person links only from the local synthetic roster. The bundle
contains a newly initialized demo database, not a copy of local staff work.
"""
import argparse
import csv
import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path

import donation_value_bridge
import store
from demo_team import FUNDRAISER_IDS, SUPPORT_ACCOUNTS, TEAM_ACCOUNTS

ROOT=Path(__file__).resolve().parents[1]
ARTIFACTS=ROOT/'outputs/donation_value'
RUNTIME=('server.py','store.py','analytics.py','workspace.py','donation_value_bridge.py','giving360.py','assistant.py','demo_team.py','household_members.py')
RESULTS=('manifest.json','household_rankings.csv','household_review_list.csv','household_history.csv',
         'all_ranking_previews.csv','cv_average.csv','fold_metrics.csv','bootstrap_intervals.csv',
         'specifications.csv','stress_metrics.csv')


def read_csv(path):
    with path.open(encoding='utf-8',newline='') as file:return list(csv.DictReader(file))


def clean_demo_database(path):
    manifest=json.loads((ARTIFACTS/'manifest.json').read_text())
    if not manifest.get('synthetic') or manifest.get('review_capacity')!=1000:
        raise ValueError('Package only verified synthetic 1,000-household results.')
    ranking=read_csv(ARTIFACTS/'household_review_list.csv')
    if len(ranking)!=1000 or len({r['household_id'] for r in ranking})!=1000:
        raise ValueError('The review list is not 1,000 unique households.')
    ids={r['household_id'] for r in ranking}
    members=defaultdict(list)
    # Read IDs/household links only; never copy names, notes, activity, preferences,
    # passwords, contact information or experiment records from the local DB.
    with sqlite3.connect(store.DB.as_uri()+'?mode=ro',uri=True) as source:
        mode=source.execute("SELECT value FROM settings WHERE key='data_mode'").fetchone()
        if not mode or mode[0]!='synthetic':raise ValueError('Source roster is not labeled synthetic.')
        for person,hid in source.execute('SELECT id,household FROM people'):
            if hid in ids:members[hid].append(person)
    if any(not members[hid] for hid in ids):raise ValueError('Run seed.py first; selected household links are missing.')
    histories=defaultdict(list);cutoff=int(manifest['score_date'][:4])
    for row in read_csv(ARTIFACTS/'household_history.csv'):
        if row['household_id'] in ids and int(row['fy'])<=cutoff:
            histories[row['household_id']].append({'year':int(row['fy']),'giving':float(row['recognized_giving'])})
    db=store.connect(path);store.initialize(db)
    with db:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('demo_workflow_enabled','1')")
        for uid,name,role in (*SUPPORT_ACCOUNTS, *TEAM_ACCOUNTS):
            db.execute('INSERT INTO users VALUES (?,?,?,?)',(uid,name,role,store.password_hash('Demo-Only-2026!')))
        for index,row in enumerate(ranking):
            hid=row['household_id']
            # Fresh example assignments help teammates try both team and staff
            # views. These do not reproduce or disclose the sender's assignments.
            assigned=FUNDRAISER_IDS[index % len(FUNDRAISER_IDS)] if index<200 else None
            db.execute('''INSERT INTO households
                (id,name,primary_person,current,previous,recurring,former,assigned,consent,channel,history)
                VALUES (?,?,?,?,?,?,?,?,0,'none',?)''',
                (hid,f'Demo household {index+1:04d}',min(members[hid]),float(row['current']),
                 float(row['previous']) if row['previous'] else None,int(row['is_recurring_t']),
                 int(row['prior_major']),assigned,json.dumps(histories[hid])))
            for n,person in enumerate(sorted(members[hid]),1):
                db.execute('INSERT INTO people VALUES (?,?,?)',(person,hid,f'Demo member {n}'))
        donation_value_bridge.stage(db,'demo-package')
        from household_members import sync_history
        source=manifest['sources']['giving']
        sync_history(db,ROOT/source['path'],manifest['score_date'],source['sha256'],actor='demo-package')
        db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('review_roster_digest',manifest['review_list_sha256']))
    assert db.execute('SELECT count(*) FROM households').fetchone()[0]==1000
    assert db.execute('SELECT count(*) FROM activities').fetchone()[0]==0
    assert db.execute('SELECT count(*) FROM gifts').fetchone()[0]==0
    assert db.execute('SELECT count(*) FROM arms').fetchone()[0]==0
    assert db.execute('SELECT count(*) FROM households WHERE consent!=0').fetchone()[0]==0
    db.close()


START_HERE='''# PBS Giving 360 — team copy

## Open the dashboard

1. Extract the **entire ZIP** into a normal folder. Do not run it from inside the ZIP.
2. Install Python 3.10 or newer if it is not already installed.
3. **Mac:** open `Start Dashboard.command`. **Windows:** open `Start Dashboard.bat`.
4. Your browser opens the dashboard. Keep the launcher window open while using it.

If double-clicking does not start it, open a terminal in this folder and run:

```sh
python3 start_dashboard.py
```

On Windows you can use `py -3 start_dashboard.py` instead.
No pip install, Quarto, Node, Streamlit or modeling-library setup is needed.

## Sign in

| Username | View |
|---|---|
| bogdan | Bogdan Shalimov — manager; all 1,000 households, assignments and uploads |
| chance | Chance Hansen — fundraiser; example assigned households |
| anna | Anna Reimers — fundraiser; example assigned households |
| matthew | Matthew Lebrecht — fundraiser; example assigned households |
| admin | Staff workspace plus settings and analysis reference |
| analyst | Read-only workspace and analysis reference |

Password for every demo account: **Demo-Only-2026!**

These are project-team names on demonstration staff accounts, not donor names
or PBS staff records. Existing logins `manager`, `avery` and `jordan` remain
compatible with earlier copies; their display names are updated.

## What is included

The latest staff dashboard, the current computed 1,000-household ranking and
giving-history snapshot, and a fresh synthetic demo workspace. Your existing raw
data, training panels and modeling notebooks are not duplicated. The sender's
notes, activity, passwords, preferences and experiment records are not copied.

This release uses the PBS Utah/PBS blue-and-white palette across the landing
page, staff workspace and charts. The theme does not change ranking or contact rules.

Use **Giving Pulse**, **Priority Actions**, **Giving Insights**, **Households** and **Team** to explore. You can add
notes, assign households, and update preferences. Example assignments are fresh;
all contact permission starts unknown. The global demo pause is removed;
household consent, preferences, opt-outs and cooldowns still apply.
There are no real donor phone numbers or emails, and nothing sends outreach.

Household records show linked members and distinguish recorded direct donors
from credited-only or unconfirmed giving. Member giving is taken from the
verified prepared historical ledger through the scoring cutoff. Notes can name
the member discussed; ownership, contact restrictions and cooldowns remain shared
by the household. Individual permission is not inferred from a household link.

## Local assistant

**Ask Giving 360** prepares weekly briefs, answers questions about the selected
view, and drafts internal household review plans. Numerical evidence cards are
computed by the application. Generated explanations require human review.

Generative AI is optional. Run `ollama pull gemma4:12b` once with an up-to-date
Ollama installation. When Ollama is running locally with `gemma4:12b`,
the app uses that model at `127.0.0.1:11434`. There is no API key or external model
service. Set `PBS_AI_MODEL` before launching to use another installed model, or
`PBS_AI_ENABLED=0` to disable generation. No model is downloaded by this package.
Without Ollama, clearly labeled rules-based evidence briefs still work.

Only the authorized filtered view or an authorized household's structured facts
go to the local model. Raw data, free-text staff notes and contact details are
not included. Drafts never change ranking, permissions or assignment, and cannot
send messages. Donor-message generation is blocked while household contact checks fail.
An edited internal plan can be saved explicitly as a household note.

## Saving work and sharing

Notes and assignments are saved automatically in `donor_ops_hub/local/` next to
the app. Restarting preserves them. Keep that folder if you move your copy.
Stop the server with Ctrl+C when finished.

**Each extracted copy is independent.** Your localhost address works on your own
computer; changes do not sync to teammates' copies. A shared live team workspace
would require a separately hosted server/database.

## Troubleshooting

- Leave the launcher window open while using the browser.
- The launcher selects another nearby port if its first port is already busy;
  use the address printed in that window.
- Check the package with `python3 start_dashboard.py --check`.
- If updating this demo, extract a new folder and keep the old `local/` folder as
  a backup. Do not replace your saved workspace with someone else's database.

This is a dashboard snapshot. Rebuilding models or connecting new source data
belongs in the full Capstone project. All included data and results are synthetic.
'''


def build(output):
    output=Path(output).resolve();output.parent.mkdir(parents=True,exist_ok=True)
    if output.exists():raise ValueError('Output already exists; choose a new ZIP name to preserve the previous release.')
    with tempfile.TemporaryDirectory(prefix='pbs-dashboard-package-') as temp:
        package=Path(temp)/'PBS_Outreach_Dashboard';app=package/'donor_ops_hub'
        app.mkdir(parents=True)
        for name in RUNTIME:shutil.copy2(ROOT/'donor_ops_hub'/name,app/name)
        shutil.copytree(ROOT/'donor_ops_hub/web',app/'web')
        results=package/'outputs/donation_value';results.mkdir(parents=True)
        for name in RESULTS:shutil.copy2(ARTIFACTS/name,results/name)
        shutil.copy2(ROOT/'donor_ops_hub/team_launcher.py',package/'start_dashboard.py')
        clean_demo_database(package/'demo_seed.sqlite3')
        (package/'START_HERE.md').write_text(START_HERE,encoding='utf-8')
        (package/'Start Dashboard.command').write_text('''#!/bin/bash
cd -- "$(dirname -- "$0")"
if command -v python3 >/dev/null 2>&1; then
  python3 start_dashboard.py
else
  echo "Install Python 3.10 or newer, then open this file again."
fi
read -r -p "Press Return to close this window. "
''',encoding='utf-8')
        (package/'Start Dashboard.command').chmod(0o755)
        (package/'Start Dashboard.bat').write_text('''@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% equ 0 (
  py -3 start_dashboard.py
) else (
  python start_dashboard.py
)
pause
''',encoding='utf-8')
        required={str(path.relative_to(package)).replace('\\','/'):hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in sorted(results.iterdir()) if path.is_file()}
        required['demo_seed.sqlite3']=hashlib.sha256((package/'demo_seed.sqlite3').read_bytes()).hexdigest()
        (package/'PACKAGE.json').write_text(json.dumps({'name':'PBS Giving 360','created':date.today().isoformat(),
            'synthetic':True,'review_capacity':1000,'private_workspace_included':False,
            'python_dependencies':'standard library only','required_files':required},indent=2),encoding='utf-8')
        with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
            for path in sorted(package.rglob('*')):
                if path.is_file():archive.write(path,path.relative_to(package.parent))
    digest=hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix('.sha256').write_text(digest+'  '+output.name+'\n',encoding='utf-8')
    print(json.dumps({'zip':str(output),'bytes':output.stat().st_size,'sha256':digest},indent=2))
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'deliverables/PBS_Outreach_Dashboard_Team.zip')
    args=parser.parse_args()
    build(args.output)
