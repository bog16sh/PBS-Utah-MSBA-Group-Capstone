"""Donor Operations Hub UI. Run with: streamlit run donor_ops_hub/app.py"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st


ROOT = Path(__file__).parents[1]
RUNS_DIR = ROOT / "runtime" / "runs"
RUNS_DIR.mkdir(parents=True, exist_ok=True)

st.set_page_config(page_title="Donor Operations Hub", page_icon="◈", layout="wide")


def run_directories() -> list[Path]:
    return sorted([p for p in RUNS_DIR.iterdir() if p.is_dir() and (p / "run_manifest.json").exists()], reverse=True)


def load_run(run_dir: Path) -> tuple[dict, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    manifest = json.loads((run_dir / "run_manifest.json").read_text())
    contacts = pd.read_csv(run_dir / "major_upgrade_contact_list.csv", dtype={"constituent_id": "string", "household_id": "string"})
    growth = pd.read_csv(run_dir / "growth_review_list.csv", dtype={"constituent_id": "string", "household_id": "string"})
    audit = pd.read_csv(run_dir / "data_quality_audit_summary.csv")
    return manifest, contacts, growth, audit


def refresh_from_upload(upload, capacity: int) -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        tmp.write(upload.getbuffer())
        bundle = Path(tmp.name)
    command = [sys.executable, str(Path(__file__).with_name("weekly_refresh.py")), "--zip", str(bundle), "--runs-dir", str(RUNS_DIR), "--capacity", str(capacity)]
    result = subprocess.run(command, capture_output=True, text=True)
    bundle.unlink(missing_ok=True)
    return result.returncode == 0, result.stdout if result.returncode == 0 else result.stderr


st.title("Donor Operations Hub")
st.caption("Weekly CSV ingestion, household-aware review queues, and auditable contact-list operations")
st.info("Synthetic-model coefficients are never transferred to PBS. This MVP uses a transparent current-giving baseline until PBS validates richer models on real historical outcomes.")

with st.sidebar:
    st.header("Weekly refresh")
    capacity = st.number_input("Major-upgrade list capacity", min_value=1, max_value=5000, value=1000, step=25)
    upload = st.file_uploader("CRM CSV bundle (.zip)", type=["zip"])
    if st.button("Run weekly refresh", type="primary", disabled=upload is None):
        with st.spinner("Validating CSVs, building features, and generating queues..."):
            ok, message = refresh_from_upload(upload, capacity)
        if ok:
            st.success("Refresh completed. A new audited run is available below.")
            st.rerun()
        st.error(message)
    st.divider()
    st.caption("Expected files: constituents, payments, soft credits, campaign codes, campaign members, passport viewing, and legacy payments. See the Data contract tab.")

runs = run_directories()
if not runs:
    st.warning("No completed refresh exists yet. Upload a canonical CSV ZIP in the sidebar to create the first run.")
    st.stop()

selected = st.selectbox("Completed refresh", runs, format_func=lambda p: p.name)
manifest, contacts, growth, audit = load_run(selected)
overview, major_list, growth_list, quality, contract = st.tabs(["Overview", "Major-upgrade list", "Growth queue", "Data quality", "Data contract"])

with overview:
    a, b, c, d = st.columns(4)
    a.metric("Score fiscal year", manifest["score_fy"])
    b.metric("Major-review households", manifest["major_upgrade_households"])
    c.metric("Reactivation overlays", manifest["reactivation_overlays"])
    d.metric("Growth-review households", manifest["growth_review_households"])
    st.subheader("Current major-upgrade review mix")
    mix = contacts["queue_type"].value_counts().rename_axis("queue_type").reset_index(name="households")
    st.plotly_chart(px.bar(mix, x="queue_type", y="households", color="queue_type", text="households", color_discrete_sequence=["#12355B", "#D97706"]), use_container_width=True)
    st.subheader("Run record")
    st.json(manifest)

with major_list:
    st.subheader("Major-upgrade review list")
    choice = st.radio("Show", ["All households", "Reactivation overlays", "Major-upgrade review"], horizontal=True)
    shown = contacts if choice == "All households" else contacts.loc[contacts["queue_type"].eq("reactivation_overlay" if choice == "Reactivation overlays" else "major_upgrade_review")]
    st.dataframe(shown, use_container_width=True, hide_index=True)
    st.download_button("Download major-upgrade contact list", contacts.to_csv(index=False).encode(), "major_upgrade_contact_list.csv", "text/csv")

with growth_list:
    st.subheader("Growth-review queue")
    st.dataframe(growth, use_container_width=True, hide_index=True)
    st.download_button("Download growth-review list", growth.to_csv(index=False).encode(), "growth_review_list.csv", "text/csv")

with quality:
    st.subheader("Source-data checks from this refresh")
    st.dataframe(audit, use_container_width=True, hide_index=True)

with contract:
    st.subheader("CSV bundle contract")
    st.markdown("Upload one ZIP file containing the canonical CSV exports below. The refresh rejects a bundle that lacks any required file.")
    st.code("\n".join(sorted([
        "constituents_w_memberships.csv", "unite_payments.csv", "soft_credits.csv",
        "campaign_codes.csv", "campaign_members.csv", "passport_viewing.csv",
        "team_approach_legacy_payments.csv",
    ])), language="text")
    st.markdown("Before production use, PBS should add a data dictionary, secure storage, user authentication, consent/opt-out fields, and a documented review/export process.")
