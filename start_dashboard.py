"""Launch Giving 360 using locally regenerated outputs; no bundled donor data."""
import argparse
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
import threading
import webbrowser

ROOT = Path(__file__).resolve().parent
REQUIRED = (
    'outputs/modeling_v1/person_year_features_v1.csv',
    'outputs/modeling_v1/recognized_giving_person_fy.csv',
    'outputs/donation_value/manifest.json',
    'outputs/donation_value/household_review_list.csv',
    'outputs/donation_value/household_history.csv',
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8510)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--check', action='store_true', help='Check local input availability without creating a workspace.')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Choose a port between 1024 and 65535.')
    missing = [name for name in REQUIRED if not (ROOT/name).is_file()]
    if missing:
        raise SystemExit('No donor data are bundled in this repository. Missing local artifacts:\n  '
                         + '\n  '.join(missing)
                         + '\nFollow docs/REPRODUCIBILITY.md to prepare and score the separately supplied tables.')
    if args.check:
        print('Required local artifacts are present. The seeder validates hashes and household links at launch.')
        return
    sys.path.insert(0, str(ROOT/'donor_ops_hub'))
    import seed
    import server
    seed.seed()
    with ThreadingHTTPServer(('127.0.0.1', args.port), server.Handler) as httpd:
        url = f'http://127.0.0.1:{httpd.server_port}'
        print(f'Giving 360 · synthetic local workspace\n{url}\nUsername: bogdan  Password: Demo-Only-2026!\nPress Ctrl+C to stop.', flush=True)
        if not args.no_browser:
            timer = threading.Timer(.5, lambda: webbrowser.open(url))
            timer.daemon = True
            timer.start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print('\nStopped. Local workspace changes are preserved.')


if __name__ == '__main__':
    main()
