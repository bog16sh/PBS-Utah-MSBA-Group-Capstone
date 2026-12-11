"""Compare household outreach rankings for growth frequency and gift dollars.

Exploratory synthetic analysis. Original notebooks, models and operational lists
are not overwritten. No predictions are interpreted as outreach-caused revenue.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from threadpoolctl import threadpool_limits

import giving_growth_modeling as growth
from review_policy import REVIEW_CAPACITY, POLICY_VERSION, POLICY_NOTE

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / 'outputs/donation_value'
CAPACITIES = (REVIEW_CAPACITY,)
SPECS = {
    'Current recognized giving': ('rule', 'current'),
    'Current hard-credit giving': ('rule', 'current_hard'),
    'Any giving increase': ('classifier', 'increased'),
    'Meaningful giving increase': ('classifier', 'meaningful'),
    'Net hard-credit growth': ('regressor', 'hard_delta'),
    'Next-year hard-credit dollars': ('regressor', 'next_hard'),
}
# Added as accounting-definition sensitivities after the initial six-policy
# comparison exposed hard-credit growth with declining recognized giving.
# They cannot replace the frozen primary winner in this exploratory run.
SENSITIVITIES = {
    'Net recognized growth (sensitivity)': ('regressor', 'delta'),
    'Next-year recognized dollars (sensitivity)': ('regressor', 'next_giving'),
}
PARAMETERS = dict(learning_rate=.05, max_iter=100, max_leaf_nodes=7,
                  min_samples_leaf=250, l2_regularization=5, random_state=42)


def fit_predict(train, evaluation, specification):
    kind, target = (SPECS | SENSITIVITIES)[specification]
    if kind == 'rule':
        return evaluation[target].to_numpy(float)
    estimator = (HistGradientBoostingClassifier(**PARAMETERS) if kind == 'classifier'
                 else HistGradientBoostingRegressor(loss='squared_error', **PARAMETERS))
    model = Pipeline([
        ('impute', SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True)),
        ('model', estimator),
    ])
    # Regressors learn raw dollars, including signed declines for the growth
    # target. No log transform, positive-only target, or outcome winsorization.
    with threadpool_limits(limits=2):
        model.fit(train[growth.FEATURES], train[target])
        scores = (model.predict_proba(evaluation[growth.FEATURES])[:, 1]
                  if kind == 'classifier' else model.predict(evaluation[growth.FEATURES]))
    if not np.isfinite(scores).all():
        raise ValueError('Nonfinite predictions.')
    return scores


def evaluate(frame, scores, capacity):
    result = growth.evaluate(frame, scores, capacity)
    weights = growth.fractional_weights(scores, capacity)
    n = weights.sum()
    result.update({
        'current_hard_giving': float(weights @ frame.current_hard),
        'next_hard_giving': float(weights @ frame.next_hard),
        'current_150plus': float(weights @ frame.current.ge(150)),
        'current_300plus': float(weights @ frame.current.ge(300)),
        'current_hard_150plus': float(weights @ frame.current_hard.ge(150)),
        'soft_dominant': float(weights @ ((frame.current - frame.current_hard) > frame.current_hard)),
        'current_10orless': float(weights @ frame.current.le(10)),
        'next_hard_500plus': float(weights @ frame.next_hard.ge(500)),
        'next_hard_1200plus': float(weights @ frame.next_hard.ge(1200)),
        'mean_current_giving': float(weights @ frame.current / n),
    })
    # Keep the same list and remove only the largest observed positive-growth
    # household's contribution. This diagnoses concentration; it never tunes.
    largest_contribution = max(0., float(np.max(weights * frame.hard_delta.to_numpy())))
    result['net_hard_without_largest_growth'] = float(weights @ frame.hard_delta - largest_contribution)
    return result


def make_ranking(frame, scores, name):
    ranking = frame[['household_id','score_fy','current','previous','current_hard','prior_major','is_recurring_t']].copy()
    ranking['ranking_score'] = scores; ranking['method'] = name
    ranking = ranking.sort_values(['ranking_score','household_id'], ascending=[False,True]).reset_index(drop=True)
    ranking.insert(0, 'rank', np.arange(1,len(ranking)+1))
    assert ranking.household_id.is_unique
    assert set(ranking.columns).isdisjoint({'next_hard','next_giving','delta','hard_delta','increased'})
    return ranking


def bootstrap(folds, selected, draws=1000):
    ids = sorted(set().union(*(set(frame.household_id) for frame, _ in folds)))
    lookup = {hid: i for i, hid in enumerate(ids)}
    methods = list(dict.fromkeys([selected, 'Any giving increase', 'Current hard-credit giving',
                                 'Next-year hard-credit dollars']))
    prepared = []
    for frame, scores in folds:
        groups = {name: np.unique(-np.asarray(scores[name]), return_inverse=True)[1]
                  for name in methods}
        outcomes = {'hard_delta': frame.hard_delta.to_numpy(), 'next_hard': frame.next_hard.to_numpy()}
        prepared.append((np.array([lookup[hid] for hid in frame.household_id]), groups, outcomes))
    rng = np.random.default_rng(20261115)
    samples = []
    for _ in range(draws):
        multiplicity = np.bincount(rng.integers(0, len(ids), len(ids)), minlength=len(ids))
        fold_values = []
        for index, groups, outcomes in prepared:
            w = multiplicity[index]
            result = {}
            for name, inverse in groups.items():
                counts = np.bincount(inverse, weights=w)
                before = np.cumsum(counts) - counts
                for outcome, values in outcomes.items():
                    sums = np.bincount(inverse, weights=w * values, minlength=len(counts))
                    means = np.divide(sums, counts, out=np.zeros_like(sums), where=counts > 0)
                    for k in CAPACITIES:
                        take = np.clip(k - before, 0, counts)
                        result[name, k, outcome] = float(take @ means)
            fold_values.append(result)
        samples.append({key: np.mean([row[key] for row in fold_values]) for key in fold_values[0]})
    output = []
    for k in CAPACITIES:
        for outcome in ('hard_delta', 'next_hard'):
            for comparator in methods:
                values = np.array([row[selected, k, outcome] - row[comparator, k, outcome]
                                   for row in samples])
                output.append({'comparison': selected + ' minus ' + comparator,
                               'capacity': k, 'metric': outcome,
                               'low_95': float(np.quantile(values, .025)),
                               'high_95': float(np.quantile(values, .975)), 'draws': draws})
            values = np.array([row[selected, k, outcome] for row in samples])
            output.append({'comparison': selected + ' absolute', 'capacity': k, 'metric': outcome,
                           'low_95': float(np.quantile(values, .025)),
                           'high_95': float(np.quantile(values, .975)), 'draws': draws})
    return pd.DataFrame(output)


def write_assumptions(output):
    # The initial log was scaffolded with the assumptions-tracker skill helper.
    # Keep its schema here so reruns have no dependency on a personal skill path.
    log = {'analysis_name':'Household donation value comparison',
           'analyst':'Capstone reproducible analysis', 'created':date.today().isoformat(), 'assumptions':[]}
    entries = [
        ('business_logic', 'Primary comparison is mean observed net hard-credit growth at 1000 households.',
         'User prioritizes overall donation dollars; hard credit avoids treating soft credits as cash.',
         'medium', 'high', 'Show next-year gift totals, credit mix and larger-gift outcomes at the chosen capacity.'),
        ('business_logic', 'Larger gifts and faster growth can favor different households.',
         'A retained $600 gift can exceed a growing $5 gift but have zero growth.',
         'high', 'high', 'Compare expected next-year dollars and signed net growth as separate fixed candidates.'),
        ('data', 'Analysis is limited to the existing active-person synthetic cohort and available spouse links.',
         'No new data are available. Household sums include linked members outside the person cap.',
         'high', 'high', 'Report scope; do not generalize to the complete PBS donor population.'),
        ('data', 'Absent positive giving in a fully observed outcome year is treated as zero.',
         'Reuse the existing audited annual ledger and observed-year boundary.',
         'medium', 'high', 'Check available outcome years; never label a missing future year as zero.'),
        ('statistical', 'Three historical temporal folds support an exploratory comparison.',
         'All years have been observed previously; there is no untouched new test set.',
         'medium', 'high', 'Report each fold, the known shock stress period, and fixed-fit paired household intervals.'),
        ('statistical', 'Fixed-fit resampling measures conditional evaluation uncertainty.',
         'Repeated households are resampled jointly across folds; models are not refitted in bootstrap.',
         'high', 'high', 'Disclose excluded training and model-selection uncertainty; check single-household sensitivity.'),
        ('technical', 'The value comparison has no operational enrollment or scoring side effects.',
         'Outputs use a separate directory and do not replace original notebooks, rankings or app membership.',
         'high', 'high', 'Verify output paths and ranking export has no future outcome columns.'),
    ]
    for i, args in enumerate(entries, 1):
        entry=dict(zip(('category','assumption','rationale','confidence','impact_if_wrong','validation_plan'),args))
        log['assumptions'].append({'id':i, **entry, 'validated':False,
                                  'validation_result':None, 'validation_notes':None})
    (output/'assumptions.json').write_text(json.dumps(log, indent=2))
    (output/'assumptions.txt').write_text('\n'.join(
        [log['analysis_name'], 'Validation plans documented; stakeholder review pending.'] +
        [f"#{a['id']} [{a['confidence']} confidence / {a['impact_if_wrong']} impact] {a['assumption']}" for a in log['assumptions']]))
    # Human-readable export for review; sign-off remains pending.
    lines = ['# Assumptions log', '', '**Analysis:** Household donation value comparison',
             '**Analyst:** Capstone reproducible analysis', '**Review status:** Pending stakeholder review', '']
    for entry in log['assumptions']:
        lines += [f"## {entry['id']}. {entry['category']}", entry['assumption'], '',
                  f"Rationale: {entry['rationale']}",
                  f"Confidence: {entry['confidence']}; impact: {entry['impact_if_wrong']}.",
                  f"Validation plan: {entry['validation_plan']}", '']
    (output/'ASSUMPTIONS.md').write_text('\n'.join(lines))


def make_charts(average, output, selected, cv):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.spines.top':False,
                         'axes.spines.right':False,'axes.spines.left':False,'axes.axisbelow':True})
    money = FuncFormatter(lambda n,p: f'-${abs(n)/1000:,.0f}k' if n<0 else f'${n/1000:,.0f}k')
    data=average.loc[average.capacity.eq(1000) & average.specification.isin(SPECS)].sort_values('net_hard_change')
    labels={'Current recognized giving':'Current recognized giving', 'Current hard-credit giving':'Current hard giving',
            'Any giving increase':'Any-increase likelihood', 'Meaningful giving increase':'Meaningful-increase likelihood',
            'Net hard-credit growth':'Dollar-growth ranking', 'Next-year hard-credit dollars':'Next-year-dollar ranking'}
    fig,axes=plt.subplots(1,2,figsize=(13,4.8),sharey=True)
    for ax,metric,title in zip(axes,['net_hard_change','next_hard_giving'],['Change from current hard giving','Next-year hard giving']):
        ax.barh([labels[n] for n in data.specification],data[metric],height=.58,
                color=['#147566' if n==selected else '#adb9b2' for n in data.specification])
        ax.axvline(0,color='#60756b',lw=.8);ax.xaxis.set_major_formatter(money)
        ax.grid(axis='x',color='#e8eee9');ax.set_title(title,loc='left',pad=15)
        ax.set_xlabel('Observed hard-credit dollars · CV mean at 1,000')
    fig.suptitle('A larger gift total and a larger increase favor different lists',x=.03,ha='left',fontsize=14)
    fig.text(.03,.015,'Synthetic outcomes · score FY2022–FY2024 · fractional ties · descriptive, not outreach-caused revenue',fontsize=9,color='#687d70')
    fig.tight_layout(rect=(0,.04,1,.91));fig.savefig(output/'value_comparison.png',dpi=170);plt.close(fig)
    fig,ax=plt.subplots(figsize=(9,5.2))
    methods={'Net hard-credit growth':'#147566','Any giving increase':'#83948a',
             'Meaningful giving increase':'#b06b26','Next-year hard-credit dollars':'#3567aa'}
    for method,color in methods.items():
        rows=cv.loc[cv.specification.eq(method) & cv.capacity.eq(REVIEW_CAPACITY)].sort_values('score_fy')
        ax.plot(rows.score_fy,rows.net_hard_change,marker='o',color=color,label=labels[method],lw=2.5 if method==selected else 1.7)
    ax.axhline(0,color='#83948a',lw=.8);ax.grid(axis='y',color='#e8eee9')
    ax.yaxis.set_major_formatter(money);ax.set_xticks([2022,2023,2024],['FY2022','FY2023','FY2024'])
    ax.set_xlabel('Score fiscal year · 1,000 households in every fold');ax.set_ylabel('Observed net hard-credit change')
    ax.set_title('Dollar growth across three historical validation years',loc='left',pad=16)
    handles,legend_labels=ax.get_legend_handles_labels()
    fig.legend(handles,legend_labels,frameon=False,fontsize=8,ncol=2,
               loc='lower center',bbox_to_anchor=(.5,.065))
    fig.text(.1,.015,'Synthetic outcomes · includes declines and lapses · no causal revenue claim',fontsize=9,color='#687d70')
    fig.tight_layout(rect=(0,.19,1,1));fig.savefig(output/'fold_comparison.png',dpi=170);plt.close(fig)


def run_analysis(output=OUTPUT, draws=1000):
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    sources = {'panel': ROOT/'outputs/modeling_v1/person_year_features_v1.csv',
               'giving': ROOT/'outputs/modeling_v1/recognized_giving_person_fy.csv'}
    people = pd.read_csv(sources['panel'], dtype={'constituent_id':'string','household_id':'string','spouse_id':'string'})
    giving = pd.read_csv(sources['giving'], dtype={'constituent_id':'string'})
    panel, _ = growth.build_panel(people, giving)
    results, folds = [], []
    for fy in (2022, 2023, 2024):
        train = panel.loc[panel.score_fy.lt(fy)]
        ev = panel.loc[panel.score_fy.eq(fy)].reset_index(drop=True)
        scores = {}
        for name in SPECS | SENSITIVITIES:
            print(f'Score FY{fy}: {name}', flush=True)
            scores[name] = fit_predict(train, ev, name)
            for capacity in CAPACITIES:
                results.append({'score_fy': fy, 'specification': name,
                                'evaluation_rows': len(ev), **evaluate(ev, scores[name], capacity)})
        folds.append((ev, scores))
    cv = pd.DataFrame(results)
    average = cv.groupby(['specification','capacity'], as_index=False).mean(numeric_only=True)
    choices = average.loc[average.capacity.eq(1000) & average.specification.isin(SPECS)].sort_values(
        ['net_hard_change','specification'], ascending=[False,True])
    selected = choices.iloc[0].specification
    # Selection frozen before reporting FY2025 outcomes (already observed stress).
    print('Selected by validation net hard-credit growth:', selected, flush=True)
    train = panel.loc[panel.score_fy.lt(2025)]
    ev = panel.loc[panel.score_fy.eq(2025)].reset_index(drop=True)
    stress, previews = [], []
    for name in SPECS | SENSITIVITIES:
        scores = fit_predict(train, ev, name)
        for capacity in CAPACITIES:
            stress.append({'specification': name, 'score_fy': 2025, **evaluate(ev, scores, capacity)})
        ranking = make_ranking(ev, scores, name)
        previews.append(ranking.head(REVIEW_CAPACITY))
        if name == selected:
            ranking.to_csv(output/'household_rankings.csv', index=False)
    intervals = bootstrap(folds, selected, draws)
    cv.to_csv(output/'fold_metrics.csv', index=False)
    average.to_csv(output/'cv_average.csv', index=False)
    intervals.to_csv(output/'bootstrap_intervals.csv', index=False)
    pd.DataFrame(stress).to_csv(output/'stress_metrics.csv', index=False)
    pd.concat(previews, ignore_index=True).to_csv(output/'all_ranking_previews.csv', index=False)
    # A score-date-safe review deliverable, distinct from consent-filtered contact exports.
    review = pd.read_csv(output/'household_rankings.csv').head(REVIEW_CAPACITY)
    assert len(review)==REVIEW_CAPACITY and review.household_id.is_unique
    review.to_csv(output/'household_review_list.csv', index=False)
    # Reuse the audited recognized-giving history for the same household mapping.
    mapping=growth.household_mapping(people)
    history=giving.assign(household_id=giving.constituent_id.astype(str).map(mapping)).dropna(subset=['household_id'])
    history=history.loc[history.fy.le(2025)].groupby(['household_id','fy'],as_index=False).recognized_giving.sum()
    history.to_csv(output/'household_history.csv',index=False)
    spec_rows = []
    for name,(kind,target) in (SPECS | SENSITIVITIES).items():
        spec_rows.append({'specification': name, 'type': kind, 'training_target': target,
                          'features': ','.join(growth.FEATURES) if kind!='rule' else target,
                          'choices': json.dumps(PARAMETERS | ({'loss':'squared_error'} if kind=='regressor' else {})) if kind!='rule' else 'Descending amount; fractional ties',
                          'validation_net_hard_1000': float(average.loc[average.specification.eq(name) & average.capacity.eq(1000),'net_hard_change'].iloc[0]),
                          'status': 'selected' if name==selected else 'post-comparison accounting sensitivity' if name in SENSITIVITIES else 'comparison'})
    specifications = pd.DataFrame(spec_rows)
    specifications.to_csv(output/'specifications.csv', index=False)
    manifest = {
        'synthetic': True, 'target': 'Compare signed hard-credit dollar growth and next-year gift dollars',
        'selection_metric': 'Mean tie-aware observed net hard-credit change at 1000 across score FY2022–FY2024',
        'selected_specification': selected, 'score_date': '2025-06-30',
        'review_capacity': REVIEW_CAPACITY, 'policy_version': POLICY_VERSION, 'capacity_decision': POLICY_NOTE,
        'scope': 'Existing active $1–$1,199 person panel; connected spouse households; all linked giving summed',
        'selection_is_exploratory': True, 'stress': 'FY2025→FY2026 previously observed synthetic shock; no retuning',
        'sensitivity_note': 'Two recognized-dollar regressors added after the first six-policy comparison exposed credit-mix effects. Descriptive sensitivities only; excluded from frozen primary selection.',
        'bootstrap': f'{draws} paired household resamples jointly across folds; fixed fits; excludes training/selection uncertainty',
        'cash_note': 'Hard credit is a positive-payment ledger proxy, not audited net receipts; refunds/costs are not modeled. Recognized giving includes soft credit.',
        'causal_note': 'Observed giving and giving changes are not incremental revenue caused by outreach.',
        'operational_status': 'Analysis preview only; no replacement enrollment or export activation',
        'sources': {name:{'path':str(path.relative_to(ROOT)), 'sha256':hashlib.sha256(path.read_bytes()).hexdigest()} for name,path in sources.items()},
        'rankings_sha256': hashlib.sha256((output/'household_rankings.csv').read_bytes()).hexdigest(),
        'previews_sha256': hashlib.sha256((output/'all_ranking_previews.csv').read_bytes()).hexdigest(),
        'review_list_sha256': hashlib.sha256((output/'household_review_list.csv').read_bytes()).hexdigest(),
        'versions': {'python':platform.python_version(),'pandas':pd.__version__,'numpy':np.__version__,'sklearn':sklearn.__version__},
    }
    (output/'manifest.json').write_text(json.dumps(manifest, indent=2))
    write_assumptions(output)
    make_charts(average, output, selected, cv)
    selected_row=average.loc[average.specification.eq(selected)].iloc[0]
    frequency_row=average.loc[average.specification.eq('Any giving increase')].iloc[0]
    interval=intervals.loc[intervals.comparison.eq(selected+' absolute') & intervals.metric.eq('hard_delta')].iloc[0]
    money=lambda v: f'-${abs(v):,.0f}' if v<0 else f'${v:,.0f}'
    (output/'FINDINGS.md').write_text('\n'.join([
        '# Current findings: 1,000-household dollar-growth review list', '',
        'Capacity is a user-selected review policy. Rank determines review order; it is not proof of an optimal contact budget.', '',
        f'Selected specification: **{selected}**.',
        f'Mean observed hard-credit growth across three temporal folds: **{money(selected_row.net_hard_change)}**.',
        f'Any-increase comparison: **{money(frequency_row.net_hard_change)}**.',
        f'Conditional 95% household-bootstrap interval: **{money(interval.low_95)} to {money(interval.high_95)}**.',
        f'Credit-mix caveat: recognized giving change is **{money(selected_row.net_recognized_change)}**.', '',
        'The current score-date review deliverable has exactly 1,000 unique households. Former-major status is an overlay, not a reserved quota.',
        'Larger recognized giving must be distinguished from direct hard-credit giving. Next-year-dollar ranking remains a retention comparison.', '',
        'All data and cultivation fields are synthetic. These are observed household giving changes, not contact-caused revenue or household forecasts.',
        'Bootstrap fits are fixed and exclude model-training and selection uncertainty. The shock-period stress evidence was previously observed.',
    ]))
    print(average[['specification','capacity','net_hard_change','next_hard_giving','increases','current_150plus','current_10orless']].to_string(index=False), flush=True)
    return {'manifest':manifest,'cv':cv,'average':average,'intervals':intervals,
            'stress':pd.DataFrame(stress),'specifications':specifications,
            'previews':pd.concat(previews,ignore_index=True)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--draws', type=int, default=1000)
    args = parser.parse_args()
    if args.draws < 100:
        parser.error('Use at least 100 bootstrap draws.')
    run_analysis(args.output, args.draws)
