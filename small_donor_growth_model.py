"""Model a low-dollar donor-growth queue without using future information.

Business contract
-----------------
Eligible score population: recognized giving of $1--$50 in the score fiscal year.
Outcome: recognized giving of $100+ in the following fiscal year.
Operational design: one household-level ranked queue; the top 20 households
receive human review and the remaining eligible households are candidates for a
consent-filtered, approved digital nurture program.

Model selection uses FY2024 -> FY2025 only. FY2025 -> FY2026 is a frozen
stress test. IDs are used only for joins, deterministic tie-breaking, and
tracking; they are never candidate features.

Run after modeling_pipeline.py:
    python3 small_donor_growth_model.py \
      --feature-panel outputs/modeling_v1/person_year_features_v1.csv \
      --output-dir outputs/modeling_v1/small_donor_growth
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
K_VALUES = (20, 125, 1000, 5000)


def ranking_metrics(y: pd.Series, score: pd.Series, probability_score: bool = False) -> dict:
    """Tie-aware household ranking metrics at pre-specified queue sizes."""
    d = pd.DataFrame({"y": y.astype(float), "score": score.astype(float).fillna(-np.inf)})
    event_rate = d["y"].mean()
    result = {
        "rows": len(d), "events": int(d["y"].sum()), "event_rate": event_rate,
        "pr_auc": average_precision_score(d["y"], d["score"]) if d["y"].nunique() == 2 else np.nan,
        "brier": brier_score_loss(d["y"], np.clip(d["score"], 0, 1))
        if probability_score and d["y"].nunique() == 2 else np.nan,
    }
    groups = d.groupby("score", dropna=False).agg(rows=("y", "size"), events=("y", "sum")).sort_index(ascending=False)
    before = groups["rows"].cumsum() - groups["rows"]
    for k in K_VALUES:
        take = (k - before).clip(lower=0).clip(upper=groups["rows"])
        hits = float((take / groups["rows"] * groups["events"]).sum())
        result[f"expected_hits_at_{k}"] = hits
        result[f"precision_at_{k}"] = hits / min(k, len(d))
        result[f"recall_at_{k}"] = hits / max(d["y"].sum(), 1)
        result[f"lift_at_{k}"] = result[f"precision_at_{k}"] / event_rate if event_rate else np.nan
    return result


def collapse_household(frame: pd.DataFrame, score: pd.Series) -> pd.DataFrame:
    """Choose the highest scored person as household primary and max outcome as household target."""
    d = frame[["household_id", "constituent_id", "y_100"]].copy()
    d["score"] = score.to_numpy()
    d = d.sort_values(["household_id", "score", "constituent_id"], ascending=[True, False, True])
    primary = d.drop_duplicates("household_id", keep="first")
    outcome = d.groupby("household_id", as_index=False)["y_100"].max()
    return primary.drop(columns="y_100").merge(outcome, on="household_id", validate="one_to_one")


def bootstrap_precision_difference(
    validation_households: pd.DataFrame, baseline: pd.Series, candidate: pd.Series, n_bootstrap: int = 500
) -> pd.DataFrame:
    """Paired household bootstrap intervals; uncertainty from this cohort only."""
    rng = np.random.default_rng(42)
    d = validation_households.reset_index(drop=True)
    y = d["y_100"]
    base = baseline.reset_index(drop=True)
    cand = candidate.reset_index(drop=True)
    rows = []
    for k in (20, 1000):
        observed = ranking_metrics(y, cand)[f"precision_at_{k}"] - ranking_metrics(y, base)[f"precision_at_{k}"]
        values = []
        for _ in range(n_bootstrap):
            idx = rng.integers(0, len(d), size=len(d))
            values.append(
                ranking_metrics(y.iloc[idx], cand.iloc[idx])[f"precision_at_{k}"]
                - ranking_metrics(y.iloc[idx], base.iloc[idx])[f"precision_at_{k}"]
            )
        rows.append({
            "metric": f"precision_at_{k}_difference", "observed_difference": observed,
            "interval_low_95": float(np.quantile(values, 0.025)),
            "interval_high_95": float(np.quantile(values, 0.975)),
            "resampling_unit": "household", "bootstrap_replicates": n_bootstrap,
            "interval_scope": "FY2024-to-FY2025 sampling uncertainty only",
        })
    return pd.DataFrame(rows)


def logistic_model() -> Pipeline:
    prep = ColumnTransformer([
        ("numeric", Pipeline([("imputer", SimpleImputer(strategy="median", add_indicator=True)), ("scale", StandardScaler())]), NUMERIC_FEATURES),
        ("categorical", Pipeline([("imputer", SimpleImputer(strategy="most_frequent")), ("one_hot", OneHotEncoder(handle_unknown="ignore"))]), CATEGORICAL_FEATURES),
    ])
    return Pipeline([("preprocess", prep), ("model", LogisticRegression(C=0.3, class_weight="balanced", max_iter=3000, random_state=42))])


def boosting_model() -> Pipeline:
    prep = ColumnTransformer([
        ("numeric", Pipeline([("imputer", SimpleImputer(strategy="median", add_indicator=True))]), NUMERIC_FEATURES),
        ("categorical", Pipeline([("imputer", SimpleImputer(strategy="most_frequent")), ("one_hot", OneHotEncoder(handle_unknown="ignore", sparse_output=False))]), CATEGORICAL_FEATURES),
    ], sparse_threshold=0)
    return Pipeline([("preprocess", prep), ("model", HistGradientBoostingClassifier(
        learning_rate=0.05, max_iter=150, max_leaf_nodes=7, min_samples_leaf=100,
        l2_regularization=5.0, random_state=42,
    ))])


def score_models(train: pd.DataFrame, score_frame: pd.DataFrame) -> tuple[dict[str, pd.Series], list[dict]]:
    x_train = train[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
    y_train = train["y_100"]
    x_score = score_frame[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
    models = {"regularized_logistic": logistic_model(), "regularized_hist_gradient_boosting": boosting_model()}
    scores = {"giving_band_baseline": score_frame["score_year_giving"].astype(float)}
    specs = [{
        "specification": "giving_band_baseline", "description": "Rank by score-year recognized giving only.",
        "training_rows": 0, "training_events": 0, "status": "validation_only_baseline",
    }]
    positive_weight = (len(y_train) - int(y_train.sum())) / int(y_train.sum())
    for name, model in models.items():
        if name == "regularized_hist_gradient_boosting":
            model.fit(x_train, y_train, model__sample_weight=np.where(y_train.eq(1), positive_weight, 1.0))
            description = "Restricted HistGradientBoosting: 7 leaves, min leaf 100, L2=5, 150 iterations; no tuning grid."
        else:
            model.fit(x_train, y_train)
            description = "L2 logistic regression (C=0.3), balanced classes, training-only imputation and scaling."
        scores[name] = pd.Series(model.predict_proba(x_score)[:, 1], index=score_frame.index)
        specs.append({"specification": name, "description": description, "training_rows": len(train), "training_events": int(y_train.sum()), "status": "fit_on_FY2022_2023"})
    return scores, specs


def metrics_table(frame: pd.DataFrame, scores: dict[str, pd.Series], period: str) -> pd.DataFrame:
    rows = []
    for name, score in scores.items():
        hh = collapse_household(frame, score)
        metric = ranking_metrics(hh["y_100"], hh["score"], probability_score=name != "giving_band_baseline")
        rows.append({"evaluation_period": period, "evaluation_unit": "household", "specification": name, **metric})
    return pd.DataFrame(rows)


def operational_queue(frame: pd.DataFrame, score: pd.Series) -> pd.DataFrame:
    d = frame[[
        "constituent_id", "spouse_id", "household_id", "score_fy", "score_year_giving", "prior_year_giving",
        "momentum_group", "tenure_years", "is_recurring_t", "has_soft_credit_history", "has_daf_history",
    ]].copy()
    d["model_score"] = score.to_numpy()
    d = d.sort_values(["household_id", "model_score", "constituent_id"], ascending=[True, False, True]).drop_duplicates("household_id")
    d = d.sort_values(["model_score", "constituent_id"], ascending=[False, True]).reset_index(drop=True)
    d.insert(0, "rank", np.arange(1, len(d) + 1))
    d.insert(1, "recommended_route", np.where(d["rank"].le(20), "human_review", "consent_filtered_digital_nurture"))
    return d


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feature-panel", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    panel = pd.read_csv(args.feature_panel, dtype={"constituent_id": "string", "spouse_id": "string", "household_id": "string"})
    panel = panel.loc[panel["score_year_giving"].between(1, 50, inclusive="both")].copy()
    panel["y_100"] = panel["next_year_giving"].ge(100).astype(int)
    required = set(NUMERIC_FEATURES + CATEGORICAL_FEATURES + ["score_fy", "y_100", "household_id"])
    if missing := sorted(required - set(panel.columns)):
        raise ValueError(f"Feature panel missing: {missing}")

    train = panel.loc[panel["score_fy"].isin([2022, 2023])].copy()
    validation = panel.loc[panel["score_fy"].eq(2024)].copy()
    stress = panel.loc[panel["score_fy"].eq(2025)].copy()
    validation_scores, specifications = score_models(train, validation)
    validation_metrics = metrics_table(validation, validation_scores, "FY2024_score_to_FY2025_label")
    # Select on human-review capacity, then retain this choice without looking at FY2026.
    selected_name = validation_metrics.sort_values(["precision_at_20", "pr_auc"], ascending=False).iloc[0]["specification"]
    selected = validation_metrics.loc[validation_metrics["specification"].eq(selected_name)].copy()
    selected["selection_reason"] = "Highest validation household precision at the pre-specified human-review capacity of 20."

    validation_hh = collapse_household(validation, validation_scores["giving_band_baseline"])
    candidate_hh = collapse_household(validation, validation_scores[selected_name])
    intervals = bootstrap_precision_difference(validation_hh, validation_hh["score"], candidate_hh["score"])
    intervals.insert(0, "candidate", selected_name)
    intervals.insert(1, "baseline", "giving_band_baseline")

    # The FY2026 frame is scored only with the already selected specification.
    stress_scores, _ = score_models(train, stress)
    stress_metrics = metrics_table(stress, {selected_name: stress_scores[selected_name]}, "FY2025_score_to_FY2026_label")
    queue = operational_queue(stress, stress_scores[selected_name])

    pd.DataFrame(specifications).to_csv(args.output_dir / "model_specifications.csv", index=False)
    validation_metrics.to_csv(args.output_dir / "validation_metrics.csv", index=False)
    intervals.to_csv(args.output_dir / "validation_difference_intervals.csv", index=False)
    selected.to_csv(args.output_dir / "model_selection_record.csv", index=False)
    stress_metrics.to_csv(args.output_dir / "final_stress_test_metrics.csv", index=False)
    queue.to_csv(args.output_dir / "small_donor_growth_queue_FY2025_historical_demonstration.csv", index=False)
    pd.DataFrame([{
        "eligible_definition": "score_year_giving between $1 and $50 inclusive",
        "outcome_definition": "next_year_giving >= $100",
        "human_review_capacity": 20,
        "digital_route": "consent-filtered, approved digital nurture after human/operations review",
        "training_score_years": "FY2022,FY2023", "validation_score_year": "FY2024", "stress_score_year": "FY2025",
        "python_version": platform.python_version(), "pandas_version": pd.__version__, "sklearn_version": sklearn.__version__,
    }]).to_csv(args.output_dir / "run_metadata.csv", index=False)
    print("Validation metrics")
    print(validation_metrics.to_string(index=False))
    print("\nSelected model")
    print(selected.to_string(index=False))
    print("\nFY2025 historical demonstration queue")
    print(f"Households: {len(queue)}; human-review route: {(queue['recommended_route'] == 'human_review').sum()}")


if __name__ == "__main__":
    main()
