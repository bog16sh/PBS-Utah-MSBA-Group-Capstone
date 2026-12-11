"""Check the group handoff for accidental data publication and broken entry links."""
from html.parser import HTMLParser
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
BLOCKED = {'.csv', '.tsv', '.parquet', '.feather', '.arrow', '.xlsx', '.xls', '.rds', '.rda',
           '.pkl', '.pickle', '.joblib', '.db', '.duckdb', '.zip', '.gz'}
RECORD_HEADERS = {'household_id', 'constituent_id', 'donor_id', 'synthetic_id', 'spouse_id',
                  'synthetic household', 'primary_person', 'payment_id'}


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.header = False
        self.value = ''
        self.errors = []

    def handle_starttag(self, tag, attrs):
        if tag == 'table': self.depth += 1
        if tag == 'th' and self.depth:
            self.header = True
            self.value = ''

    def handle_data(self, data):
        if self.header: self.value += data

    def handle_endtag(self, tag):
        if tag == 'th' and self.header:
            if self.value.strip().lower() in RECORD_HEADERS:
                self.errors.append('record-level output column: '+self.value)
            self.header = False
        if tag == 'table': self.depth = max(0, self.depth-1)


def main():
    result = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard'], cwd=ROOT, text=True)
    names = sorted(set(result.splitlines()))
    errors = []
    required = {'README.md', 'docs/BUSINESS_PROBLEM_STATEMENT.md', 'eda_group.ipynb',
                'group_modeling.ipynb', 'eda_group.qmd', 'group_modeling.qmd',
                'Presentation/visuals/pres_pbs_utah.pdf'}
    errors.extend('Missing required deliverable: '+n for n in required-set(names))
    for name in names:
        path = ROOT/name
        if path.is_symlink():
            errors.append(name+': symlinks are not publishable'); continue
        if not path.is_file(): continue
        if (path.suffix.lower() in BLOCKED or '.sqlite' in path.name.lower()
            or any(p in {'outputs', 'Data', 'data', 'local', '.demo', 'Individual modeling'} for p in path.parts)
            or name.startswith('donor_prediction_capstone_project/')):
            errors.append(name+': project data or local state must not be published')
        if path.suffix == '.py': ast.parse(path.read_text(), filename=name)
        if path.suffix == '.md':
            for link in re.findall(r'!?\[[^\]]*\]\(([^)]+)\)', path.read_text()):
                target = unquote(link.strip().strip('<>').split('#', 1)[0])
                if not target or re.match(r'^[a-zA-Z][\w+.-]*:', target): continue
                candidate = (path.parent/target).resolve()
                if not candidate.is_relative_to(ROOT) or not candidate.exists():
                    errors.append(name+': broken local link: '+link)
        outputs = []
        if path.suffix == '.html': outputs.append(path.read_text())
        if path.suffix == '.ipynb':
            notebook = json.loads(path.read_text())
            for i, cell in enumerate(notebook['cells'], 1):
                if cell['cell_type'] != 'code': continue
                ast.parse(''.join(cell['source']), filename=f'{name}:cell{i}')
                if cell.get('execution_count') is None:
                    errors.append(f'{name}: missing original execution count in cell {i}')
                for out in cell.get('outputs', []):
                    if out.get('output_type') == 'error': errors.append(f'{name}: saved execution error')
                    body = out.get('data', {}).get('text/html', '')
                    outputs.append(''.join(body) if isinstance(body, list) else body)
        for body in outputs:
            parser = Tables()
            parser.feed(body)
            errors.extend(name+': '+e for e in parser.errors)
    manifest = json.loads((ROOT/'Presentation/final_presentation.json').read_text())
    digest = hashlib.sha256((ROOT/manifest['path']).read_bytes()).hexdigest()
    if digest != manifest['sha256']: errors.append('The chosen final presentation changed.')
    if errors: raise SystemExit('\n'.join(errors))
    total = sum((ROOT/n).stat().st_size for n in names if (ROOT/n).is_file())
    print(f'PASS: {len(names)} publishable files, {total/1024/1024:.1f} MiB; required group deliverables present; no dataset files or record-level output tables; links checked; final PDF unchanged.')


if __name__ == '__main__': main()
