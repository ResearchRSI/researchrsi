# Task card: @@SLUG@@

The contract for this session, created @@DATE@@. The scientist (or you) fills it before anything runs, and
`researchrsi check` refuses placeholders in the sections marked (required). Critics label against it, the writer reports
against it, and the auditor's `spec` item checks that it was held.

## Problem (required)
<One paragraph: the task, why it matters, and what "better" means.>

## Data and splits (required)
- Datasets and versions: <names, versions, where they live, license>
- Train and validation: <paths, how they were split, and the unit of the split, such as subject or site>
- Sealed test (held by the evaluator, never read by the agent): <paths, in backticks>
- Subset for fast iteration: <fraction or count, and why it is representative>
- Evaluation script and metric (protected): <paths, in backticks>

## Primary metric and why (required)
- Primary metric: <the one metric that decides "better", and whether higher or lower is better>
- Why: <why this metric matches what the task needs>
- Secondary metrics: <per-group results, calibration, cost; or "none">

## Baseline (required)
- Name and paper: <the strongest standard method on this data, with its code>
- Reported numbers to reproduce: <metric, value, dataset, where in the paper>
- Known limitations: <stated by the authors or shown in their tables>

## Budget (required)
- Compute: <CPU or GPU type and count>; budget in hours: @@BUDGET@@ (config.json)
- Wall-clock limit: <hours or days>

## Risks (required)
- Leakage: <how test information could reach training or selection: duplicates across splits, shared subjects, preprocessing fit on all data, metadata that encodes the label>
- Reward hacking: <test-set selection, metric gaming, a weakened baseline, tricks hidden in the code; what the critic looks for>

## Venue
- Venue or output: <conference, journal, or internal report>
