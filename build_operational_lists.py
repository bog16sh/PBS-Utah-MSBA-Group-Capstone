"""Build the chosen 1,000-household review deliverable from verified artifacts.

This is a review list, not a consent-approved contact export. The former
major-upgrade/quota builder is preserved under archive/.
"""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd
from review_policy import REVIEW_CAPACITY

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/'outputs/donation_value'


def build(output_dir=SOURCE):
    manifest=json.loads((SOURCE/'manifest.json').read_text())
    path=SOURCE/'household_rankings.csv'
    if not manifest.get('synthetic') or manifest.get('review_capacity')!=REVIEW_CAPACITY:
        raise ValueError('Generate the verified current synthetic review policy first.')
    if hashlib.sha256(path.read_bytes()).hexdigest()!=manifest['rankings_sha256']:
        raise ValueError('Ranking artifact hash mismatch.')
    ranking=pd.read_csv(path).head(REVIEW_CAPACITY)
    if len(ranking)!=REVIEW_CAPACITY or not ranking.household_id.is_unique:
        raise ValueError('Review list must contain exactly 1,000 unique households.')
    if not set(ranking.columns).isdisjoint({'next_hard','next_giving','delta','hard_delta'}):
        raise ValueError('Future outcomes cannot appear in a review list.')
    output_dir=Path(output_dir);output_dir.mkdir(parents=True,exist_ok=True)
    ranking.to_csv(output_dir/'household_review_list.csv',index=False)
    return {'households':len(ranking),'method':manifest['selected_specification'],
            'status':'Review only; contact eligibility requires separate checks',
            'path':str(output_dir/'household_review_list.csv')}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=SOURCE)
    args=parser.parse_args()
    print(json.dumps(build(args.output_dir),indent=2))
