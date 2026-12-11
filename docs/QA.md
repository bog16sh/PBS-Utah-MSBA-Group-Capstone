# Sponsor publication checks

Checks performed for the separate group handoff:

- 19 core model/evaluation tests passed using generated fixtures.
- 68 household/workspace/analytics tests passed using isolated local fixtures.
- Both frontend verification scripts passed.
- Both group notebooks validate as notebook format; all 39 code cells retain original execution counts and have syntactically valid Python. Saved outputs contain no execution errors.
- Published notebook/report tables were checked for record-level identifiers. The modeling report's household preview was omitted. Ten EDA charts and two modeling charts remain embedded in the notebooks.
- The final PDF has 15 pages and matches the team's chosen SHA-256 hash. It contains no record-style synthetic donor IDs. Reference documents contain no embedded spreadsheet/dataset objects.
- The publication checker found no publishable dataset files, databases or broken local Markdown links. Inputs and generated output directories are ignored.
- Launching the dashboard without locally generated inputs produces a clear setup message rather than fabricating a roster or downloading bundled records.

The full analysis was not refitted for publication. The saved report outputs were inherited from the existing group work, with publication edits recorded in [provenance](HANDOFF_PROVENANCE.json). A fresh clone intentionally cannot reproduce the results or display donor records until the separately supplied tables are available. Real PBS data, production deployment, unattended schedules and real-world outreach effects have not been validated by these checks.
