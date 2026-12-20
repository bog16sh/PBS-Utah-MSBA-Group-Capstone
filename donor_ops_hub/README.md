# Giving 360

Giving 360 is the group's household outreach workspace, designed and built by Bogdan Shalimov with AI assistance and reviewed/approved by the team.

Staff can review the prioritized household list, inspect linked people and giving history, coordinate assignments, check contact restrictions, log activities and review operational analytics. Ranking and contact permission are separate. One household shares one plan. Optional Ollama inference runs on the host computer when configured; no external model service is required for the basic workspace.

For local generation, start an up-to-date Ollama installation and run `ollama pull gemma4:12b` once. Set `PBS_AI_MODEL` to use another installed model or `PBS_AI_ENABLED=0` to use computed briefs only.

This handoff contains **application source without donor lists or a seed database**. Reproduce the analysis with separately supplied course tables, then run:

```sh
python start_dashboard.py --check
python start_dashboard.py
```

Run from the repository root after installing the analysis dependencies. The launcher initializes a local synthetic workspace from the regenerated ranking and opens `http://127.0.0.1:8510`. Sign in as `bogdan` with `Demo-Only-2026!`. State is saved in ignored `donor_ops_hub/local/`. The public credentials are for local synthetic demonstration only.

See [reproduction instructions](../docs/REPRODUCIBILITY.md) for inputs, environment and checks, and the [sponsor handoff](../docs/SPONSOR_HANDOFF.md) for rollout decisions and experimental measurement. The application is a prototype: it does not send outreach, connect to a live PBS CRM or run unattended scheduled refreshes. Real-data hosting, authentication and governance require PBS review before deployment.
