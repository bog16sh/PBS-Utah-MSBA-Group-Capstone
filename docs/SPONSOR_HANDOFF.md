# Sponsor handoff

## What is delivered

The group business statement, historical EDA, final modeling report, chosen 15-slide PDF, figures, preparation/modeling code, automated tests and Giving 360 application source are included. The notebooks retain aggregate saved outputs so PBS can review the work without installing software or obtaining the course data.

The final list is a **1,000-household growth ranking**. Former-major and recurring-gift history are context tags. Staff contact permission, preferences, opt-outs, cooldowns and holdout checks remain separate from the model's ranking.

The historical group EDA preserves earlier tier-upgrade questions, including a $2,000 target. The sponsor's $1,200 question, dollar growth and larger future gifts are different objectives. They should not be described as equivalent or assumed to select the same households. The handoff does not claim that a new dedicated $1,200 model comparison has been completed.

## Decisions for PBS before a real pilot

1. Choose the decision goal: reaching a threshold, growing giving or retaining larger gifts. Confirm the accounting basis, including donor-advised-fund and soft-credit treatment.
2. Confirm review capacity and the eligible donor universe. The model's existing cohort is based on active $1–$1,199 person-year records; summing linked people can put a household above that range. It is not the entire PBS donor file.
3. Validate person/household links, payment deduplication and score-date-safe feature definitions on PBS-held exports. Household matching uses available spouse links and may miss other relationships.
4. Validate staff access, communication preferences, consent, opt-outs and exclusion rules in PBS's workflow. Demo permissions and account assignments are illustrative, not evidence of real contact authorization.
5. Assign a technical owner for secure hosting, backups, import review, audit retention and maintenance. The current application is a local prototype with manual job entry points; weekly production scheduling, live CRM integration and shared hosting remain future implementation work.

## Measure whether outreach helps

Freeze an eligible household roster and randomly assign households to outreach and holdout groups before contact. Use the same outcome window and giving definition for both groups. Analyze by original assigned group, including households that were never successfully reached. Choose holdout size and experiment duration using PBS's actual population and detectable-effect requirements.

Log the household, linked person approached, assigned group, staff owner, contact date, channel, outcome and relevant follow-up. Log donations separately from contact activity. This links the workspace's operational record to a valid evaluation and supports later research without treating an observational contacted-versus-uncontacted comparison as causal.

No incremental donation or revenue claim is established by the existing synthetic ranking results. Do not report model scores as precise probabilities or guaranteed gift amounts.

## Update schedule proposed for a future rollout

| Cadence | Proposed responsibility |
|---|---|
| Weekly | Import gifts and activity; apply opt-outs, preferences and cooldowns; flag major changes |
| Monthly | Refresh rankings while keeping assignments and the working list stable unless a major event warrants review |
| Annually | Revisit/retrain models after new fiscal-year outcomes are complete; review drift and performance |

The source contains manual workflow components, not an unattended production deployment. Optional local AI can support household-history summaries without an external inference service when Ollama is configured locally; staff must verify generated text against the record.
