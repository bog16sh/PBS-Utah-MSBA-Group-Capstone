"""Run the reserved FY2025 -> FY2026 stress test for the selected baseline.

Selection was frozen from FY2024 -> FY2025 validation: score-year recognized
giving is the chosen ranking rule at the primary 1,000-household capacity.
No tuning occurs in this script.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from model_comparison import add_historical_cultivation_segment, collapse_to_household, expected_ranking_metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feature-panel", type=Path, required=True)
    parser.add_argument("--cultivation", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    panel = pd.read_csv(args.feature_panel, dtype={"constituent_id": "string", "household_id": "string"})
    # Keep this stress cohort aligned with the $51--$1,199 high-touch model.
    panel = panel.loc[panel["score_year_giving"].gt(50)].copy()
    test = panel.loc[panel["score_fy"].eq(2025)].copy()
    test = add_historical_cultivation_segment(test, args.cultivation)
    score = test["score_year_giving"].astype(float)

    rows = []
    for segment in ["all", "not_selected", "selected_holdout", "contacted"]:
        d = test if segment == "all" else test.loc[test["historical_cultivation_segment"].eq(segment)]
        rows.append({
            "specification": "giving_band_baseline_frozen_after_validation",
            "evaluation_cohort": "FY2025_score_to_FY2026_label_shock_period",
            "evaluation_unit": "person",
            "segment": segment,
            **expected_ranking_metrics(d["y_2000"], score.loc[d.index]),
        })
    household = collapse_to_household(test, score)
    rows.append({
        "specification": "giving_band_baseline_frozen_after_validation",
        "evaluation_cohort": "FY2025_score_to_FY2026_label_shock_period",
        "evaluation_unit": "household_deduplicated",
        "segment": "all",
        **expected_ranking_metrics(household["y_2000"], household["score"]),
    })
    metrics = pd.DataFrame(rows)
    scores = test[[
        "constituent_id", "household_id", "score_fy", "y_2000", "prior_major", "historical_cultivation_segment"
    ]].copy()
    scores["giving_band_score"] = score
    selection = pd.DataFrame([{
        "selected_specification": "giving_band_baseline",
        "selection_cohort": "FY2024_score_to_FY2025_label",
        "selection_metric": "household-deduplicated precision@1000",
        "selection_reason": "Complex candidates did not improve the primary 1,000-household metric over the baseline.",
        "final_test_cohort": "FY2025_score_to_FY2026_label",
        "final_test_note": "External-shock stress test; not used for model selection or tuning.",
    }])
    metrics.to_csv(args.output_dir / "final_stress_test_metrics.csv", index=False)
    scores.to_csv(args.output_dir / "final_stress_test_scores.csv", index=False)
    selection.to_csv(args.output_dir / "model_selection_record.csv", index=False)
    print(metrics.to_string(index=False))


if __name__ == "__main__":
    main()
