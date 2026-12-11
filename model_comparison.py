"""Compare bounded, time-ordered $2K-upgrade model specifications.

This script selects models using FY2024 -> FY2025 validation only. FY2025 ->
FY2026 remains untouched for a later final stress test.

Run after modeling_pipeline.py:
    python3 model_comparison.py \
      --feature-panel outputs/modeling_v1/person_year_features_v1.csv \
      --cultivation donor_prediction_capstone_project/tables/cultivation.csv \
      --output-dir outputs/modeling_v1/model_comparison
"""

from __future__ import annotations

import argparse
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


NUMERIC_FEATURES = [
    "score_year_giving", "score_year_max_payment", "score_year_payment_count",
    "payment_amount_to_score", "payment_count_to_score", "max_payment_to_score",
    "modern_years_active", "recurring_giving_t", "is_recurring_t", "has_outright_t",
    "soft_amount_to_score", "soft_credit_count_to_score", "has_soft_credit_history",
    "has_daf_history", "has_legacy_history", "legacy_years_active", "tenure_years",
    "prior_year_giving", "prior_year_observed", "growth_vs_prior", "prior_major",
    "passport_titles_prior", "passport_genre_breadth_prior", "passport_observed_prior",
    "prior_campaign_record_count", "prior_campaign_method_breadth", "campaign_observed_prior",
]
CATEGORICAL_FEATURES = ["momentum_group"]


def expected_ranking_metrics(
    y: pd.Series, score: pd.Series, k_values=(125, 500, 1000), probability_score: bool = False
) -> dict:
    """Return tie-aware expected ranking metrics at operational list sizes."""
    d = pd.DataFrame({"y": y.astype(float), "score": score.astype(float).fillna(-np.inf)})
    event_rate = d["y"].mean()
    metrics = {
        "rows": len(d),
        "events": int(d["y"].sum()),
        "event_rate": event_rate,
        "pr_auc": average_precision_score(d["y"], d["score"]) if d["y"].nunique() == 2 else np.nan,
        "brier": (
            brier_score_loss(d["y"], np.clip(d["score"], 0, 1))
            if probability_score and d["y"].nunique() == 2
            else np.nan
        ),
    }
    groups = d.groupby("score", dropna=False).agg(rows=("y", "size"), events=("y", "sum")).sort_index(ascending=False)
    before = groups["rows"].cumsum() - groups["rows"]
    for k in k_values:
        take = (k - before).clip(lower=0).clip(upper=groups["rows"])
        expected_hits = float((take / groups["rows"] * groups["events"]).sum())
        precision = expected_hits / min(k, len(d))
        metrics[f"expected_hits_at_{k}"] = expected_hits
        metrics[f"precision_at_{k}"] = precision
        metrics[f"recall_at_{k}"] = expected_hits / max(d["y"].sum(), 1)
        metrics[f"lift_at_{k}"] = precision / event_rate if event_rate else np.nan
    return metrics


def household_bootstrap_differences(
    validation: pd.DataFrame,
    baseline_score: pd.Series,
    candidate_scores: dict[str, pd.Series],
    n_bootstrap: int = 300,
) -> pd.DataFrame:
    """Percentile intervals for paired precision differences via household bootstrap.

    These intervals reflect sampling uncertainty in this single validation
    cohort. They do not correct for target construction, treatment effects, or
    synthetic-data artifacts.
    """
    rng = np.random.default_rng(42)
    groups = validation.groupby("household_id", dropna=False).indices
    group_indices = list(groups.values())
    n_groups = len(group_indices)
    observed = {}
    for name, score in candidate_scores.items():
        observed[name] = {
            k: expected_ranking_metrics(validation["y_2000"], score)[f"precision_at_{k}"]
            - expected_ranking_metrics(validation["y_2000"], baseline_score)[f"precision_at_{k}"]
            for k in (125, 1000)
        }
    draws = {(name, k): [] for name in candidate_scores for k in (125, 1000)}
    y = validation["y_2000"].reset_index(drop=True)
    baseline = baseline_score.reset_index(drop=True)
    candidates = {name: score.reset_index(drop=True) for name, score in candidate_scores.items()}
    for _ in range(n_bootstrap):
        sampled = rng.integers(0, n_groups, size=n_groups)
        idx = np.concatenate([group_indices[i] for i in sampled])
        base_metrics = expected_ranking_metrics(y.iloc[idx], baseline.iloc[idx])
        for name, score in candidates.items():
            candidate_metrics = expected_ranking_metrics(y.iloc[idx], score.iloc[idx])
            for k in (125, 1000):
                draws[(name, k)].append(
                    candidate_metrics[f"precision_at_{k}"] - base_metrics[f"precision_at_{k}"]
                )
    rows = []
    for (name, k), values in draws.items():
        rows.append({
            "candidate": name,
            "baseline": "giving_band_baseline",
            "metric": f"precision_at_{k}_difference",
            "observed_difference": observed[name][k],
            "interval_low_95": np.quantile(values, 0.025),
            "interval_high_95": np.quantile(values, 0.975),
            "resampling_unit": "household",
            "bootstrap_replicates": n_bootstrap,
            "interval_scope": "FY2024-to-FY2025 sampling uncertainty only",
        })
    return pd.DataFrame(rows)


