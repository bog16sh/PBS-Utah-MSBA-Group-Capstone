"""Audit dollar forecast errors without changing the selected outreach ranking.

Uses the frozen model, prepared sources and expanding temporal folds. This is
post-selection diagnostic evidence, not a new untouched test or model search.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from threadpoolctl import threadpool_limits

import donation_value_modeling as value
import giving_growth_modeling as growth

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / 'outputs/prediction_accuracy'
FOLDS = (2022, 2023, 2024)
MODEL = 'Selected growth model'
ZERO = 'No change'
MEAN = 'Training mean change'
MEDIAN = 'Training median change'
METHODS = (MODEL, ZERO, MEAN, MEDIAN)


def error_metrics(actual, prediction, weights=None):
    actual = np.asarray(actual, dtype=float)
    prediction = np.asarray(prediction, dtype=float)
    weights = np.ones(len(actual)) if weights is None else np.asarray(weights, dtype=float)
    if actual.ndim != 1 or prediction.shape != actual.shape or weights.shape != actual.shape:
        raise ValueError('Actual values, forecasts and weights must be aligned one-dimensional arrays.')
    if not all(np.isfinite(a).all() for a in (actual, prediction, weights)) or (weights < 0).any() or weights.sum() <= 0:
        raise ValueError('Finite values and nonnegative weights with positive total are required.')
    error = prediction - actual
    mse = float(np.average(error ** 2, weights=weights))
    return {
        'effective_households': float(weights.sum()),
        'mae': float(np.average(np.abs(error), weights=weights)),
        'mse': mse, 'rmse': float(np.sqrt(mse)),
        'bias': float(np.average(error, weights=weights)),
        'predicted_mean_change': float(np.average(prediction, weights=weights)),
        'actual_mean_change': float(np.average(actual, weights=weights)),
        'predicted_total_change': float(weights @ prediction),
        'actual_total_change': float(weights @ actual),
    }


def forecasts(train, evaluation, selected):
    # These constants are estimated only from completed training examples.
    target = train.hard_delta.to_numpy(float)
    if not len(target) or not np.isfinite(target).all():
        raise ValueError('Completed finite training outcomes are required.')
    return {
        MODEL: value.fit_predict(train, evaluation, selected),
        ZERO: np.zeros(len(evaluation)),
        MEAN: np.full(len(evaluation), target.mean()),
        MEDIAN: np.full(len(evaluation), np.median(target)),
    }


def summarize(metrics):
    """Equal weight to years, as in the frozen ranking comparison.

    Aggregate RMSE is sqrt(mean yearly MSE), not the mean yearly RMSE.
    Within each year, every benchmark uses the same model-selected households.
    """
    averaged = ['effective_households', 'mae', 'mse', 'bias', 'predicted_mean_change',
                'actual_mean_change', 'predicted_total_change', 'actual_total_change']
    result = metrics.groupby(['scope', 'method'], as_index=False)[averaged].mean()
    result['rmse'] = np.sqrt(result.mse)
    result['folds'] = metrics.groupby(['scope', 'method']).score_fy.nunique().to_numpy()
    baseline = result.loc[result.method.eq(ZERO)].set_index('scope')
    for metric in ('mae', 'rmse'):
        denominator = result.scope.map(baseline[metric])
        result[metric + '_improvement_vs_no_change'] = 1 - result[metric] / denominator.where(denominator.ne(0))
    return result


def paired_error_intervals(predictions, draws=1000):
    """Paired household bootstrap across years, conditional on fixed fits/lists."""
    data = predictions.loc[predictions.phase.eq('validation')].copy()
    ids = sorted(data.household_id.unique())
    positions = pd.Index(ids)
    components = []
    for fy in FOLDS:
        part = data.loc[data.score_fy.eq(fy)]
        ix = positions.get_indexer(part.household_id)
        model_error = part.model_predicted_change.to_numpy() - part.hard_delta.to_numpy()
        zero_error = -part.hard_delta.to_numpy()
        year = []
        for weight in (np.ones(len(part)), part.selected_weight.to_numpy()):
            block = np.zeros((len(ids), 5))
            block[ix] = np.column_stack([weight, weight * np.abs(model_error),
                weight * model_error ** 2, weight * np.abs(zero_error), weight * zero_error ** 2])
            year.append(block)
        components.append(year)
    matrix = np.concatenate([block for year in components for block in year], axis=1)
    rng = np.random.default_rng(20261124)
    differences = {scope: {'mae': [], 'rmse': []} for scope in ('All eligible households', 'Same model-selected 1000')}
    with threadpool_limits(limits=2):
        for _ in range(draws):
            counts = rng.multinomial(len(ids), np.full(len(ids), 1 / len(ids)))
            # Shape: year x scope x component; the same household count applies across years.
            totals = (counts @ matrix).reshape(len(FOLDS), 2, 5)
            if (totals[:, :, 0] <= 0).any():
                raise ValueError('Bootstrap draw has an empty scope.')
            for si, scope in enumerate(differences):
                t = totals[:, si]
                differences[scope]['mae'].append(np.mean(t[:, 1] / t[:, 0]) - np.mean(t[:, 3] / t[:, 0]))
                differences[scope]['rmse'].append(np.sqrt(np.mean(t[:, 2] / t[:, 0])) - np.sqrt(np.mean(t[:, 4] / t[:, 0])))
    return pd.DataFrame([{'scope': scope, 'metric': metric, 'comparison': 'Model minus no change',
        'low_95': float(np.quantile(values, .025)), 'high_95': float(np.quantile(values, .975)), 'draws': draws}
        for scope, metrics in differences.items() for metric, values in metrics.items()])


def run_audit(output=OUTPUT):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    selected_manifest_path = value.OUTPUT / 'manifest.json'
    frozen_paths = [value.OUTPUT / n for n in (
        'manifest.json', 'household_rankings.csv', 'household_review_list.csv', 'cv_average.csv', 'fold_metrics.csv')]
    before = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in frozen_paths}
    manifest = json.loads(selected_manifest_path.read_text())
    if not manifest.get('synthetic') or manifest['selected_specification'] != 'Net hard-credit growth':
        raise ValueError('This diagnostic is defined for the frozen synthetic hard-credit-growth model.')
    selected = manifest['selected_specification']
    if manifest['versions']['sklearn'] != sklearn.__version__:
        raise ValueError('Use scikit-learn ' + manifest['versions']['sklearn'] + ' to reproduce the frozen fits.')
    for source in manifest['sources'].values():
        if hashlib.sha256((ROOT / source['path']).read_bytes()).hexdigest() != source['sha256']:
            raise ValueError('Prepared input does not match the selected analysis manifest.')
    people = pd.read_csv(ROOT / manifest['sources']['panel']['path'],
        dtype={'constituent_id': 'string', 'household_id': 'string', 'spouse_id': 'string'})
    giving = pd.read_csv(ROOT / manifest['sources']['giving']['path'], dtype={'constituent_id': 'string'})
    panel, _ = growth.build_panel(people, giving)
    if panel.duplicated(['household_id', 'score_fy']).any():
        raise ValueError('Household/fiscal-year keys must be unique.')
    reference = pd.read_csv(value.OUTPUT / 'fold_metrics.csv')
    reference = reference.loc[reference.specification.eq(selected) & reference.capacity.eq(1000)].set_index('score_fy')
    fold_metrics, prediction_rows, stress_metrics, sample_checks = [], [], [], []
    for fy in (*FOLDS, 2025):
        train = panel.loc[panel.score_fy.lt(fy)]
        evaluation = panel.loc[panel.score_fy.eq(fy)].reset_index(drop=True)
        assert len(train) and len(evaluation) >= 1000
        assert int(train.score_fy.max()) + 1 <= fy
        print(f'Audit FY{fy}: training {len(train):,}, evaluation {len(evaluation):,}', flush=True)
        predicted = forecasts(train, evaluation, selected)
        weights = growth.fractional_weights(predicted[MODEL], 1000)
        actual = evaluation.hard_delta.to_numpy(float)
        if fy in FOLDS:
            reproduced = float(weights @ actual)
            if not np.isclose(reproduced, reference.loc[fy, 'net_hard_change'], atol=1e-5, rtol=1e-9):
                raise ValueError(f'Frozen ranking outcome did not reproduce in FY{fy}.')
        else:
            # Reproduce the current historical preview exactly; never overwrite it.
            old = pd.read_csv(value.OUTPUT / 'household_rankings.csv').set_index('household_id')
            reproduced = pd.Series(predicted[MODEL], index=evaluation.household_id).reindex(old.index)
            if not np.allclose(reproduced, old.ranking_score, atol=1e-7, rtol=1e-9):
                raise ValueError('Current saved ranking scores did not reproduce.')
        for scope, w in [('All eligible households', np.ones(len(evaluation))), ('Same model-selected 1000', weights)]:
            for method, forecast in predicted.items():
                row = {'score_fy': fy, 'outcome_fy': fy + 1, 'scope': scope, 'method': method,
                       'training_rows': len(train), 'training_latest_score_fy': int(train.score_fy.max()),
                       **error_metrics(actual, forecast, w)}
                (fold_metrics if fy in FOLDS else stress_metrics).append(row)
        saved = evaluation[['household_id', 'score_fy', 'current_hard', 'next_hard', 'hard_delta']].copy()
        saved['phase'] = 'validation' if fy in FOLDS else 'previously_observed_stress'
        saved['selected_weight'] = weights
        for method, key in [(MODEL, 'model'), (ZERO, 'no_change'), (MEAN, 'training_mean'), (MEDIAN, 'training_median')]:
            saved[key + '_predicted_change'] = predicted[method]
        saved['model_error'] = predicted[MODEL] - actual
        saved['model_absolute_error'] = np.abs(saved.model_error)
        prediction_rows.append(saved)
        # Independent checks of three real output rows; no future features used.
        for i in (0, len(evaluation) // 2, len(evaluation) - 1):
            raw = evaluation.iloc[i]
            assert np.isclose(actual[i], raw.next_hard - raw.current_hard)
            assert np.isclose(saved.iloc[i].model_absolute_error, abs(predicted[MODEL][i] - actual[i]))
            sample_checks.append({'score_fy': fy, 'row': i, 'target_and_error_reconciled': True})
    folds = pd.DataFrame(fold_metrics)
    average = summarize(folds)
    stress = pd.DataFrame(stress_metrics)
    predictions = pd.concat(prediction_rows, ignore_index=True)
    assert not predictions.duplicated(['household_id', 'score_fy']).any()
    folds.to_csv(output / 'fold_errors.csv', index=False)
    average.to_csv(output / 'average_errors.csv', index=False)
    stress.to_csv(output / 'stress_errors.csv', index=False)
    predictions.to_csv(output / 'household_predictions.csv', index=False)
    intervals = paired_error_intervals(predictions)
    intervals.to_csv(output / 'paired_error_intervals.csv', index=False)
    # Large misses are disclosed, not trimmed out of headline MAE/RMSE.
    predictions.loc[predictions.phase.eq('validation')].nlargest(20, 'model_absolute_error').to_csv(
        output / 'largest_errors.csv', index=False)
    after = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in frozen_paths}
    assert before == after, 'The audit must not modify the selected policy or roster.'
    audit_manifest = {
        'synthetic': True, 'selected_specification': selected, 'retuned': False,
        'purpose': 'Post-selection error diagnostic; not an independent test or causal outreach evaluation',
        'target': 'Next-year hard-credit giving minus current-year hard-credit giving, including declines and lapses',
        'validation_score_fys': list(FOLDS), 'stress_score_fy': 2025,
        'fold_aggregation': 'Equal weight to validation years; RMSE = sqrt(mean fold MSE)',
        'list_evaluation': 'Same model-selected 1,000-weight list for every forecast method; fractional score ties',
        'benchmarks': {'No change': 'Zero growth / next-year direct giving equals current direct giving',
            'Training mean change': 'Mean completed training change; MSE-oriented constant benchmark',
            'Training median change': 'Median completed training change; MAE-oriented constant benchmark'},
        'bias_definition': 'Predicted minus actual; positive means overprediction',
        'source_manifest_sha256': before[str(selected_manifest_path.relative_to(ROOT))],
        'sources': manifest['sources'], 'frozen_artifacts_unchanged': before == after,
        'versions': {'python': platform.python_version(), 'numpy': np.__version__, 'pandas': pd.__version__, 'sklearn': sklearn.__version__},
        'model_parameters': value.PARAMETERS, 'features': growth.FEATURES,
        'code_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                       for name in ('prediction_accuracy.py', 'donation_value_modeling.py', 'giving_growth_modeling.py')},
        'uncertainty': '1000 paired household bootstrap draws jointly across validation years; fixed fits and fixed list weights; excludes retraining and selection uncertainty',
        'row_spot_checks': sample_checks,
    }
    (output / 'manifest.json').write_text(json.dumps(audit_manifest, indent=2))
    write_findings(output, average, folds, stress, intervals)
    print(average[['scope', 'method', 'mae', 'rmse', 'bias']].to_string(index=False), flush=True)
    return {'average': average, 'folds': folds, 'stress': stress, 'intervals': intervals, 'manifest': audit_manifest}


def write_findings(output, average, folds, stress, intervals):
    lines = ['# Dollar prediction accuracy audit', '',
        'Synthetic data only. Frozen model, same prepared household features and FY2022–FY2024 temporal folds. '
        'This is a diagnostic added after model selection, not an untouched final test. No model, ranking, '
        'dashboard roster or operational record is changed.', '']
    selected = average.loc[average.scope.eq('Same model-selected 1000')].set_index('method')
    full = average.loc[average.scope.eq('All eligible households')].set_index('method')
    lines += ['## Conclusion', '',
        f'On the selected list, average absolute error is ${selected.loc[MODEL,"mae"]:.2f} per household, '
        f'versus ${selected.loc[ZERO,"mae"]:.2f} for no change. RMSE is ${selected.loc[MODEL,"rmse"]:.2f} '
        f'versus ${selected.loc[ZERO,"rmse"]:.2f}. The model improves the large-error-sensitive metric '
        'but does not beat the simple no-change forecast on average absolute error.', '',
        f'Across all eligible households, model MAE is ${full.loc[MODEL,"mae"]:.2f} versus '
        f'${full.loc[ZERO,"mae"]:.2f}; model RMSE is ${full.loc[MODEL,"rmse"]:.2f} versus '
        f'${full.loc[ZERO,"rmse"]:.2f}.', '',
        '**Use as an exploratory review ranking, not a reliable individual dollar forecast.** '
        'Do not describe these results with a single percent-accuracy claim. '
        'The frozen ranking is retained for comparability; this audit does not establish production readiness.', '']
    for scope in ('All eligible households', 'Same model-selected 1000'):
        lines += ['## ' + scope, '', '| Forecast | MAE / household | RMSE / household | Bias / household |',
                  '|---|---:|---:|---:|']
        for method in METHODS:
            r = average.loc[average.scope.eq(scope) & average.method.eq(method)].iloc[0]
            lines.append(f'| {method} | ${r.mae:,.2f} | ${r.rmse:,.2f} | ${r.bias:,.2f} |')
        model = average.loc[average.scope.eq(scope) & average.method.eq(MODEL)].iloc[0]
        lines += ['', f'Model change versus no change: MAE {model.mae_improvement_vs_no_change:+.1%}; '
                  f'RMSE {model.rmse_improvement_vs_no_change:+.1%}. Positive is better; negative is worse.', '']
    lines += ['## Conditional error differences versus no change', '',
        'Negative differences favor the model; positive differences favor no change. '
        'Households are resampled jointly across years. Fits and selected list weights stay fixed.', '',
        '| Scope | Metric | 95% low, dollars | 95% high, dollars |', '|---|---|---:|---:|']
    for r in intervals.itertuples():
        lines.append(f'| {r.scope} | {r.metric.upper()} | {r.low_95:.2f} | {r.high_95:.2f} |')
    lines += ['', '## Interpretation', '',
        '- MAE is the average absolute dollar miss per household. RMSE gives large misses more weight.',
        '- Bias is predicted minus actual change. These are errors in dollar change, not probabilities or percent accuracy.',
        '- The no-change forecast is zero growth, not zero donations. Training constants use no evaluation outcomes.',
        '- Benchmarks are evaluated on the same households, including the same model-selected list weights.',
        '- Every validation year receives equal weight. RMSE is the square root of mean yearly MSE.',
        '- Headline errors include outliers. `largest_errors.csv` discloses the largest validation misses.',
        '- `household_predictions.csv` contains each scored household-year, predicted change and actual change for rerun checks.',
        '- The FY2025 → FY2026 synthetic shock is in `stress_errors.csv`, never mixed into validation averages.',
        '- Choosing the model on these same folds makes the evidence exploratory. There is no new independent test.',
        '- Hard credit is a positive-payment proxy; changing credit attribution can affect growth without equivalent recognized-giving growth.',
        '- No causal outreach effect, model retuning, optimal capacity claim or exact gift forecast is established.', '']
    (output / 'FINDINGS.md').write_text('\n'.join(lines))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    run_audit(args.output)
