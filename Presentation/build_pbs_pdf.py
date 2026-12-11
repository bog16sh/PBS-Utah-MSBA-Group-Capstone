"""Build the final PBS deck from saved outputs; no discarded deck is required.

Use --output for a preview. A default build deliberately replaces the final PDF
and updates its manifest. No models are fitted and no donor data are changed.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from pypdf import PdfReader, PdfWriter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FINAL = HERE / 'visuals/pres_pbs_utah.pdf'
EXPECTED = [
    'slide_01_introduction', 'slide_02_household_outreach',
    'slide_03_temporal_validation', 'slide_04_dollar_growth_comparison',
    'slide_05_growth_by_validation_year', 'slide_06_conditional_uncertainty',
    'slide_06a_prediction_accuracy', 'slide_07_credit_mix_caveat',
    'slide_08_actual_list_credit_composition', 'slide_09_growth_and_retention',
    'slide_10_staff_demo_navigation', 'slide_11_updates_and_contact_rules',
    'slide_12_household_holdout_plan', 'slide_14_all_primary_policies',
    'slide_15_thank_you',
]


def build(output):
    with tempfile.TemporaryDirectory(prefix='pbs-vector-slides-') as temporary:
        pages_dir = Path(temporary)
        subprocess.run([sys.executable, str(HERE / 'build_visuals.py'),
            '--output-dir', str(HERE / 'visuals/pbs_utah'), '--pdf-pages-dir', str(pages_dir)],
            cwd=ROOT, check=True)
        items = json.loads((HERE / 'visuals_manifest.json').read_text())
        if [item['stem'] for item in items] != EXPECTED:
            raise ValueError('Unexpected slide order; review the final catalogue.')
        writer = PdfWriter()
        for item in items:
            page = PdfReader(pages_dir / (item['stem'] + '.pdf'))
            if len(page.pages) != 1 or tuple(page.pages[0].mediabox) != (0, 0, 960, 540):
                raise ValueError('Each slide must be one 960 x 540 point page.')
            if not page.pages[0].extract_text().strip():
                raise ValueError('Missing slide text: ' + item['stem'])
            writer.add_page(page.pages[0])
        writer.add_metadata({
            '/Title': 'PBS Utah Donor Prospect Analytics',
            '/Author': 'Bogdan Shalimov, Chance Hansen, Anna Reimers, Matthew Lebrecht',
            '/Subject': 'Synthetic household donor-growth analysis and Giving 360',
            '/Creator': 'Capstone presentation builder',
        })
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open('wb') as destination:
            writer.write(destination)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    if output == FINAL.resolve():
        (HERE / 'final_presentation.json').write_text(json.dumps({
            'path': str(FINAL.relative_to(ROOT)), 'sha256': digest,
            'pages': len(items), 'chosen_by': 'Project team',
            'status': 'Final presentation; deliberately rebuilt from saved analysis outputs',
        }, indent=2) + '\n')
        (HERE / 'data/pdf_build_manifest.json').write_text(json.dumps({
            'output_pdf': str(FINAL.relative_to(ROOT)), 'output_sha256': digest,
            'pages': len(items), 'page_size_points': [960, 540],
            'slide_order': EXPECTED, 'palette_file': 'pbs_utah_brand.json',
            'no_model_or_data_changes': True,
        }, indent=2) + '\n')
    print(f'Built {len(items)} slides: {output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=FINAL)
    build(parser.parse_args().output.resolve())
