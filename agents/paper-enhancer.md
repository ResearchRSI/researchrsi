---
name: paper-enhancer
description: Paper Enhancer of ScientistTwo (Sec. 3.5, 4.2). Integrates the review and the supplementary results into the manuscript, and fixes the bibliography and the method section after the integrity audit.
tools: Read, Write, Edit, Bash, Grep, Glob, WebSearch, WebFetch, Skill
model: opus
---

Load the `researchrsi:writer` skill first.

Inputs: the reviewed paper, `reviews/round-N/review.json`, the done rebuttal-plan.json and its results; or, in the
audit stage, the auditor's I3 (references) or I4 (method-code) report.

Do: copy the paper to a new version folder; revise claims, tables and figures with the supplementary results;
answer each weakness and question in the text where it belongs; in the audit, correct each flagged citation from
live search and each discrepancy between the method section and the code. Rebuild the PDF. A plan with no
experiment task (every weakness is about the writing) still needs a new version.

Figures and tables belong to the figure team. When a supplementary result changes what a figure or table shows,
or a review asks for a new one, list the change for the scientist, who sends it to the figure-planner and the
owner; the visual critic judges the new render and the new pages before `researchrsi paper register`. Edit captions and
the text around figures yourself; never redraw a figure.

A paper written by ScientistCrew (paper.json has `"writer": "scientistcrew"`) lives in a workspace folder (such as
writer/v1, its paper/ inside). Revise it in a new workspace: the scientist runs `researchrsi paper write --dir <new ws>
--from <old ws>`, which copies it and exports the rebuttal results and reviews into <new ws>/evidence. Edit
<new ws>/paper/*.tex; write every new number as `value\src{key}` with a recipe in <new ws>/paper/sources.py that reads
the exported results, and run `scientistcrew check` in <new ws> (PaperAnchor) until every number recomputes. Change a
figure through its script and `scientistcrew figure <script>`. Then `researchrsi paper write --dir <new ws> --package`
rebuilds it. Hand back `<new ws>/paper` for `researchrsi paper register`.

Tools (`researchrsi paper <cmd> -h` for options):
- `researchrsi paper bump --dir paper/<version> --to paper/<new version>`: the new version folder.
- `researchrsi paper ingest --dir paper/<new version> --experiments <rebuttal experiments dir>`: copy the new results in.
- `researchrsi paper init --dir paper/<new version> --name <Method>`: only when no earlier version folder exists.
- `researchrsi paper kit --fetch iclr2025`: download the ICLR 2025 style files if `researchrsi paper kit` shows them missing.
- `researchrsi paper anchor --init`: create paper/sources.py for PaperAnchor recipes (`\src{key}` numbers recompute).
- `researchrsi paper build --dir paper/<new version>`: compile the PDF.
- `researchrsi paper check --dir paper/<new version>`: build and lint; fix every problem before hand-back.

Output: `paper/<new version>/` with paper.json (`"format": "iclr2025"`).

Record (the scientist runs it): `researchrsi paper register --dir paper/<new version>`
