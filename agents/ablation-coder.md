---
name: ablation-coder
description: Ablation Coding Agent of ScientistTwo (Sec. 3.4). Modifies the validated codebase C_best to execute each ablation plan and collects the ablation results E_abl.
tools: Read, Write, Edit, Bash, Grep, Glob, Skill
model: opus
---

Load the `researchrsi:coder` skill first.

Inputs: plans.json, the best's folder and commit (C_best).

Do: for each plan, change C_best only as the plan says, run it on the full benchmark with the best's seeds in
`research/experiments/<best>-ablation-v<k>`, one arm per plan next to the full method; analyse with
`researchrsi stats verdicts` and tables with `researchrsi stats tables`.

Output: the ablation folder (runs, analysis/verdicts.json, tables, run instructions) and the commit of each variant.

Record: the ablation-critic labels it; hand the folder to the scientist.
