<p align="center">
  <img src="assets/hero.png" width="100%" alt="LabCrew: four teams of agents read the field, argue ideas, test hypotheses, and write and defend the paper">
</p>

# LabCrew

**A research crew of Claude Code agents. Give it a state-of-the-art paper, its code and its benchmark; it finds
the method's limits, argues about how to beat them, runs the experiments, and returns a new method with a reviewed
paper.**

One model asked to "improve this method" tries the first idea that comes to mind. A lab does something else: people
with different instincts propose ideas, argue about them before spending compute, state what each idea predicts,
run the experiments, and learn from the ideas that fail. LabCrew runs that lab as 37 agents (a conducting scientist
and 36 specialists in four teams), with a small command-line tool, `labcrew`, that records every hand-off and
refuses any step the evidence does not carry.

The loop follows ScientistTwo (arXiv 2609.19644) and adds the parts of a lab it leaves out: a debate tournament
over ideas, hypotheses with predictions, a shared lab notebook, failure diagnosis, and a figure team.

Project page: [docs/index.html](docs/index.html) (served by GitHub Pages from `/docs`).

## The four teams

| Team | Agents | What they produce |
|---|---|---|
| Read the field | limitation extractor, limitation verifier, novelty checker | the method's verified limitations, the closest prior work for every idea |
| Argue the ideas | proposers (theorist, empiricist, domain expert, contrarian, cross-field), advocate, skeptic, referee, idea generator | idea cards with falsifiable hypotheses, debate transcripts, an Elo ladder that decides what runs first, synthesis ideas from the debates |
| Test the hypotheses | experiment designer, baseline, subset and full-set coders, critics, engineers, analyst, diagnostician, idea evolver, selector, ablation planner, coder and critic, result comparison | reproduced baseline, experiments with paired statistics, each hypothesis marked supported or refuted with its evidence, a lab notebook of what was learned, the best method and its ablations |
| Write and defend | figure planner, diagrammer, plotter, table setter, visual critic, drafter, peer reviewer, rebuttal planner and coder, paper enhancer, meta-reviewer, auditor | a paper with designed figures, reviewed and revised with new experiments, then audited against the code and the logs |

