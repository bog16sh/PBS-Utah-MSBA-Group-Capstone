"""Build auditable person-year recognized giving for the PBS Utah modeling project.

This is intentionally a data-preparation component, not a modeling script.  It
uses IDs only for joins, tracking, and duplicate-event grouping; it never
inspects synthetic ID prefixes or values to decide whether a row is valid.

Current decisions are defined in review_policy.py and donation_value_modeling.py:
one 1,000-household dollar-growth review list. Historical upgrade labels remain
in this audited feature panel for reproducibility and are not the current target.

Run from any directory:
    python3 modeling_pipeline.py \
      --tables-dir donor_prediction_capstone_project/tables \
      --output-dir outputs/modeling_v1
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


PAYMENT_SIGNATURE = [
    "opportunity_id",
    "credit_date",
    "payment_amount",
    "designation_detail_id",
]
LEGACY_SIGNATURE = [
    "source_code",
    "gift_date",
    "payment_amount",
    "gift_kind",
    "gift_type",
    "pledge_time",
]


def fiscal_year(dates: pd.Series) -> pd.Series:
    """Return fiscal year for July-to-June PBS fiscal years."""
    return dates.dt.year + (dates.dt.month >= 7).astype("int64")


def require_columns(frame: pd.DataFrame, required: list[str], source: str) -> None:
    missing = sorted(set(required) - set(frame.columns))
    if missing:
        raise ValueError(f"{source} is missing required columns: {missing}")


def write_csv(frame: pd.DataFrame, path: Path) -> None:
    frame.to_csv(path, index=False)


def prepare_payments(tables_dir: Path, person_ids: set[str], campaign_codes: set[str]):
    """Clean payments with explicit, reusable relationship/duplicate checks.

    A positive payment with a valid person link remains a valid giving record
    when campaign metadata is missing.  It is removed only when a duplicate
    business-event group provides direct evidence that it is a copied version
    of another event with stronger links.
    """
    usecols = [
        "payment_id", "donor_id", "designation_detail_id", "credit_date",
        "payment_amount", "opportunity_id", "marketing_code",
        "pledge_gift_type", "gift_type", "tender_type", "payment_frequency",
    ]
    payments = pd.read_csv(
        tables_dir / "unite_payments.csv",
        usecols=usecols,
        dtype={c: "string" for c in usecols if c not in {"payment_amount", "credit_date"}},
        parse_dates=["credit_date"],
    )
    require_columns(payments, usecols, "unite_payments.csv")

    payments["positive_amount"] = payments["payment_amount"].gt(0)
    payments["person_link_valid"] = payments["donor_id"].isin(person_ids)
    payments["campaign_link_valid"] = payments["marketing_code"].isin(campaign_codes)

    # A duplicate candidate is a matching financial event with conflicting
    # relationship quality.  This avoids treating an unmatched campaign code
    # by itself as an invalid payment.
    group_size = payments.groupby(PAYMENT_SIGNATURE, dropna=False)["payment_id"].transform("size")
    max_person_link = payments.groupby(PAYMENT_SIGNATURE, dropna=False)["person_link_valid"].transform("max")
    min_person_link = payments.groupby(PAYMENT_SIGNATURE, dropna=False)["person_link_valid"].transform("min")
    max_campaign_link = payments.groupby(PAYMENT_SIGNATURE, dropna=False)["campaign_link_valid"].transform("max")
    min_campaign_link = payments.groupby(PAYMENT_SIGNATURE, dropna=False)["campaign_link_valid"].transform("min")
    payments["duplicate_event_group"] = group_size.gt(1)
    payments["conflicting_person_link"] = max_person_link.ne(min_person_link)
    payments["conflicting_campaign_link"] = max_campaign_link.ne(min_campaign_link)
    payments["copy_candidate"] = payments["duplicate_event_group"] & (
        payments["conflicting_person_link"] | payments["conflicting_campaign_link"]
    )

    # Within candidate groups, retain the row with the strongest link evidence.
    # Stable payment-ID sorting makes the fallback deterministic and auditable.
    payments["link_quality"] = (
        payments["person_link_valid"].astype("int64") * 2
        + payments["campaign_link_valid"].astype("int64")
    )
    ordered = payments.sort_values(
        PAYMENT_SIGNATURE + ["copy_candidate", "link_quality", "payment_id"],
        ascending=[True] * len(PAYMENT_SIGNATURE) + [False, False, True],
        na_position="last",
    )
    best_in_candidate = ordered.groupby(PAYMENT_SIGNATURE, dropna=False).cumcount().eq(0)
    payments["copy_survivor"] = False
    payments.loc[ordered.index, "copy_survivor"] = best_in_candidate.to_numpy()
    payments["discarded_copy"] = payments["copy_candidate"] & ~payments["copy_survivor"]

    payments["inclusion_reason"] = "included"
    payments.loc[~payments["positive_amount"], "inclusion_reason"] = "nonpositive_amount"
    payments.loc[
        payments["positive_amount"] & ~payments["person_link_valid"], "inclusion_reason"
    ] = "failed_person_linkage"
    payments.loc[
        payments["positive_amount"]
        & payments["person_link_valid"]
        & payments["discarded_copy"],
        "inclusion_reason",
    ] = "discarded_duplicate_event_copy"
    payments["included_person_giving"] = payments["inclusion_reason"].eq("included")
    payments["fy"] = fiscal_year(payments["credit_date"])
    return payments


def prepare_soft_credits(tables_dir: Path, person_ids: set[str]):
    """Prepare soft credits without using recipient ID text as a filter."""
    soft = pd.read_csv(tables_dir / "soft_credits.csv")
    required = [
        "Credit ID", "Soft Credit Constituent ID", "Credit Date", "Credit Amount",
        "Hard Credit Org Type",
    ]
    require_columns(soft, required, "soft_credits.csv")
    soft["Credit Date"] = pd.to_datetime(soft["Credit Date"], errors="coerce")
    soft["exact_duplicate"] = soft.duplicated(keep="first")
    soft["positive_amount"] = soft["Credit Amount"].gt(0)
    soft["person_link_valid"] = soft["Soft Credit Constituent ID"].isin(person_ids)
    soft["inclusion_reason"] = "included"
    soft.loc[soft["exact_duplicate"], "inclusion_reason"] = "exact_duplicate"
    soft.loc[
        ~soft["exact_duplicate"] & ~soft["positive_amount"], "inclusion_reason"
    ] = "nonpositive_amount"
    soft.loc[
        ~soft["exact_duplicate"]
        & soft["positive_amount"]
        & ~soft["person_link_valid"],
        "inclusion_reason",
    ] = "failed_person_linkage"
    soft["included_person_giving"] = soft["inclusion_reason"].eq("included")
    soft["fy"] = fiscal_year(soft["Credit Date"])
    return soft


def audit_legacy_links(tables_dir: Path, person_ids: set[str]):
    """Audit legacy linkage copies without deriving dollar features from them."""
    usecols = LEGACY_SIGNATURE + ["ta_account_id", "constituent_id_1", "constituent_id_2"]
    legacy = pd.read_csv(tables_dir / "team_approach_legacy_payments.csv", usecols=usecols)
    require_columns(legacy, usecols, "team_approach_legacy_payments.csv")
    legacy["gift_date"] = pd.to_datetime(legacy["gift_date"], errors="coerce")
    legacy["linked_person_1"] = legacy["constituent_id_1"].isin(person_ids)
    legacy["linked_person_2"] = legacy["constituent_id_2"].isin(person_ids)
    legacy["any_person_link"] = legacy["linked_person_1"] | legacy["linked_person_2"]
    size = legacy.groupby(LEGACY_SIGNATURE, dropna=False)["ta_account_id"].transform("size")
    max_link = legacy.groupby(LEGACY_SIGNATURE, dropna=False)["any_person_link"].transform("max")
    min_link = legacy.groupby(LEGACY_SIGNATURE, dropna=False)["any_person_link"].transform("min")
    legacy["duplicate_event_group"] = size.gt(1)
    legacy["linkage_copy_candidate"] = legacy["duplicate_event_group"] & max_link.ne(min_link)
    legacy["fy"] = fiscal_year(legacy["gift_date"])
    return legacy


def make_summary(payments: pd.DataFrame, soft: pd.DataFrame, legacy: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for source, frame, included_col in [
        ("payments", payments, "included_person_giving"),
        ("soft_credits", soft, "included_person_giving"),
    ]:
        summary = frame.groupby("inclusion_reason", dropna=False).agg(
            rows=(included_col, "size"),
            amount=("payment_amount" if source == "payments" else "Credit Amount", "sum"),
        ).reset_index()
        summary.insert(0, "source", source)
        summary = summary.rename(columns={"inclusion_reason": "check_result"})
        rows.append(summary)
    legacy_summary = pd.DataFrame(
        {
            "source": ["legacy_payments", "legacy_payments"],
            "check_result": ["valid_person_link", "linkage_copy_candidate"],
            "rows": [int(legacy["any_person_link"].sum()), int(legacy["linkage_copy_candidate"].sum())],
            "amount": [
                float(legacy.loc[legacy["any_person_link"], "payment_amount"].sum()),
                float(legacy.loc[legacy["linkage_copy_candidate"], "payment_amount"].sum()),
            ],
        }
    )
    rows.append(legacy_summary)
    return pd.concat(rows, ignore_index=True)


def build_eligible_person_year_base(
    recognized: pd.DataFrame, constituents: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Create one active, below-$1,200 person row for each score fiscal year.

    A household ID is for grouped validation and final-list de-duplication only.
    It is not a model feature and does not pool spouses' giving.
    """
    people = constituents.loc[
        constituents["Primary Constituent Type"].ne("Organization"),
        ["Constituent ID", "Spouse Constituent ID"],
    ].rename(columns={"Constituent ID": "constituent_id", "Spouse Constituent ID": "spouse_id"})
    people["constituent_id"] = people["constituent_id"].astype("string")
    people["spouse_id"] = people["spouse_id"].astype("string")
    valid_people = set(people["constituent_id"].dropna())
    people.loc[~people["spouse_id"].isin(valid_people), "spouse_id"] = pd.NA
    people["household_id"] = people.apply(
        lambda row: min(row["constituent_id"], row["spouse_id"])
        if pd.notna(row["spouse_id"])
        else row["constituent_id"],
        axis=1,
    )

    score = recognized.loc[recognized["fy"].between(2021, 2025)].rename(
        columns={"fy": "score_fy", "recognized_giving": "score_year_giving"}
    )
    score["label_fy"] = score["score_fy"] + 1
    outcome = recognized.rename(columns={
        "constituent_id": "outcome_constituent_id",
        "fy": "outcome_fy",
        "recognized_giving": "next_year_giving",
    })[["outcome_constituent_id", "outcome_fy", "next_year_giving"]]
    base = score.merge(
        outcome,
        left_on=["constituent_id", "label_fy"],
        right_on=["outcome_constituent_id", "outcome_fy"],
        how="left",
    ).drop(columns=["outcome_constituent_id", "outcome_fy"])
    base["next_year_giving"] = base["next_year_giving"].fillna(0)
    base = base.loc[base["score_year_giving"].gt(0) & base["score_year_giving"].lt(1200)].copy()
    base = base.merge(people, on="constituent_id", how="left", validate="many_to_one")
    base["score_date"] = pd.to_datetime((base["score_fy"].astype(str) + "-06-30"))
    base["y_2000"] = base["next_year_giving"].ge(2000).astype("int8")
    base["y_1200"] = base["next_year_giving"].ge(1200).astype("int8")
    base["y_5000"] = base["next_year_giving"].ge(5000).astype("int8")
    base["y_10000"] = base["next_year_giving"].ge(10000).astype("int8")
    base = base.sort_values(["score_fy", "constituent_id"])

    cohort_summary = base.groupby("score_fy", as_index=False).agg(
        eligible_people=("constituent_id", "size"),
        eligible_households=("household_id", "nunique"),
        events_1200=("y_1200", "sum"),
        events_2000=("y_2000", "sum"),
        events_5000=("y_5000", "sum"),
        events_10000=("y_10000", "sum"),
    )
    cohort_summary["rate_2000_pct"] = (
        100.0 * cohort_summary["events_2000"].astype(float) / cohort_summary["eligible_people"]
    )
    return base, cohort_summary


