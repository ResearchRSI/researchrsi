<p align="center">
  <a href="https://researchrsi.github.io/researchrsi/"><img src="assets/banner.png" width="100%" alt="ResearchRSI: an autonomous AI scientist that improves its research round by round, under checks it does not grade. Three rounds climb a staircase that stands on independent checks, up to a sealed lab record."></a>
</p>

**ResearchRSI is an autonomous AI scientist that improves its research round by round, under checks it does not
grade.**

<p align="center">
  <img src="assets/researchrsi.gif" width="900" alt="Animation: a terminal follows researchrsi run and the decision log of a real run while a map of the thirteen stages lights up in step. An agent files a protocol question and a person answers it. The meta-review sends the method back once. The end audit fails its rerun check and the run stops: 109 of 119 reruns exact, 0 different, 10 could not start.">
</p>

<p align="center"><sub>One real run (PMSVM, described below), nine days in sixteen seconds. Every log line is from the run; most are left out and long ones are cut.</sub></p>

- Each round debates ideas, tests their hypotheses and refines the best one; a lab notebook carries what the round
  learned into the next round's ideas.
- Every idea states what it predicts, and each hypothesis ends as supported or refuted with the file that settles it.
- The checks sit outside the agents: the test split is sealed when the task is framed and scored only after selection,
  and gains are read from files that scripts wrote.
- A person answers protocol questions; the agents do not rule on their own baseline.
- Before the loop closes, an audit reruns a sample of the runs from clean checkouts and checks the paper against the code.

<p align="center">
  <a href="docs/researchrsi.pdf"><img alt="Paper (PDF)" src="https://img.shields.io/badge/paper-PDF-8E2332"></a>
  <a href="#quickstart"><img alt="Claude Code plugin" src="https://img.shields.io/badge/Claude%20Code-plugin-4E2A84"></a>
  <img alt="36 agents in four teams" src="https://img.shields.io/badge/agents-36%20in%204%20teams-5A3592">
  <a href="https://github.com/ScientistCrew/paperanchor"><img alt="Numbers checked by PaperAnchor" src="https://img.shields.io/badge/numbers-PaperAnchor-9A7A36"></a>
  <a href="https://github.com/ResearchRSI/researchrsi/actions/workflows/tests.yml"><img alt="tests" src="https://github.com/ResearchRSI/researchrsi/actions/workflows/tests.yml/badge.svg"></a>
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-2D4B73">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-3B1D6B"></a>
</p>

<p align="center">
  <a href="https://researchrsi.github.io/researchrsi/">Website</a> ·
  <a href="docs/researchrsi.pdf">Paper</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="#what-a-real-run-looks-like">A real run</a> ·
  <a href="#what-is-enforced-and-how">Integrity</a> ·
  <a href="#citation">Cite</a>
</p>

<p align="center"><sub>Siblings: <a href="https://github.com/ScientistCrew/scientistcrew">ScientistCrew</a> (<a href="https://arxiv.org/abs/2611.39546">arXiv 2611.39546</a>) writes the paper from a finished repository ·
<a href="https://github.com/ScientistCrew/paperanchor">PaperAnchor</a> (<a href="https://arxiv.org/abs/2611.39561">arXiv 2611.39561</a>) recomputes every number</sub></p>

<p align="center"><sub>Topics: AI scientist · agentic science · recursive self-improvement · autonomous research ·
multi-agent systems · LLM agents · research automation · reproducibility · human-in-the-loop · scientific discovery</sub></p>

## Self-improvement that someone else grades

One model asked to "improve this method" tries the first idea that comes to mind and grades its own result. A lab
improves its research in rounds instead. People with different instincts propose ideas, argue about them before
spending compute, state what each idea predicts, run the experiments, and write down why the failures failed. The
next round starts from those notes. ResearchRSI runs that lab as 36 specialist agents in four teams and a scientist
agent that conducts them (the five proposer stances share one agent definition). The lab notebook carries each
round's findings into the next round's ideas, and the idea evolver and the meta-review refine the method from them.
What improves is the research: the agents' instructions and the tool's code stay fixed during a run.

The judging happens outside the agents. A small command-line tool, `researchrsi`, records every hand-off and refuses
a step that the files on disk do not carry. The test split is sealed before any idea runs, gains are read from files
that scripts wrote, and an end audit reruns the work from clean checkouts. Hooks watch the agents in between and, by
default, flag a broken rule right after it happens.