A scientist agent conducts the whole team. It asks `labcrew next` what the loop needs, starts the right agents (in
parallel where the work allows), and records their results with `labcrew`. The coders, engineers, diagnostician,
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
labcrew dash        # live dashboard at http://127.0.0.1:8765
```

<p align="center">
  <img src="assets/dashboard.png" width="100%" alt="The live dashboard of the PMSVM run: stage map, recent agent runs, the ideas with their lineage and verdicts">
</p>

The dashboard shows the stage map, the agents working now and how long each run took, the ideas with their
lineage, the debates and the ladder, every hypothesis with its status, the lab notebook, the experiments with their
gains and intervals, the review scores, the audit, and the paper's figures with their critiques.
`labcrew dash --once page.html` saves the page as one self-contained file. The screenshots here are from the run
described next.

## What a real run looks like

We gave LabCrew a published method, the private multi-class SVM (PMSVM, arXiv 2510.04027), with its official code
and a benchmark of six small datasets at four privacy budgets, and let it run unattended. The run is worth reading
less for its final accuracy than for what the crew caught on the way.

**The crew questioned the baseline before trying to beat it.** In a first run, the diagnostician found that the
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
the privacy noise cost less accuracy. The crew wrote a paper on the best of them and its own reviewers rated it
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

## Figures that look designed

The figure team plans the paper's figures from the results, draws diagrams in TikZ from a shared icon set, plots
with a house style kit, sets tables, and has a visual critic look at every render until it passes. A paper is not
registered while a planned figure lacks a passing critique. The figures below were drawn from a real run.

<p align="center">
  <img src="examples/style_gallery/fig_teaser.png" width="100%" alt="Teaser figure from a real run">
</p>
<p align="center">
  <img src="examples/style_gallery/fig_main.png" width="49%" alt="Main result figure">
  <img src="examples/style_gallery/fig_search.png" width="49%" alt="The idea search of a run">
</p>

## Quickstart

You need [Claude Code](https://claude.com/claude-code), Python 3.9 or newer, and a TeX engine for the paper
([tectonic](https://tectonic-typesetting.github.io) works; without admin rights,
`conda install -c conda-forge tectonic poppler`).

```bash
git clone https://github.com/thanh-huy-nguyen/labcrew labcrew
cd your-problem/                 # next to the clone: the SOTA paper, its code, its benchmark
../labcrew/bin/labcrew run --wait-on-limit
```

`labcrew run` drives the scientist headless with `claude -p`, loading the plugin from the clone. All state lives in
`.labcrew/`, so when a session ends early (a usage limit, a time limit, a crash) the next one picks up where it
stopped. To run it interactively instead:

```bash
claude --plugin-dir ../labcrew --agent labcrew:scientist
```

`examples/toy-benchmark` is a small CPU-only problem to try first. `bin/gs` is kept as an alias of `bin/labcrew`, and
sessions made under the old name (in `.gs/`) keep working.

## What `labcrew` guarantees

- **The test split stays sealed.** `labcrew exp seal` moves it out of the project when the task card is locked, and
  the hooks flag any agent that reaches for it. It is scored once per promoted method by `labcrew exp final`,
  after selection is over.
- **Numbers come from files.** A gain is read from the comparison file a script wrote, never typed by an agent.
  Every label, verdict, hypothesis status and notebook finding names its evidence file. Numbers in the paper's
  `.tex` files must recompute from the repository's data (the vendored PaperAnchor check).
- **The protocol does not move.** The metric and the evaluation script are hashed when the task card is locked.
- **Protocol questions go to you.** When an agent finds that the baseline or the protocol breaks a rule of the task
  card, it files a protocol question. The loop holds, and `labcrew run` exits, until you answer it with
  `labcrew note answer`. Answering it, and reopening a stopped run with `labcrew resume`, are a person's commands;
  the hooks flag any agent that runs them.
- **The paper is audited before the loop ends.** The auditor reruns a sample of the runs behind the paper from clean
  checkouts (I1), checks the protocol and the sealed split (I2), verifies every reference (I3), and matches the
  method section to the code (I4).
- **Nothing is lost.** Every decision is in `.labcrew/log.md`, and every agent run in `.labcrew/activity.jsonl`.

By default the hooks run in feedback mode: they tell the agent what broke a rule right after the action. The
plugin option `mode: gate` denies the action before it runs instead. Either way the hooks deter and record a
shortcut-taking agent; they are not a security boundary against a process running as the same user. For that, add
Claude Code's sandbox and permission deny rules.

## Modes

`labcrew init` starts in `scientist` mode, with the full team. `labcrew init --mode scientisttwo` runs the loop exactly
as the ScientistTwo paper describes it (no debate, no hypothesis gate, no figure team), which is useful as a reference.
Domain packs add required sections to the task card; `packs/medai` is the first.

## Commands

```bash
labcrew init --problem "<the task>"   # the task card, config, state and log in .labcrew/
labcrew next [--json]                 # what the loop needs now, and which agents may do it
labcrew status                        # stage, ideas, Elo, hypotheses, budget
labcrew tourney status                # the debate ladder
labcrew hyp list                      # hypotheses and their outcomes
labcrew note list                     # the lab notebook
labcrew note answer <seq> --text ...  # your answer to a protocol question
labcrew dash                          # the live dashboard
labcrew run                           # the headless runner
labcrew resume                        # reopen a stopped run once its cause is fixed
```

`labcrew --help` lists the rest. Tests: `python -m unittest discover -s tests`. The core (the `gs` package) uses only
the standard library.

## Credit

The research loop follows ScientistTwo (arXiv 2609.19644), which released no code; this is an independent
reimplementation for Claude Code. The PMSVM run builds on Park, Choi and Lee (arXiv 2510.04027) and their code.
Fonts: Source Serif 4 and Cormorant Garamond, under the SIL Open Font License.

## License

MIT. See `LICENSE`.
