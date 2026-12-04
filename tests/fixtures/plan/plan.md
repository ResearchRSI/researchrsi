---
title: fixture
mode: incremental
depth: quick
card: 
budget_gpu_hours: 2
alpha: 0.05
power: 0.8
status: draft
---

# Experiment plan: fixture

## Question
Does the gate (A1) beat the baseline (A2) on the toy task? A fixture for the tests of researchrsi exp; the numbers are synthetic.

## Comparison protocol
- Tuning: lr and wd, 4 random trials per arm and dataset, the same space for A1 and A2, search seed 0.
- Selection: the val split, metric select/acc; never the test split.
- Reported numbers: none.
- Stopping: fixed length for every arm.
- Test set: evaluated once per final run.

## Analysis plan
- Per claim: difference of means over seeds with a t interval; unit seeds. C1 is one test per dataset row.
- Multiple comparisons: one main claim.
- Aggregation: mean and std over seeds.
- Tables and figures: T1: E3; T2: E4.
- Always reported: failed runs, tuning budget, compute.

## Deviations
None so far.