A run returns a new method or an honest negative result, with a paper its own reviewers have scored and the audit has
checked. The loop follows ScientistTwo (arXiv 2609.19644) and adds the parts of a lab it leaves out: a debate
tournament over ideas, hypotheses with predictions, a shared lab notebook, failure diagnosis, and a figure team.

<!-- figures:start -->
<p align="center">
  <img src="assets/fig1.png" width="88%" alt="Figure 1 of the paper: a task card enters a loop of six steps (read the field, argue the ideas, test in code, learn in a lab notebook, select and ablate, write and defend) that repeats in rounds. An audited paper and a dashboard come out, a person answers protocol questions, and a band of five independent checks runs under the whole loop.">
</p>
<p align="center">
  <img src="assets/fig2.png" width="88%" alt="Figure 2 of the paper: the thirteen stages of the loop in four teams, the lab notebook above them, and the integrity layer below.">
</p>
<!-- figures:end -->

## The four teams

| Team | Agents | What they produce |
|---|---|---|
| Read the field | limitation extractor, limitation verifier, novelty checker | the method's verified limitations, the closest prior work for every idea |
| Argue the ideas | proposers (theorist, empiricist, domain expert, contrarian, cross-field), advocate, skeptic, referee, idea generator | idea cards with falsifiable hypotheses, debate transcripts, an Elo ladder that decides what runs first, synthesis ideas from the debates |
| Test the hypotheses | experiment designer, baseline, subset and full-set coders, critics, engineers, analyst, diagnostician, idea evolver, selector, ablation planner, coder and critic, result comparison | reproduced baseline, experiments with paired statistics, each hypothesis marked supported or refuted with its evidence, a lab notebook of what was learned, the best method and its ablations |
| Write and defend | ScientistCrew when installed (else figure planner, diagrammer, plotter, table setter, visual critic, drafter), peer reviewer, rebuttal planner and coder, paper enhancer, meta-reviewer, auditor | a paper built only from the evidence the loop registered, every number recomputed by PaperAnchor, reviewed and revised with new experiments, then audited against the code and the logs |

A scientist agent conducts the whole team. It asks `researchrsi next` what the loop needs, starts the right agents (in
parallel where the work allows), and records their results with `researchrsi`. The coders, engineers, diagnostician,
diagrammer, paper enhancer and visual critic run on Opus; the rest, the scientist included, run on Sonnet.

## How an idea earns its compute

1. **Proposed.** Proposers with different stances write idea cards. Each card states hypotheses: what should
   change, on which metric, in which direction, and what result would prove it wrong.
2. **Argued.** Ideas meet in pairs. An advocate argues for each one, a skeptic attacks both (hidden leakage,
   budget, why it will not beat the baseline), and a referee decides on stated criteria. The referee can merge two
   ideas into a new one. Wins update an Elo rating, and the ladder decides what runs first.
3. **Tested.** The experiment designer turns the hypotheses into planned runs before any code is written. Coders
   run the idea on a subset, then on the full benchmark if the critic calls it Good. The analyst marks every
   hypothesis with the file that settles it.
4. **Learned from.** A diagnostician works out why a failed idea failed. Findings go to the lab notebook, which
   every proposer and the idea evolver read before the next round.

## Watch it work

```bash
researchrsi dash        # live dashboard at http://127.0.0.1:8765
```

<p align="center">
  <img src="assets/dashboard.png" width="100%" alt="The live dashboard of the PMSVM run: stage map, recent agent runs, the ideas with their lineage and verdicts">
</p>

The dashboard shows the stage map, the agents working now and how long each run took, the ideas with their
lineage, the debates and the ladder, every hypothesis with its status, the lab notebook, the experiments with their
gains and intervals, the review scores, the audit, and the paper's figures with their critiques.
`researchrsi dash --once page.html` saves the page as one self-contained file. The screenshots here are from the run
described next.

## What a real run looks like

We gave ResearchRSI a published method, the private multi-class SVM (PMSVM, arXiv 2510.04027), with its official code
and a benchmark of six small datasets at four privacy budgets, and let it run unattended. The run is worth reading
less for its final accuracy than for what the agents caught on the way.

