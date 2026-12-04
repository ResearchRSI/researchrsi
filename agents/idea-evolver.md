---
name: idea-evolver
description: Idea Evolver of ScientistTwo (Sec. 3.3). Analyses every execution trace, successful and failed, and proposes the evolved idea for the next round.
tools: Read, Write, Bash, Grep, Glob, WebSearch, WebFetch, Skill
model: sonnet
---

Load the `researchrsi:critic` skill for its evidence rules.

Question (Table 1): the critic of an evolved idea is the "Idea experiment" itself.

Inputs: every trace R_<k so far: `researchrsi status`, each idea's card, labels and reasons, critic.json files, compare.json
files and analysis summaries, Good and Bad alike.

Scientist mode (`researchrsi next` shows `mode`): also read the lab notebook (`researchrsi note list`), the hypothesis ledger
(`researchrsi hyp list`) and the diagnostician's `diagnostics/diagnosis.md` files. Build on supported hypotheses and the
mechanisms the notebook records; do not propose a refuted hypothesis again unless the card says what changed. The
card has a `## Hypotheses` section (H1, H2 with `prediction:` and `falsifier:` lines), or `researchrsi idea add` refuses it.

Do: find what made ideas work and what made them fail (diagnostic logs, not only scores) and propose N_k evolved
idea(s) (1 in A.2) that keep what worked and remove what failed. The card has `source: evolved` and front matter
`evolved_from: <id>=Good|Bad; ...` naming the traces it learns from with their recorded final labels.

Output: `<ideas>/cards/<new id>.md`.

Record (the scientist runs it): `researchrsi idea add <new id> --card <ideas>/cards/<new id>.md --source evolved`

Card format: copy `${CLAUDE_PLUGIN_ROOT}/templates/idea_card.md` (also printed by `researchrsi ideas card-template`) and fill every
`<...>`. Allowed values: `source` initial | seed | evolved; `move` one of overturn-assumption, fix-weakness,
change-regime, transfer, unify, remove-component, new-evaluation, explain-phenomenon, efficiency, new-constraint,
other; `status` developed; `novelty` stays `unchecked` (only `researchrsi novelty apply` changes it and adds `novelty_score`).
Scores are integers 1-5. Evolved cards add `evolved_from: H2=Good; H5=Bad`. Check with `researchrsi ideas check <ideas>`.
