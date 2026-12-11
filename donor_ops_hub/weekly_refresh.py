"""CSV-first weekly refresh for the Donor Operations Hub.

The job intentionally starts with the transparent current-giving baseline.
It does not transfer synthetic-data model coefficients to a real CRM.  PBS
must validate any richer model on its own historical outcomes before enabling
it for production contact prioritization.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd


REQUIRED_TABLES = {
    "constituents_w_memberships.csv", "unite_payments.csv", "campaign_codes.csv",
    "soft_credits.csv", "team_approach_legacy_payments.csv", "campaign_members.csv",
    "passport_viewing.csv",
}


def extract_csv_bundle(bundle: Path, destination: Path) -> None:
    """Extract a flat CSV ZIP safely and confirm the documented input contract."""
    with zipfile.ZipFile(bundle) as archive:
        names = {Path(name).name for name in archive.namelist() if not name.endswith("/")}
        missing = sorted(REQUIRED_TABLES - names)
        if missing:
            raise ValueError(f"CSV bundle is missing required files: {', '.join(missing)}")
        for member in archive.infolist():
            target = destination / Path(member.filename).name
            if member.is_dir() or target.name not in REQUIRED_TABLES | {"cultivation.csv", "officer_portfolios.csv"}:
                continue
            with archive.open(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)


def household_queue(panel: pd.DataFrame, capacity: int) -> pd.DataFrame:
    current_year = int(panel["score_fy"].max())
    eligible = panel.loc[
        panel["score_fy"].eq(current_year) & panel["score_year_giving"].between(51, 1199)
    ].copy()
    eligible["review_priority"] = eligible["score_year_giving"].astype(float)
    eligible = eligible.sort_values(
        ["household_id", "review_priority", "constituent_id"], ascending=[True, False, True]
    ).drop_duplicates("household_id")
    eligible = eligible.sort_values(["review_priority", "constituent_id"], ascending=[False, True]).head(capacity).copy()
    eligible.insert(0, "rank", range(1, len(eligible) + 1))
    eligible["queue_type"] = eligible["prior_major"].eq(1).map(
        {True: "reactivation_overlay", False: "major_upgrade_review"}
    )
    eligible["recommendation"] = eligible["queue_type"].map({
        "reactivation_overlay": "Review with a reactivation and stewardship conversation.",
        "major_upgrade_review": "Review for major-upgrade prospect assignment.",
    })
    eligible["score_explanation"] = "Transparent baseline: ranked by current recognized giving."
    columns = [
        "rank", "queue_type", "constituent_id", "spouse_id", "household_id", "score_fy",
        "score_year_giving", "prior_year_giving", "prior_major", "momentum_group",
        "is_recurring_t", "has_soft_credit_history", "tenure_years", "recommendation",
        "score_explanation",
    ]
    return eligible[columns]


def growth_queue(panel: pd.DataFrame) -> pd.DataFrame:
    current_year = int(panel["score_fy"].max())
    tiers = [
        ("small_donor", 1, 50, 20, "$1-$50: digital nurture candidate after consent review"),
        ("mid_growth", 150, 299, 20, "$150-$299: human-review candidate"),
        ("upper_growth", 300, 600, 125, "$300-$600: human-review candidate"),
    ]
    rows = []
    for name, low, high, capacity, route in tiers:
        tier = panel.loc[
            panel["score_fy"].eq(current_year) & panel["score_year_giving"].between(low, high)
        ].sort_values(["household_id", "score_year_giving", "constituent_id"], ascending=[True, False, True])
        tier = tier.drop_duplicates("household_id").sort_values(["score_year_giving", "constituent_id"], ascending=[False, True]).head(capacity).copy()
        tier.insert(0, "rank", range(1, len(tier) + 1))
        tier.insert(1, "tier", name)
        tier["recommended_route"] = route
        rows.append(tier[["rank", "tier", "constituent_id", "household_id", "score_year_giving", "momentum_group", "recommended_route"]])
    return pd.concat(rows, ignore_index=True)


def run_refresh(tables_dir: Path, run_dir: Path, capacity: int) -> dict:
    shared_dir = run_dir / "shared_data"
    subprocess.run(
        [sys.executable, str(Path(__file__).parents[1] / "modeling_pipeline.py"), "--tables-dir", str(tables_dir), "--output-dir", str(shared_dir)],
        check=True,
    )
    panel = pd.read_csv(shared_dir / "person_year_features_v1.csv", dtype={"constituent_id": "string", "spouse_id": "string", "household_id": "string"})
    contacts = household_queue(panel, capacity)
    growth = growth_queue(panel)
    contacts.to_csv(run_dir / "major_upgrade_contact_list.csv", index=False)
    growth.to_csv(run_dir / "growth_review_list.csv", index=False)
    audit = pd.read_csv(shared_dir / "data_quality_audit_summary.csv")
    run = {
        "run_id": run_dir.name,
        "created_at": datetime.now(UTC).isoformat(),
        "score_fy": int(panel["score_fy"].max()),
        "major_upgrade_households": int(len(contacts)),
        "reactivation_overlays": int(contacts["queue_type"].eq("reactivation_overlay").sum()),
        "growth_review_households": int(len(growth)),
        "capacity": capacity,
        "model_status": "transparent_current_giving_baseline",
        "notice": "Validate richer models on real PBS outcomes before production use.",
    }
    (run_dir / "run_manifest.json").write_text(json.dumps(run, indent=2))
    audit.to_csv(run_dir / "data_quality_audit_summary.csv", index=False)
    return run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables-dir", type=Path, help="Directory containing canonical CSV exports")
    parser.add_argument("--zip", type=Path, help="ZIP containing canonical CSV exports")
    parser.add_argument("--runs-dir", type=Path, default=Path("runtime/runs"))
    parser.add_argument("--capacity", type=int, default=1000)
    args = parser.parse_args()
    if bool(args.tables_dir) == bool(args.zip):
        parser.error("Provide exactly one of --tables-dir or --zip.")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = args.runs_dir / timestamp
    run_dir.mkdir(parents=True, exist_ok=False)
    if args.zip:
        tables_dir = run_dir / "input"
        tables_dir.mkdir()
        extract_csv_bundle(args.zip, tables_dir)
    else:
        tables_dir = args.tables_dir
    print(json.dumps(run_refresh(tables_dir, run_dir, args.capacity), indent=2))


if __name__ == "__main__":
    main()
