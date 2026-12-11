"""Check or explicitly download the exact synthetic source tables used by the project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'docs/data_sources.json'


def sha256(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='Verify local files without network access.')
    mode.add_argument('--download', action='store_true', help='Download missing synthetic tables and verify their hashes.')
    args = parser.parse_args()
    info = json.loads(MANIFEST.read_text())
    errors = []
    for item in info['files']:
        path = ROOT / info['directory'] / item['name']
        if path.exists():
            if sha256(path) == item['sha256']:
                print('Verified:', item['name'])
            else:
                errors.append(item['name'] + ': existing file differs from the analyzed source; it was preserved.')
            continue
        if args.check:
            errors.append(item['name'] + ': missing; use --download or supply your original project tables.')
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.part')
        print('Downloading:', item['name'], flush=True)
        try:
            with urlopen(item['url'], timeout=120) as response, temporary.open('wb') as destination:
                while block := response.read(1024 * 1024):
                    destination.write(block)
            if sha256(temporary) != item['sha256']:
                raise ValueError('Downloaded content differs from the analyzed version; upstream may have changed.')
            os.replace(temporary, path)
        except (OSError, ValueError) as error:
            errors.append(item['name'] + ': ' + str(error))
        finally:
            temporary.unlink(missing_ok=True)
    if errors:
        raise SystemExit('\n'.join(errors))
    print('All synthetic source tables match the analyzed project version.')


if __name__ == '__main__':
    main()
