# PBS Utah Donor Prospect Analytics

**MSBA capstone · Group sponsor handoff**

**Team:** Bogdan Shalimov, Chance Hansen, Anna Reimers and Matthew Lebrecht.

PBS Utah's project brief describes an approximately **$2 million annual funding gap**. Our team investigated how donor history could help fundraisers decide which households to review first, then delivered a reproducible ranking and **Giving 360**, a household outreach workspace.

**All case data and outcomes are synthetic. No project datasets, donor lists or operational databases are included in this repository.** Published notebooks and slides retain aggregate findings and figures.

## Start here

| Deliverable | Sponsor review | Reproducible source |
|---|---|---|
| Business problem statement | [Readable summary](docs/BUSINESS_PROBLEM_STATEMENT.md) | [Original submitted document](docs/reference/PBS_Utah_Business_Problem_Statement_1.docx) |
| Group EDA | [Notebook with saved results](eda_group.ipynb) | [Quarto notebook](eda_group.qmd) |
| Group modeling | [Notebook with saved results](group_modeling.ipynb) | [Quarto notebook](group_modeling.qmd) |
| Final presentation | [15-slide PDF](Presentation/visuals/pres_pbs_utah.pdf) | [Figures and build scripts](Presentation/README.md) |
| Giving 360 | [Product overview](donor_ops_hub/README.md) | [Application source](donor_ops_hub/) |

Download and open the self-contained [EDA report](eda_group.html) or [modeling report](group_modeling.html) for browser viewing; GitHub displays HTML source rather than the rendered page.

## What the group found

The final approach ranks **1,000 unique households by predicted next-year direct-giving dollar growth**, using score-date-safe historical features and gradient-boosted regression trees. Linked people share one household plan. The number 1,000 is a working review-capacity assumption, not a proven economic optimum.

Across three historical evaluations, separately selected lists averaged **+$34.3k in observed direct-giving change**, about **$34 per selected household**. On those same lists, recognized giving fell about **$14.0k**. Direct giving counts payments attributed directly to the donor; recognized giving also counts deduplicated soft credits, such as recognition for a donor-advised-fund gift. A change in payment route can therefore resemble growth without increasing total donor support.

PBS originally asked about donors likely to reach **$1,200**. Our later dollar-growth objective answers a different question: growing a smaller gift, maintaining a large gift and reaching a threshold favor different households. PBS should choose the objective and accounting definition before using a list. The historical EDA preserves our earlier tier-upgrade work; the final modeling report documents the implemented growth ranking.

These results **do not establish additional revenue caused by outreach or predict a guaranteed return**. The years were previously examined, the data contain limited donor context, and bootstrap intervals hold fitted models fixed. Individual dollar estimates also remain uncertain: the selected-list model's mean absolute error was about $51, versus $44 for a no-change forecast. This is a prioritization prototype, not a precise donation forecast.

## Business value and recommended next step

Giving 360 brings household history, linked people, ownership, contact restrictions and logged outcomes into one workspace. Its practical value is consistent review, fewer duplicate approaches and a usable record of staff activity. Contact permission remains separate from ranking.

**Recommended next step:** agree on the ranking goal, validate household links and giving definitions on PBS-held exports, then pilot the workspace with a randomized household holdout. Log every contact and compare outcomes over the same period before claiming an outreach effect. The proposed operating schedule is weekly activity updates, monthly ranking refreshes and annual model review; unattended production integration is future work.

## Reuse the work

- [Local setup and reproduction](docs/REPRODUCIBILITY.md): dependencies, required local tables, execution order and checks.
- [Sponsor handoff and limitations](docs/SPONSOR_HANDOFF.md): what is ready, what needs validation and how to measure a pilot.
- [Data policy](docs/DATA_POLICY.md): datasets and generated records remain outside Git, including synthetic records.
- [Team contributions](docs/CONTRIBUTIONS.md): shared analysis and individual implementation responsibilities.

This repository is the **group deliverable**. The [separate combined project and individual portfolio](https://github.com/bog16sh/PBS-Utah-Donor-Prediction-MSBA-Capstone) remains available for individual coursework. OpenAI Codex assisted with code, debugging and documentation.