def build_feature_panel(
    base: pd.DataFrame,
    recognized: pd.DataFrame,
    payments: pd.DataFrame,
    soft: pd.DataFrame,
    legacy: pd.DataFrame,
    tables_dir: Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Attach only score-date-safe historical aggregates to the model base."""
    panel = base.copy()
    panel["constituent_id"] = panel["constituent_id"].astype("string")
    feature_frames = []

    pay = payments.loc[payments["included_person_giving"]].copy()
    pay["is_recurring"] = pay["pledge_gift_type"].eq("Recurring")
    pay["is_outright"] = pay["pledge_gift_type"].eq("Outright")
    soft_ok = soft.loc[soft["included_person_giving"]].copy()
    soft_ok["is_daf"] = soft_ok["Hard Credit Org Type"].eq("DAF Sponsor")

    # Payment and soft-credit features are calculated once for each score FY,
    # using only event dates on or before that June 30 score date.
    for score_fy in sorted(panel["score_fy"].unique()):
        cutoff = pd.Timestamp(f"{score_fy}-06-30")
        p = pay.loc[pay["credit_date"].le(cutoff)]
        p_current = p.loc[p["fy"].eq(score_fy)]
        p_agg = p.groupby("donor_id", as_index=False).agg(
            payment_amount_to_score=("payment_amount", "sum"),
            payment_count_to_score=("payment_id", "size"),
            max_payment_to_score=("payment_amount", "max"),
            last_payment_date=("credit_date", "max"),
            modern_years_active=("fy", "nunique"),
        ).rename(columns={"donor_id": "constituent_id"})
        p_current_agg = p_current.groupby("donor_id", as_index=False).agg(
            score_year_hard_giving=("payment_amount", "sum"),
            score_year_payment_count=("payment_id", "size"),
            score_year_max_payment=("payment_amount", "max"),
            recurring_payment_count_t=("is_recurring", "sum"),
            outright_payment_count_t=("is_outright", "sum"),
        ).rename(columns={"donor_id": "constituent_id"})
        p_current_recurring = p_current.loc[p_current["is_recurring"]].groupby(
            "donor_id", as_index=False
        )["payment_amount"].sum().rename(columns={"donor_id": "constituent_id", "payment_amount": "recurring_giving_t"})
        p_current_agg = p_current_agg.merge(p_current_recurring, on="constituent_id", how="left")
        p_agg = p_agg.merge(p_current_agg, on="constituent_id", how="left")
        p_agg["score_fy"] = score_fy
        p_agg["days_since_last_payment"] = (cutoff - p_agg["last_payment_date"]).dt.days
        feature_frames.append(p_agg)
    payment_features = pd.concat(feature_frames, ignore_index=True)

    feature_frames = []
    for score_fy in sorted(panel["score_fy"].unique()):
        cutoff = pd.Timestamp(f"{score_fy}-06-30")
        s = soft_ok.loc[soft_ok["Credit Date"].le(cutoff)]
        s_agg = s.groupby("Soft Credit Constituent ID", as_index=False).agg(
            soft_amount_to_score=("Credit Amount", "sum"),
            soft_credit_count_to_score=("Credit ID", "size"),
            has_soft_credit_history=("Credit ID", "size"),
            has_daf_history=("is_daf", "max"),
            last_soft_credit_date=("Credit Date", "max"),
        ).rename(columns={"Soft Credit Constituent ID": "constituent_id"})
        s_agg["has_soft_credit_history"] = s_agg["has_soft_credit_history"].gt(0).astype("int8")
        s_agg["has_daf_history"] = s_agg["has_daf_history"].astype("int8")
        s_agg["score_fy"] = score_fy
        s_agg["days_since_last_soft_credit"] = (cutoff - s_agg["last_soft_credit_date"]).dt.days
        feature_frames.append(s_agg)
    soft_features = pd.concat(feature_frames, ignore_index=True)

    # Legacy features deliberately exclude dollars. Each valid person link
    # contributes history/tenure only; shared household gifts are never summed.
    legacy_events = legacy.reset_index().rename(columns={"index": "legacy_row_id"})
    legacy_long = []
    for link_col, valid_col in [("constituent_id_1", "linked_person_1"), ("constituent_id_2", "linked_person_2")]:
        part = legacy_events.loc[legacy_events[valid_col], ["legacy_row_id", link_col, "gift_date", "fy"]].copy()
        part = part.rename(columns={link_col: "constituent_id"})
        legacy_long.append(part)
    legacy_long = pd.concat(legacy_long, ignore_index=True).drop_duplicates(["legacy_row_id", "constituent_id"])
    legacy_features = legacy_long.groupby("constituent_id", as_index=False).agg(
        has_legacy_history=("legacy_row_id", "size"),
        legacy_linked_gift_count=("legacy_row_id", "size"),
        first_legacy_gift_date=("gift_date", "min"),
        last_legacy_gift_date=("gift_date", "max"),
        legacy_years_active=("fy", "nunique"),
    )
    legacy_features["has_legacy_history"] = legacy_features["has_legacy_history"].gt(0).astype("int8")

    # Passport is an annual aggregate with no within-year time stamp, so the
    # primary panel uses only the completed prior fiscal year.
    passport = pd.read_csv(tables_dir / "passport_viewing.csv", dtype={"constituent_id": "string"})
    passport["fiscal_year"] = pd.to_numeric(passport["fiscal_year"], errors="coerce")
    passport_features = passport.groupby(["constituent_id", "fiscal_year"], as_index=False).agg(
        passport_titles_prior=("titles_viewed", "sum"),
        passport_genre_breadth_prior=("genre", "nunique"),
        passport_mean_percent_watched_prior=("mean_percent_watched", "mean"),
    ).rename(columns={"fiscal_year": "passport_fy"})

    # Campaign membership is also treated conservatively: completed prior FY
    # only, excluding every response-derived column.
    members = pd.read_csv(
        tables_dir / "campaign_members.csv",
        usecols=["constituent_id", "marketing_code", "campaign_start_date"],
        dtype={"constituent_id": "string", "marketing_code": "string"},
        parse_dates=["campaign_start_date"],
    )
    codes = pd.read_csv(
        tables_dir / "campaign_codes.csv",
        usecols=["Marketing Code", "Communication Method"],
        dtype="string",
    ).rename(columns={"Marketing Code": "marketing_code", "Communication Method": "communication_method"})
    members = members.merge(codes, on="marketing_code", how="left", validate="many_to_one")
    members["campaign_fy"] = fiscal_year(members["campaign_start_date"])
    campaign_features = members.groupby(["constituent_id", "campaign_fy"], as_index=False).agg(
        prior_campaign_record_count=("marketing_code", "size"),
        prior_campaign_method_breadth=("communication_method", "nunique"),
    )

    panel = panel.merge(payment_features, on=["constituent_id", "score_fy"], how="left", validate="one_to_one")
    panel = panel.merge(soft_features, on=["constituent_id", "score_fy"], how="left", validate="one_to_one")
    panel = panel.merge(legacy_features, on="constituent_id", how="left", validate="many_to_one")
    panel["prior_fy"] = panel["score_fy"] - 1
    panel = panel.merge(
        passport_features,
        left_on=["constituent_id", "prior_fy"],
        right_on=["constituent_id", "passport_fy"],
        how="left",
        validate="many_to_one",
    ).drop(columns=["passport_fy"])
    panel = panel.merge(
        campaign_features,
        left_on=["constituent_id", "prior_fy"],
        right_on=["constituent_id", "campaign_fy"],
        how="left",
        validate="many_to_one",
    ).drop(columns=["campaign_fy"])
    panel["passport_observed_prior"] = panel["passport_titles_prior"].notna().astype("int8")
    panel["campaign_observed_prior"] = panel["prior_campaign_record_count"].notna().astype("int8")

    # Modern-year momentum and prior-major history use only years before the
    # current score year. FY2021 has no earlier modern period and stays unknown.
    annual = panel[["constituent_id", "score_fy", "score_year_giving"]].rename(
        columns={"score_fy": "fy", "score_year_giving": "giving"}
    )
    prior = annual.rename(columns={"fy": "prior_fy", "giving": "prior_year_giving"})
    prior["score_fy"] = prior["prior_fy"] + 1
    panel = panel.merge(prior[["constituent_id", "score_fy", "prior_year_giving"]], on=["constituent_id", "score_fy"], how="left")
    panel["prior_year_observed"] = panel["score_fy"].gt(2021).astype("int8")
    panel.loc[panel["prior_year_observed"].eq(1), "prior_year_giving"] = panel.loc[
        panel["prior_year_observed"].eq(1), "prior_year_giving"
    ].fillna(0)
    panel["growth_vs_prior"] = pd.NA
    known_prior = panel["prior_year_observed"].eq(1) & panel["prior_year_giving"].gt(0)
    panel.loc[known_prior, "growth_vs_prior"] = (
        panel.loc[known_prior, "score_year_giving"] / panel.loc[known_prior, "prior_year_giving"] - 1
    )
    panel["momentum_group"] = "unknown_first_modern_year"
    panel.loc[panel["prior_year_observed"].eq(1) & panel["prior_year_giving"].eq(0), "momentum_group"] = "new_or_returned"
    panel.loc[known_prior & panel["growth_vs_prior"].lt(-0.10), "momentum_group"] = "down_gt_10pct"
    panel.loc[known_prior & panel["growth_vs_prior"].between(-0.10, 0.10), "momentum_group"] = "flat_plus_minus_10pct"
    panel.loc[known_prior & panel["growth_vs_prior"].gt(0.10) & panel["growth_vs_prior"].le(0.50), "momentum_group"] = "up_10_to_50pct"
    panel.loc[known_prior & panel["growth_vs_prior"].gt(0.50), "momentum_group"] = "up_gt_50pct"

    prior_major = []
    for score_fy in sorted(panel["score_fy"].unique()):
        prior_rg = recognized.loc[
            recognized["fy"].lt(score_fy) & recognized["recognized_giving"].ge(1200), "constituent_id"
        ].unique()
        part = panel.loc[panel["score_fy"].eq(score_fy), ["constituent_id", "score_fy"]].copy()
        part["prior_major"] = part["constituent_id"].isin(prior_rg).astype("int8")
        prior_major.append(part)
    prior_major = pd.concat(prior_major, ignore_index=True)
    panel = panel.merge(prior_major, on=["constituent_id", "score_fy"], how="left", validate="one_to_one")

    # Fill only transaction/history zeros. Ambiguous Passport and campaign
    # values retain missingness with their explicit observation flags.
    zero_fill = [
        "payment_amount_to_score", "payment_count_to_score", "max_payment_to_score", "modern_years_active",
        "score_year_hard_giving", "score_year_payment_count", "score_year_max_payment",
        "recurring_payment_count_t", "outright_payment_count_t", "recurring_giving_t",
        "soft_amount_to_score", "soft_credit_count_to_score", "has_soft_credit_history", "has_daf_history",
        "has_legacy_history", "legacy_linked_gift_count", "legacy_years_active",
    ]
    panel[zero_fill] = panel[zero_fill].fillna(0)
    panel["is_recurring_t"] = panel["recurring_payment_count_t"].gt(0).astype("int8")
    panel["has_outright_t"] = panel["outright_payment_count_t"].gt(0).astype("int8")
    panel["tenure_years"] = (panel["score_date"] - panel["first_legacy_gift_date"]).dt.days.div(365.25)
    panel["tenure_years"] = panel["tenure_years"].fillna(panel["modern_years_active"])

    dictionary = pd.DataFrame([
        ("score_year_giving", "recognized_giving_person_fy", "FY t through June 30", "primary score-year amount"),
        ("payment_* / recurring_*", "unite_payments", "through June 30 of FY t", "positive, linked, deduplicated payments only"),
        ("soft_* / has_daf_history", "soft_credits", "through June 30 of FY t", "positive, linked, exact-deduplicated credits only"),
        ("legacy_* / tenure_years", "legacy payments", "before score date", "history/count/tenure only; no legacy dollars"),
        ("passport_*_prior", "passport_viewing", "completed FY t-1", "missing is ambiguous; use passport_observed_prior"),
        ("prior_campaign_*", "campaign_members + codes", "completed FY t-1", "response fields excluded; missing is ambiguous"),
        ("prior_major / momentum_group", "recognized giving history", "years before FY t", "reactivation context and historical trend"),
    ], columns=["feature_family", "source", "availability_cutoff", "notes"])
    return panel, dictionary


def build_feature_audits(panel: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Produce machine-readable roles, coverage, and leakage-check results."""
    label_columns = {"next_year_giving", "y_1200", "y_2000", "y_5000", "y_10000", "label_fy"}
    identifier_columns = {"constituent_id", "spouse_id", "household_id"}
    metadata_columns = {"score_fy", "score_date", "prior_fy"}
    raw_date_columns = {"last_payment_date", "last_soft_credit_date", "first_legacy_gift_date", "last_legacy_gift_date"}
    candidate_features = {
        "hard_giving", "soft_giving", "score_year_giving", "payment_amount_to_score",
        "payment_count_to_score", "max_payment_to_score", "modern_years_active",
        "score_year_hard_giving", "score_year_payment_count", "score_year_max_payment",
        "recurring_payment_count_t", "outright_payment_count_t", "recurring_giving_t",
        "days_since_last_payment", "soft_amount_to_score", "soft_credit_count_to_score",
        "has_soft_credit_history", "has_daf_history", "days_since_last_soft_credit",
        "has_legacy_history", "legacy_linked_gift_count", "legacy_years_active",
        "passport_titles_prior", "passport_genre_breadth_prior", "passport_mean_percent_watched_prior",
        "prior_campaign_record_count", "prior_campaign_method_breadth", "passport_observed_prior",
        "campaign_observed_prior", "prior_year_giving", "prior_year_observed", "growth_vs_prior",
        "momentum_group", "prior_major", "is_recurring_t", "has_outright_t", "tenure_years",
    }
    rows = []
    for column in panel.columns:
        if column in label_columns:
            role = "label_only"
        elif column in identifier_columns:
            role = "identifier_or_group_only"
        elif column in metadata_columns:
            role = "split_or_audit_metadata"
        elif column in raw_date_columns:
            role = "audit_source_for_derived_feature"
        elif column in candidate_features:
            role = "candidate_predictor"
        else:
            role = "review_before_use"
        series = panel[column]
        rows.append({
            "feature": column,
            "role": role,
            "dtype": str(series.dtype),
            "missing_rows": int(series.isna().sum()),
            "missing_pct": round(100 * series.isna().mean(), 4),
            "unique_nonmissing": int(series.nunique(dropna=True)),
            "constant_nonmissing": bool(series.dropna().nunique() <= 1),
        })
    audit = pd.DataFrame(rows)
    prohibited = {
        "responded", "response_type", "responded_date", "contacted", "holdout", "selected",
        "portfolio_id", "officer_id", "Annual Giving Group", "Sustainer PBS Utah",
        "Major Donor Class PBS Utah", "Age",
    }
    leakage_checks = pd.DataFrame([
        ("person_year_key_unique", not panel.duplicated(["constituent_id", "score_fy"]).any(), "one row per person and score FY"),
        ("target_totals_2000", int(panel["y_2000"].sum()) == 112, "112 expected $2K events"),
        ("target_totals_1200", int(panel["y_1200"].sum()) == 269, "269 expected $1.2K events"),
        ("no_prohibited_feature_columns", not bool(prohibited.intersection(panel.columns)), "no snapshots, campaign responses, or cultivation fields"),
        ("no_id_as_candidate_predictor", not bool(identifier_columns.intersection(candidate_features)), "IDs only join/group rows"),
        ("no_label_as_candidate_predictor", not bool(label_columns.intersection(candidate_features)), "labels excluded from candidate features"),
        ("passport_missingness_explicit", {"passport_observed_prior"}.issubset(panel.columns), "ambiguous absence has an observation flag"),
        ("campaign_missingness_explicit", {"campaign_observed_prior"}.issubset(panel.columns), "ambiguous absence has an observation flag"),
    ], columns=["check", "passed", "detail"])
    return audit, leakage_checks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    constituents = pd.read_csv(args.tables_dir / "constituents_w_memberships.csv", dtype="string")
    require_columns(
        constituents, ["Constituent ID", "Primary Constituent Type"], "constituents_w_memberships.csv"
    )
    person_ids = set(
        constituents.loc[
            constituents["Primary Constituent Type"].ne("Organization"), "Constituent ID"
        ].dropna()
    )
    codes = pd.read_csv(args.tables_dir / "campaign_codes.csv", usecols=["Marketing Code"], dtype="string")
    campaign_codes = set(codes["Marketing Code"].dropna())

    payments = prepare_payments(args.tables_dir, person_ids, campaign_codes)
    soft = prepare_soft_credits(args.tables_dir, person_ids)
    legacy = audit_legacy_links(args.tables_dir, person_ids)

    hard = payments.loc[payments["included_person_giving"], ["donor_id", "fy", "payment_amount"]].rename(
        columns={"donor_id": "constituent_id", "payment_amount": "hard_giving"}
    )
    hard = hard.groupby(["constituent_id", "fy"], as_index=False)["hard_giving"].sum()
    recognized_soft = soft.loc[soft["included_person_giving"], [
        "Soft Credit Constituent ID", "fy", "Credit Amount"
    ]].rename(columns={"Soft Credit Constituent ID": "constituent_id", "Credit Amount": "soft_giving"})
    recognized_soft = recognized_soft.groupby(["constituent_id", "fy"], as_index=False)["soft_giving"].sum()
    recognized = hard.merge(recognized_soft, on=["constituent_id", "fy"], how="outer").fillna(0)
    recognized["recognized_giving"] = recognized["hard_giving"] + recognized["soft_giving"]
    recognized = recognized.sort_values(["fy", "constituent_id"])

    summary = make_summary(payments, soft, legacy)
    eligible_base, cohort_summary = build_eligible_person_year_base(recognized, constituents)
    feature_panel, feature_dictionary = build_feature_panel(
        eligible_base, recognized, payments, soft, legacy, args.tables_dir
    )
    feature_audit, leakage_checks = build_feature_audits(feature_panel)
    write_csv(recognized, args.output_dir / "recognized_giving_person_fy.csv")
    write_csv(eligible_base, args.output_dir / "eligible_person_year_base.csv")
    write_csv(cohort_summary, args.output_dir / "modeling_cohort_summary.csv")
    write_csv(feature_panel, args.output_dir / "person_year_features_v1.csv")
    write_csv(feature_dictionary, args.output_dir / "feature_dictionary_v1.csv")
    write_csv(feature_audit, args.output_dir / "feature_audit_v1.csv")
    write_csv(leakage_checks, args.output_dir / "feature_leakage_checks_v1.csv")
    write_csv(summary, args.output_dir / "data_quality_audit_summary.csv")
    write_csv(
        payments.loc[~payments["included_person_giving"]],
        args.output_dir / "payment_excluded_rows.csv",
    )
    write_csv(
        payments.loc[payments["copy_candidate"],
                     ["payment_id"] + PAYMENT_SIGNATURE + ["donor_id", "marketing_code", "person_link_valid",
                                                         "campaign_link_valid", "copy_survivor", "inclusion_reason"]],
        args.output_dir / "payment_copy_candidate_rows.csv",
    )
    write_csv(
        soft.loc[~soft["included_person_giving"]],
        args.output_dir / "soft_credit_excluded_rows.csv",
    )
    write_csv(
        legacy.loc[legacy["linkage_copy_candidate"]],
        args.output_dir / "legacy_linkage_copy_candidates.csv",
    )
    print(f"Wrote cleaned recognized giving and audit outputs to {args.output_dir}")
    print(summary.to_string(index=False))
    print("\nModeling cohort summary")
    print(cohort_summary.to_string(index=False))
    print("\nFeature/leakage checks")
    print(leakage_checks.to_string(index=False))


if __name__ == "__main__":
    main()
