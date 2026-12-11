"""Portable dashboard launcher. The team package renames this to start_dashboard.py."""
import argparse
import csv
import hashlib
import json
import shutil
import sqlite3
import sys
import threading
import webbrowser
from pathlib import Path

ROOT=Path(__file__).resolve().parent


def validate_package():
    info=json.loads((ROOT/'PACKAGE.json').read_text(encoding='utf-8'))
    if not info.get('synthetic'):
        raise ValueError('This launcher is intended for the synthetic team demo.')
    for name,digest in info['required_files'].items():
        path=ROOT/name
        if not path.is_file():raise ValueError('Missing file: '+name+'. Extract the entire ZIP before starting.')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('A required demo file has changed: '+name+'. Extract a fresh copy of the ZIP.')
    with (ROOT/'outputs/donation_value/household_review_list.csv').open(encoding='utf-8') as file:
        rows=list(csv.DictReader(file))
    if len(rows)!=1000 or len({r['household_id'] for r in rows})!=1000:
        raise ValueError('The review snapshot must have 1,000 unique households.')
    return info


def prepare_workspace():
    target=ROOT/'donor_ops_hub/local/demo.sqlite3'
    if not target.exists():
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/'demo_seed.sqlite3',target)
    # A supplied template is copied only once. Notes and assignments in local/
    # are preserved on every later launch.
    with sqlite3.connect(target) as db:
        result=db.execute("PRAGMA quick_check").fetchone()[0]
        if result!='ok':raise ValueError('The local workspace could not be opened. Keep local/ and ask for help; do not delete your notes.')
    return target


def main():
    parser=argparse.ArgumentParser(description='Start the local PBS Giving 360 demo.')
    parser.add_argument('--port',type=int,default=8510)
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--check',action='store_true',help='Check the package without starting a server.')
    args=parser.parse_args()
    if sys.version_info<(3,10):
        raise SystemExit('Python 3.10 or newer is required. No extra Python packages are needed.')
    if not 1024<=args.port<=65520:raise SystemExit('Choose a port from 1024 to 65520.')
    try:
        validate_package()
        if args.check:
            print('Package check passed: required files verified; 1,000 unique households.');return
        prepare_workspace()
        sys.path.insert(0,str(ROOT/'donor_ops_hub'))
        import store
        import server
        db=store.connect();store.initialize(db);db.close()
        from http.server import ThreadingHTTPServer
        httpd=None
        for port in range(args.port,args.port+10):
            try:
                httpd=ThreadingHTTPServer(('127.0.0.1',port),server.Handler);break
            except OSError as error:
                import errno
                if error.errno!=errno.EADDRINUSE:raise
        if httpd is None:raise ValueError('The dashboard ports are busy. Close an earlier dashboard window and try again.')
        url='http://127.0.0.1:'+str(httpd.server_port)
        print('\nPBS Giving 360',flush=True)
        print('Open: '+url,flush=True)
        print('Username: bogdan   Password: Demo-Only-2026!',flush=True)
        print('Keep this window open. Press Ctrl+C to stop.',flush=True)
        print('Your notes and assignments are saved in donor_ops_hub/local/.\n',flush=True)
        if not args.no_browser:
            timer=threading.Timer(.5,lambda:webbrowser.open(url));timer.daemon=True;timer.start()
        try:httpd.serve_forever()
        except KeyboardInterrupt:print('\nDashboard stopped. Your changes are saved.')
        finally:httpd.server_close()
    except (OSError,ValueError,sqlite3.DatabaseError,KeyError,json.JSONDecodeError) as error:
        raise SystemExit('Could not start the dashboard: '+str(error))


if __name__=='__main__':main()