**The agents questioned the baseline before trying to beat it.** In a first run, the diagnostician found that the
official code is not differentially private: the paper's noise is calibrated for feature rows of norm at most 1,
but the code trains on min-max scaled rows whose norm reaches sqrt(d), so the noise is too small by about the row
norm. We corrected the task (the baseline now scales rows to unit norm) and started a second run. There the
limitation verifier, and then the analyst, found a subtler problem: the corrected baseline takes its class list from
the training rows, so on Cornell, where one class has a single training row, it is still not private. The analyst
filed this as a protocol question, and the runner stopped until a person answered it. The answer kept the baseline
as the reference and raised the bar: an idea counts only if it beats both the reference and a certified private
version of it, each with a paired interval above zero.

**Four ideas cleared that bar, and the reviewers still said no.** The four ideas that passed on the full benchmark
hold three distinct methods (one reproduced another's arm), and they share one observation: nonnegative feature
rows point in a common direction, and removing a private estimate of it before scaling rows to unit length makes
the privacy noise cost less accuracy. The writing team wrote a paper on the best of them and its own reviewers rated it
3 of 10. Their rebuttal experiments showed that tuned private gradient descent beat the proposed classifier, so the
meta-review sent the method back. The refined method and the rewritten paper were rated 3 and then 4 of 10.

**The paper shrank to what the evidence supports.** The final paper is a component study, *Centering helps private
linear classifiers, much of it for free*. It says that a tuned prior method is slightly more accurate than its
fixed recipe and that it adds no new method; its finding is that centering is a cheap step to settle, with a free
baseline to beat, before private linear learners are compared.

**The end audit reran the work from clean checkouts.** The auditor reran a stratified sample of 119 of the 3,102
runs behind the paper's results. 109 reproduced their recorded numbers exactly, none gave a different number, and
10 could not start from a clean checkout because their harness read files committed or appended after the run. The
tool counts those 10 as a failed check, so the run ended as stopped rather than done. The protocol check and the
method-code check passed; the reference check raised one false flag on a publication year.

<p align="center">
  <img src="assets/pmsvm_teaser.png" width="100%" alt="Teaser figure of the PMSVM paper: noise on weights against recenter-then-descend, with accuracy bars on development and unused datasets">
</p>

| The PMSVM run | |
|---|---|
| Input | the PMSVM paper and code; 6 datasets; epsilon 1, 2, 4, 8 |
| Sessions | 13 headless sessions, with one wait for a person's answer and two for usage limits |
| Ideas | 8 idea cards, 9 debates in 3 rounds, 4 ideas Good on the full benchmark |
| Experiments | 27 experiment folders, 37.8 of 60 budgeted compute hours |
| Paper | 6 versions, 4 review rounds rated 3, 3, 3 and 4 of 10 |
| End audit | 119 sampled runs rerun: 109 exact, 0 different, 10 could not start |

A smaller run on the CPU toy benchmark (`examples/toy-benchmark`, standardized nearest neighbors on four tabular
datasets) produced ModeMix, a protocol that lets cross-validation choose between a Gaussian mixture and nearest
neighbors for each dataset. Its paper reports that the one confirmatory test missed the planned gain. The run
reached the end of the loop with all four audit checks passing, after we fixed the audit-tool faults it exposed,
and its reviewers rated the final paper 3 of 10.

Both final papers are in [`docs/showcase/`](docs/showcase/):
[the PMSVM component study](docs/showcase/centering-private-linear-classifiers.pdf) and
[ModeMix](docs/showcase/modemix.pdf). They are honest and checkable: every number traces to a recorded run, the
claims shrank when the evidence did, and the runs can be repeated from the repository. They are not yet strong
science, and neither reached its own reviewers' bar.

<p align="center">
  <img src="assets/dashboard_evidence.png" width="100%" alt="Dashboard panels of the PMSVM run: the experiment folders with verdicts and gains, the review scores per round, the meta-review and the four audit checks, and the sealed test scores">
</p>

## How the paper gets written

`researchrsi paper write` hands a finished session to [ScientistCrew](https://github.com/ScientistCrew/scientistcrew).
It exports what the loop registered (the runs behind every label, the sealed test scores, the hypothesis ledger, the
notebook, the idea cards and the code at the selected commit) and writes a brief that says what the paper may claim.
ScientistCrew then writes the paper unattended, one stage at a time, while PaperAnchor recomputes every number at
each edit. We ran this path on the finished PMSVM session.

<p align="center">
  <img src="assets/writing.gif" width="900" alt="Animation: the ScientistCrew log scrolls on the left while the pages of the paper change on the right, through discovery, venue study, literature, story, visuals, writing, checking, review and finish. A badge reports that all 106 tagged numbers recompute.">
</p>

<p align="center"><sub>Thirty-three stages in 86 minutes. The log lines and pages are the real ones, one snapshot per stage.</sub></p>

The result, [*Spend the privacy budget on gradients, not warm starts*](docs/showcase/spend-privacy-budget-on-gradients.pdf),
is an 11-page paper whose 106 printed numbers all recompute from the run records. Reading the code, ScientistCrew
concluded that the best idea is private gradient descent on recentered rows and wrote a component study with no new
algorithm. It is narrower than the hand-guided version above because it left out the rebuttal experiments, and its
own reviewers scored it 4 of 10.

## The figure team

The figure team plans the paper's figures from the results, draws diagrams in TikZ from a shared icon set, plots
with a house style kit, sets tables, and has a visual critic look at every render until it passes. A paper is not
registered while a planned figure lacks a passing critique. The figures below were drawn from the results of an
earlier session on risk-optimal conformal prediction (`examples/style_gallery`).

<p align="center">
  <img src="examples/style_gallery/fig_teaser.png" width="100%" alt="Teaser figure from a real run">
</p>
<p align="center">
  <img src="examples/style_gallery/fig_main.png" width="49%" alt="Main result figure">
  <img src="examples/style_gallery/fig_search.png" width="49%" alt="The idea search of a run">
</p>

## Quickstart

You need Linux or macOS, [Claude Code](https://claude.com/claude-code), Python 3.9 or newer, and a TeX engine for the paper
([tectonic](https://tectonic-typesetting.github.io) works; without admin rights,
`conda install -c conda-forge tectonic poppler`).

```bash
git clone https://github.com/ResearchRSI/researchrsi researchrsi
cd your-problem/                 # next to the clone: the SOTA paper, its code, its benchmark
../researchrsi/bin/researchrsi run --wait-on-limit
```

`researchrsi run` drives the scientist headless with `claude -p`, loading the plugin from the clone. All state lives in
`.researchrsi/`, so when a session ends early (a usage limit, a time limit, a crash) the next one picks up where it
stopped. To run it interactively instead:

```bash
claude --plugin-dir ../researchrsi --agent researchrsi:scientist
```

**Who writes the paper.** With [ScientistCrew](https://github.com/ScientistCrew/scientistcrew) installed
(`pip install git+https://github.com/ScientistCrew/scientistcrew`, Python 3.11 or newer), the writing team uses it:
`researchrsi paper write` exports what the loop registered (runs, sealed test scores, hypotheses, notebook, idea cards,
the code at the selected commit, the task card; never the sealed split) into a workspace such as `writer/v1` and runs
ScientistCrew headless on it, with PaperAnchor recomputing every number at each edit. `researchrsi paper register` reruns
that check. Without ScientistCrew, the built-in figure team and drafter write the paper, under the vendored
PaperAnchor hook. `researchrsi init --writer` or `researchrsi run --writer` picks `auto` (the default), `scientistcrew` or
`builtin`; `researchrsi paper writer` shows the choice. The papers of the runs described above were written by the
built-in drafter, before the ScientistCrew path existed.

`examples/toy-benchmark` is a small CPU-only problem to try first. `bin/rsi` is a short alias of `bin/researchrsi`.

## What is enforced, and how

Two mechanisms sit outside the agents, and they differ in strength.

**The `researchrsi` tool refuses a step that the files on disk do not carry.** This holds in every mode.

- **The test split is sealed.** `researchrsi exp seal` moves it out of the project when the task card is locked. It is
  scored once per promoted method by `researchrsi exp final`, after selection is over.
- **Numbers come from files.** A gain is read from the comparison file a script wrote, never typed by an agent.
  Every label, verdict, hypothesis status and notebook finding names its evidence file. Numbers in the paper's
  `.tex` files must recompute from the repository's data (the vendored PaperAnchor check).
- **The protocol is fingerprinted.** The metric and the evaluation script are hashed when the task card is locked,
  and the audit fails if they changed.
- **Protocol questions go to you.** When an agent finds that the baseline or the protocol breaks a rule of the task
  card, it files a protocol question. The loop holds, and `researchrsi run` exits, until you answer it with
  `researchrsi note answer`.
- **The paper is audited before the loop ends.** The auditor reruns a sample of the runs behind the paper from clean
  checkouts (I1), checks the protocol and the sealed split (I2), verifies every reference (I3), and matches the
  method section to the code (I4). A failed check sends the paper back or stops the run with the reason in the log.
- **Every decision is recorded.** Decisions go to `.researchrsi/log.md`, and every agent run to `.researchrsi/activity.jsonl`.

**The hooks watch what agents do in between, and by default they do not block.** They check each tool call against
the task card: reads of the sealed split, writes to evidence files that only scripts may write, changes to the
protected protocol, and the commands kept for a person (`researchrsi note answer`, `researchrsi resume`).

| Mode | What happens when an agent breaks a rule |
|---|---|
| `feedback` (default) | The action runs. Right after it, the hook tells the agent which rule it broke and records the event. Nothing is blocked. |
| `gate` | The action is denied before it runs, shell writes to evidence files are reverted, and the session cannot end while the loop is unfinished (three times at most, by default). |
| `log` | The hook only records what each check would have done. |
| `off` | The hooks do nothing. |

Set the mode with the plugin option `mode`. In every mode the hooks deter and record a shortcut-taking agent; they
are not a security boundary against a process running as the same user. For that, add Claude Code's sandbox and
permission deny rules.

## Modes

`researchrsi init` starts in `scientist` mode, with the full team. `researchrsi init --mode scientisttwo` runs the loop exactly
as the ScientistTwo paper describes it (no debate, no hypothesis gate, no figure team), which is useful as a reference.
Domain packs add required sections to the task card; `packs/medai` is the first.

## Commands

```bash
researchrsi init --problem "<the task>"   # the task card, config, state and log in .researchrsi/
researchrsi next [--json]                 # what the loop needs now, and which agents may do it
researchrsi status                        # stage, ideas, Elo, hypotheses, budget
researchrsi tourney status                # the debate ladder
researchrsi hyp list                      # hypotheses and their outcomes
researchrsi note list                     # the lab notebook
researchrsi note answer <seq> --text ...  # your answer to a protocol question
researchrsi dash                          # the live dashboard
researchrsi run                           # the headless runner
researchrsi paper write --dir writer/v1   # the paper, written by ScientistCrew from the registered evidence
researchrsi resume                        # reopen a stopped run once its cause is fixed
```

`researchrsi --help` lists the rest. Tests: `python -m unittest discover -s tests`. The core (the `gs` package) uses only
the standard library.

## Citation

```bibtex
@misc{nguyen2026researchrsi,
  title  = {ResearchRSI: Recursive Self-Improvement of Autonomous Scientific Research Under Independent Checks},
  author = {Nguyen, Thanh-Huy and Bagci, Ulas},
  year   = {2026},
  note   = {Technical report},
  url    = {https://github.com/ResearchRSI/researchrsi}
}
```

The number check on the paper comes from PaperAnchor ([arXiv:2611.39561](https://arxiv.org/abs/2611.39561)).
ScientistCrew ([arXiv:2611.39546](https://arxiv.org/abs/2611.39546)) is the sibling that writes a paper from a
finished repository. `CITATION.cff` lists all three.

## Rebuilding the page and the README visuals

```bash
python tools/make_assets.py       # assets/banner.png, assets/social_preview.png, docs/assets/logo.png
python tools/make_demo_gif.py     # assets/researchrsi.gif
python tools/make_page.py         # docs/index.html from tools/page_template.html; never edit docs/index.html
python tools/set_arxiv_id.py ID   # once the paper is on arXiv: badge, links, BibTeX and CITATION.cff
```

These need matplotlib, numpy, Pillow and fontTools. The tool itself does not.

## Credit

The research loop follows ScientistTwo (arXiv 2609.19644), which released no code; this is an independent
reimplementation for Claude Code. The PMSVM run builds on Park, Choi and Lee (arXiv 2510.04027) and their code.
Fonts: Source Serif 4 and Cormorant Garamond under the SIL Open Font License, and DejaVu Sans Mono (licenses in
`tools/fonts`).

## License

MIT, copyright BagciLab (Thanh-Huy Nguyen and Ulas Bagci). See `LICENSE`.
