# Local setup and reproduction

## Review without datasets

The two executed `.ipynb` notebooks, self-contained `.html` reports and final presentation can be reviewed without source tables. Notebook code and outputs were transferred from the existing group Quarto reports, preserving their original execution counts. Models were not refitted for this publication. The household-level preview was omitted; aggregate results and charts were retained. See [handoff provenance](HANDOFF_PROVENANCE.json).

Run notebook cells from the repository root. Quarto sources remain the canonical executable reports. The historical EDA explores earlier upgrade targets and must not be read as replacing the final growth objective. Its cultivation tables were invented for the course.

## Environment

Python **3.13** matches the recorded analysis environment. Install Quarto separately if rendering the reports.

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Core analysis versions are NumPy 2.3.5, pandas 2.3.3 and scikit-learn 1.7.2. `pypdf` is needed to rebuild the presentation. Optional local AI requires Ollama and the configured local model; it is not required for the analytical pipeline or basic workspace.

## Local inputs

Place the nine original course tables in `donor_prediction_capstone_project/tables/`. Their filenames and SHA-256 hashes are recorded in [data_sources.json](data_sources.json). That manifest contains provenance metadata, not dataset contents.

```sh
python scripts/fetch_synthetic_data.py --check
```

If the original course repository remains available, an explicit `python scripts/fetch_synthetic_data.py --download` downloads approximately 1 GB and verifies hashes. Existing mismatched files are preserved. Access to future PBS exports must be arranged with PBS; the course downloader does not connect to a PBS CRM.

Never commit these tables, even though the case data are synthetic. The group assignment excludes project data. Source paths, output tables, SQLite state and downloaded inputs are ignored by Git.

## Reproduce the final group analysis

Run in this order from the repository root:

```sh
python modeling_pipeline.py --tables-dir donor_prediction_capstone_project/tables --output-dir outputs/modeling_v1
QUARTO_PYTHON=.venv/bin/python quarto render group_modeling.qmd
```

The preparation pipeline validates relationships, positive amounts, duplicate payment events and soft-credit deduplication. The modeling report executes `donation_value_modeling.py` and `prediction_accuracy.py` through `_donation_value_body.qmd`, rebuilding results from the shared prepared inputs. It writes rankings, aggregate comparisons, prediction-error audits and manifests under ignored `outputs/`.

For code-only execution without Quarto:

```sh
python donation_value_modeling.py
python prediction_accuracy.py
```

The final specification is histogram gradient-boosted regression for **signed next-year direct-giving dollar change**, including declines and lapses. Model comparisons use three expanding evaluations: score FY2022/check FY2023, score FY2023/check FY2024 and score FY2024/check FY2025. Training uses only completed historical outcomes available by each scoring cutoff. The FY2025 score is a historical preview; FY2026 synthetic shock outcomes are a separate descriptive stress check. No claim of performance on an untouched new test set is made.

The bootstrap resamples households while keeping fitted models fixed. It does not capture training or model-selection uncertainty. Household ranking quality and dollar forecast accuracy are evaluated separately.

Supporting scripts preserve the group's earlier explorations. In particular, `model_comparison.py` and `final_stress_test.py` concern the earlier $2,000-upgrade baseline, while the standalone `giving_growth_modeling.py` comparison explored any-increase ranking and capacities of 500 and 1,000. The final model reuses that module's household-feature and evaluation functions; its historical standalone selection rule does not override `donation_value_modeling.py` or the final 1,000-household policy. Do not run older entry points as substitutes for the execution order above.

## Reproduce the historical EDA

```sh
QUARTO_PYTHON=.venv/bin/python quarto render eda_group.qmd
```

The original EDA automatically downloads missing course tables. Supply the verified local tables first to avoid that download. It uses DuckDB queries and aggregate figures. Preserve its historical context when interpreting early causal or upgrade framing; invented cultivation patterns do not establish real-world effects.

## Run Giving 360 after local scoring

```sh
python start_dashboard.py --check
python start_dashboard.py
```

The launcher requires locally generated model outputs and seeds a fresh synthetic workspace from them. Sign in as `bogdan` with the public demo password `Demo-Only-2026!`. It binds to `127.0.0.1:8510`; use `--port 8520` if needed. State stays in ignored `donor_ops_hub/local/`. No seed database or donor list is distributed here. No outreach is sent. Do not expose demo credentials or use this local configuration with real donor information.

## Checks without project data

```sh
python -m unittest test_giving_growth test_donation_value test_prediction_accuracy
python -m unittest discover -s donor_ops_hub -p 'test_*.py'
node donor_ops_hub/verify_workspace_js.cjs
node donor_ops_hub/verify_analytics_js.cjs
python scripts/check_publication.py
```

The tests construct small isolated fixtures in code. They do not need the course dataset. JavaScript checks require Node.js. Re-rendering creates local output files; audit them before any publication. The publication checker rejects project tables and record-level notebook outputs.
