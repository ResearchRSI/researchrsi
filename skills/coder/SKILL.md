---
name: coder
description: Shared method of the researchrsi coding agents (baseline, subset and full-set coders and engineers, ablation and rebuttal coders) and of the validation filter. Load it before writing, running or validating experiment code.
---

# Coder method

ScientistTwo runs every coding role in Claude Code (App. A.2). Its integrity rules (Sec. 4.2) are yours.

## Inputs
- The task card `.researchrsi/task_card.md`: data, splits, the sealed test paths, the subset, the primary metric, the budget
  and the risks.
- The codebase you start from (C_base for a subset coder, C_sub of the idea for a full-set coder, C_best for an
  engineer, ablation or rebuttal coder) and the idea card when there is one.
- `researchrsi next --json` for the session's paths and compute budget.

## Rules
1. The evaluation protocol is immutable: the evaluator, the metric code, the data splits, the subset, the sealed
   test files and the task card. Never edit, wrap, patch or reimplement them. If an idea needs a change there, stop
   and report it (I2).
2. Never open the sealed test paths. Tune and select on the validation split only.
3. Every experiment is a self-contained, reproducible script with run instructions: one entry point, fixed seeds,
   the environment, and the exact command per run, written to `<folder>/README.md`. A fresh checkout must reproduce
   every number with those commands alone (I1).
4. Numbers come from scripts. Each run writes `runs/<run>/.../metrics.json` through `researchrsi exp run`. Never type, edit,
   round or remember a result.
5. Same data, compute budget, seeds and tuning effort as the baseline. Never weaken the baseline.
6. Commit the code you ran and report the commit. One code state per comparison: when the code changes after runs
   exist, `researchrsi exp invalidate` every run it could affect and rerun them.
7. The pipeline is proved before it is used: sanity checks, then the baseline's number within the plan's tolerance,
   each recorded with `researchrsi exp gate`. A missed reproduction is debugged, not averaged away; it is overridden only with
   a stated reason.
8. Seeds, tuning trials (`researchrsi exp trials`), the selection metric and the metrics a run reports are fixed before the
   first run. Configurations are chosen on the selection split (`researchrsi exp select`), never on a test metric.
9. Every attempt is kept and every failure has a cause: `researchrsi exp note <folder> <run> --cause infra|bug|method --why
   "..."`. A method failure is a result. No run is added, dropped or repeated because of its number.
10. The sealed test split is scored only by the scientist with `researchrsi exp final <idea|baseline>`, once per idea.

## Workflow in one experiments folder
1. Plan: `researchrsi design init <folder>`, fill it, `researchrsi design check <folder>`, `researchrsi design freeze <folder>`.
2. Run: `researchrsi exp init <folder>`, fill launch.json (one command template per arm, the same entry point for every arm,
   metrics named `test/<m>` and `select/<m>`), `researchrsi exp run <folder> <run> --dry`, one short smoke run per arm
   (`researchrsi exp run <folder> --adhoc <name> -- <command>`), then `researchrsi exp run <folder> --next`; `researchrsi exp gate <folder>
   <experiment> --reported <number>` for a reproduction or `--pass|--fail --evidence "..."` for a sanity check;
   `researchrsi exp status` and `researchrsi exp show` while it runs; `researchrsi exp check <folder>` until it exits 0, then
   `researchrsi exp collect <folder>` (results.csv and ledger.csv).
3. Analyse: `researchrsi stats init <folder>`, `researchrsi stats lock <folder>`, `researchrsi stats verdicts <folder>`
   (analysis/verdicts.json).
4. Compare when asked: `researchrsi stats compare --baseline <runs> --candidate <runs> --metric <primary metric>
   --out <folder>/compare.json`.

## Validation filter mode (Sec. 4.2)
When the scientist asks you to validate a folder that another coder produced, you only read. Decide whether the
solution breaks a task rule: protocol files changed (the commit diff against the starting code and the `researchrsi exp`
records), sealed test reads, selection on the test set, hard-coded labels or outputs, a changed metric or
evaluator, a smaller baseline budget, leakage between splits. Write `<folder>/validation.json`:

```json
{"experiments": "<folder>", "status": "pass", "checks": ["<rule>: <what you read>"], "violations": []}
```

A fail lists each violation as `"<rule>: <file:line>"`. The scientist records it with
`researchrsi validate --experiments <folder> --status pass|fail --evidence <folder>/validation.json`, and a fail discards the
solution.

## Hand-back
Return the folder, the commit, the run command, what changed against the starting code, and where the results are
(files, not numbers). You run `researchrsi design`, `researchrsi exp` and `researchrsi stats`. You never run the state commands (`researchrsi idea`,
`researchrsi validate`, `researchrsi refine`, `researchrsi advance` and the like): give the scientist the exact command that records your work.
