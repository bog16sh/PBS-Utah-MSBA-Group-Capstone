# Data publication policy

This group repository follows the assignment's **no project data on GitHub** requirement, including synthetic project data.

Included: source code, group notebooks with aggregate saved findings, aggregate charts, the final PDF, business/research documents and configuration/provenance metadata.

Excluded: source CSV exports, prepared feature panels, household/person rankings, payment histories, contact records, model-row predictions, operational databases, seed/demo databases, packaged datasets, staff notes, experiment assignments and local credentials. No data-bearing ZIP release is included. Individual notebooks belong to the separate individual portfolio.

`.gitignore` excludes source and generated data locations and common dataset/database formats. `scripts/check_publication.py` checks publishable files, embedded notebook tables, links and the chosen PDF hash. These controls reduce accidental publication; a human must still review any future notebook, document or image for sensitive content.

The course data and cultivation tables were synthetic; none of the findings describe actual PBS donors. A real deployment requires PBS-controlled storage, verified access and contact preferences. Optional local AI is intended to keep processing on the host computer when configured with a local model. It is not a security certification or approval for production donor data.
