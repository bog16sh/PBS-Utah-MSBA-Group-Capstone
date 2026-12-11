# Final team presentation

Use [pres_pbs_utah.pdf](visuals/pres_pbs_utah.pdf), the team's chosen 15-slide presentation. It is retained byte for byte; its expected hash is in [final_presentation.json](final_presentation.json).

PNG and SVG exhibits are in [visuals/pbs_utah](visuals/pbs_utah/). The titles state each exhibit's main finding. The deck and visualizations were created by Bogdan Shalimov and reviewed/approved by the team. Synthetic results are descriptive, not expected outreach revenue.

The PDF reflects the actual presentation used by the team. It has not been replaced with a new deck for this handoff. Sponsor-facing interpretation and rollout caveats are in the [main README](../README.md) and [handoff guide](../docs/SPONSOR_HANDOFF.md).

After generating local analysis outputs, `python Presentation/build_pbs_pdf.py --output /tmp/pbs_preview.pdf` rebuilds a separate preview without replacing the chosen PDF. Build dependencies are in the root requirements. The builder generates local intermediate manifests; these are not source datasets.

## Three-minute product walkthrough

1. **0:00–0:40:** Start signed in and open the household list. Explain that the ranking sets review order and household links prevent duplicate plans.
2. **0:40–1:30:** Open one household. Show rank, giving history, linked people and the explanation of priority. Historical values are not guaranteed future gifts.
3. **1:30–2:10:** Show the contact check and owner. Explain that a high rank does not override restrictions or a holdout assignment.
4. **2:10–3:00:** Log a clearly simulated outcome. Show the time and owner in activity history, then explain how this record supports the proposed household experiment.

No real contact is sent. If showing local AI, summarize that household's history briefly and verify the text against the record; keep the demonstration within the time limit.