def collapse_to_household(validation: pd.DataFrame, score: pd.Series) -> pd.DataFrame:
    """Evaluate one primary prospect per household using the highest person score.

    A household is a positive outcome when either linked person reaches the
    target in the label year. This matches household-coordinated outreach while
    leaving person-level labels unchanged in the training data.
    """
    d = validation[["household_id", "y_2000"]].copy()
    d["score"] = score
    return d.groupby("household_id", as_index=False).agg(
        y_2000=("y_2000", "max"), score=("score", "max")
    )


def build_logistic() -> Pipeline:
    numeric = Pipeline([
        ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
        ("scale", StandardScaler()),
    ])
    categorical = Pipeline([
        ("imputer", SimpleImputer(strategy="most_frequent")),
        ("one_hot", OneHotEncoder(handle_unknown="ignore")),
    ])
    prep = ColumnTransformer([
        ("numeric", numeric, NUMERIC_FEATURES),
        ("categorical", categorical, CATEGORICAL_FEATURES),
    ])
    return Pipeline([
        ("preprocess", prep),
        ("model", LogisticRegression(C=0.3, class_weight="balanced", max_iter=3000, random_state=42)),
    ])


def build_hist_gradient_boosting() -> Pipeline:
    # This deliberately uses a small, regularized tree model because only 38
    # training events are available. It is a comparison candidate, not a wide
    # hyperparameter search.
    numeric = Pipeline([("imputer", SimpleImputer(strategy="median", add_indicator=True))])
    categorical = Pipeline([
        ("imputer", SimpleImputer(strategy="most_frequent")),
        ("one_hot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
    ])
    prep = ColumnTransformer([
        ("numeric", numeric, NUMERIC_FEATURES),
        ("categorical", categorical, CATEGORICAL_FEATURES),
    ], sparse_threshold=0)
    return Pipeline([
        ("preprocess", prep),
        ("model", HistGradientBoostingClassifier(
            learning_rate=0.05, max_iter=100, max_leaf_nodes=7,
            min_samples_leaf=250, l2_regularization=5.0, random_state=42,
        )),
    ])


def add_historical_cultivation_segment(panel: pd.DataFrame, cultivation_path: Path) -> pd.DataFrame:
    cult = pd.read_csv(
        cultivation_path,
        usecols=["synthetic_id", "fiscal_year", "contacted", "holdout"],
        dtype={"synthetic_id": "string"},
    ).rename(columns={"synthetic_id": "constituent_id", "fiscal_year": "score_fy"})
    out = panel.merge(cult, on=["constituent_id", "score_fy"], how="left", validate="one_to_one")
    out["historical_cultivation_segment"] = "not_selected"
    out.loc[out["holdout"].eq(True), "historical_cultivation_segment"] = "selected_holdout"
    out.loc[out["contacted"].eq(True), "historical_cultivation_segment"] = "contacted"
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feature-panel", type=Path, required=True)
    parser.add_argument("--cultivation", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    panel = pd.read_csv(args.feature_panel, dtype={"constituent_id": "string", "household_id": "string"})
    required = set(NUMERIC_FEATURES + CATEGORICAL_FEATURES + ["score_fy", "y_2000", "constituent_id"])
    missing = sorted(required - set(panel.columns))
    if missing:
        raise ValueError(f"Feature panel is missing: {missing}")
    # $1--$50 donors have a separate $100+ low-dollar-growth campaign. This
    # model's high-touch $2K-upgrade queue starts above $50.
    panel = panel.loc[panel["score_year_giving"].gt(50)].copy()
    panel = add_historical_cultivation_segment(panel, args.cultivation)

    train = panel.loc[panel["score_fy"].isin([2022, 2023])].copy()
    validation = panel.loc[panel["score_fy"].eq(2024)].copy()
    # FY2025 is intentionally not read for scoring or tuning in this script.
    x_train, y_train = train[NUMERIC_FEATURES + CATEGORICAL_FEATURES], train["y_2000"]
    x_valid, y_valid = validation[NUMERIC_FEATURES + CATEGORICAL_FEATURES], validation["y_2000"]

    specs = [
        {
            "specification": "giving_band_baseline",
            "description": "Rank only by score-year recognized giving; ties are evaluated as expected random ordering.",
            "training_rows": 0,
            "training_events": 0,
            "status": "validation_only_baseline",
        },
        {
            "specification": "regularized_logistic",
            "description": "L2 logistic regression (C=0.3), balanced classes, median/mode imputation, scaling and one-hot momentum.",
            "training_rows": len(train),
            "training_events": int(y_train.sum()),
            "status": "fit_on_FY2022_2023",
        },
        {
            "specification": "regularized_hist_gradient_boosting",
            "description": "Restricted HistGradientBoosting: 7 leaves, min leaf 250, L2=5, 100 iterations; no tuning grid.",
            "training_rows": len(train),
            "training_events": int(y_train.sum()),
            "status": "fit_on_FY2022_2023",
        },
    ]
    scores = {"giving_band_baseline": validation["score_year_giving"].astype(float)}
    models = {
        "regularized_logistic": build_logistic(),
        "regularized_hist_gradient_boosting": build_hist_gradient_boosting(),
    }
    for name, model in models.items():
        if name == "regularized_hist_gradient_boosting":
            positive_weight = (len(y_train) - int(y_train.sum())) / int(y_train.sum())
            sample_weight = np.where(y_train.eq(1), positive_weight, 1.0)
            model.fit(x_train, y_train, model__sample_weight=sample_weight)
        else:
            model.fit(x_train, y_train)
        scores[name] = pd.Series(model.predict_proba(x_valid)[:, 1], index=validation.index)

    score_output = validation[[
        "constituent_id", "household_id", "score_fy", "y_2000", "historical_cultivation_segment", "prior_major"
    ]].copy()
    metric_rows = []
    for name, score in scores.items():
        score_output[name] = score.to_numpy()
        for segment in ["all", "not_selected", "selected_holdout", "contacted"]:
            d = validation if segment == "all" else validation.loc[
                validation["historical_cultivation_segment"].eq(segment)
            ]
            metric_rows.append({
                "specification": name,
                "evaluation_cohort": "FY2024_score_to_FY2025_label",
                "evaluation_unit": "person",
                "segment": segment,
                **expected_ranking_metrics(
                    d["y_2000"], score.loc[d.index], probability_score=name != "giving_band_baseline"
                ),
            })
        household = collapse_to_household(validation, score)
        metric_rows.append({
            "specification": name,
            "evaluation_cohort": "FY2024_score_to_FY2025_label",
            "evaluation_unit": "household_deduplicated",
            "segment": "all",
            **expected_ranking_metrics(
                household["y_2000"], household["score"], probability_score=name != "giving_band_baseline"
            ),
        })
    metrics = pd.DataFrame(metric_rows)
    household_scores = {
        name: collapse_to_household(validation, score).set_index("household_id")["score"]
        for name, score in scores.items()
    }
    household_validation = collapse_to_household(validation, scores["giving_band_baseline"])
    intervals = household_bootstrap_differences(
        household_validation,
        household_scores["giving_band_baseline"].reset_index(drop=True),
        {name: score.reset_index(drop=True) for name, score in household_scores.items() if name != "giving_band_baseline"},
    )
    specs = pd.DataFrame(specs)
    specs["feature_count"] = [1, len(NUMERIC_FEATURES) + len(CATEGORICAL_FEATURES), len(NUMERIC_FEATURES) + len(CATEGORICAL_FEATURES)]
    run_info = pd.DataFrame([{
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "scikit_learn": sklearn.__version__,
        "training_score_years": "FY2022,FY2023",
        "validation_score_year": "FY2024",
        "reserved_final_test_score_year": "FY2025 (not used)",
        "primary_target": "next-year recognized giving >= $2,000",
    }])
    specs.to_csv(args.output_dir / "model_specifications.csv", index=False)
    metrics.to_csv(args.output_dir / "validation_metrics.csv", index=False)
    intervals.to_csv(args.output_dir / "validation_difference_intervals.csv", index=False)
    score_output.to_csv(args.output_dir / "validation_scores.csv", index=False)
    run_info.to_csv(args.output_dir / "run_metadata.csv", index=False)

    print("Validation metrics: all eligible donors")
    print(metrics.loc[(metrics["segment"].eq("all")) & (metrics["evaluation_unit"].eq("person"))].to_string(index=False))
    print("\nValidation metrics: household-deduplicated final-list simulation")
    print(metrics.loc[metrics["evaluation_unit"].eq("household_deduplicated")].to_string(index=False))
    print("\nDiagnostic validation metrics: historically not selected")
    print(metrics.loc[(metrics["segment"].eq("not_selected")) & (metrics["evaluation_unit"].eq("person"))].to_string(index=False))
    print("\nHousehold-bootstrap intervals: candidate minus giving-band baseline")
    print(intervals.to_string(index=False))


if __name__ == "__main__":
    main()
