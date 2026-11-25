<p align="center">
  <img src="assets/hero.png" width="100%" alt="LabCrew: four teams of agents read the field, argue ideas, test hypotheses, and write and defend the paper">
</p>

# LabCrew

**A research crew of Claude Code agents. Give it a state-of-the-art paper, its code and its benchmark; it finds
the method's limits, argues about how to beat them, runs the experiments, and returns a new method with a reviewed
paper.**

One model asked to "improve this method" tries the first idea that comes to mind. A lab does something else: people
with different instincts propose ideas, argue about them before spending compute, state what each idea predicts,
run the experiments, and learn from the ideas that fail. LabCrew runs that lab as 37 agents in four teams, with a
small command-line tool, `labcrew`, that records every hand-off and refuses any step the evidence does not carry.

The loop follows ScientistTwo (arXiv 2609.19644) and adds the parts of a lab it leaves out: a debate tournament
over ideas, hypotheses with predictions, a shared lab notebook, failure diagnosis, and a figure team.

## The four teams

| Team | Agents | What they produce |
|---|---|---|
| Read the field | limitation extractor, limitation verifier, novelty checker | the method's verified limitations, the closest prior work for every idea |
| Argue the ideas | proposers (theorist, empiricist, domain expert, contrarian, cross-field), advocate, skeptic, referee, idea generator | idea cards with falsifiable hypotheses, debate transcripts, an Elo ladder that decides what runs first, synthesis ideas from the debates |
| Test the hypotheses | experiment designer, baseline, subset and full-set coders, critics, engineers, analyst, diagnostician, idea evolver, selector, ablation planner, coder and critic | reproduced baseline, experiments with paired statistics, each hypothesis marked supported or refuted with its evidence, a lab notebook of what was learned, the best method and its ablations |
| Write and defend | figure planner, diagrammer, plotter, table setter, visual critic, drafter, peer reviewer, rebuttal planner and coder, paper enhancer, meta-reviewer, auditor | a paper with designed figures, reviewed and revised with new experiments, then audited against the code and the logs |

A scientist agent conducts the whole team. It asks `labcrew next` what the loop needs, starts the right agents (in
parallel where the work allows), and records their results with `labcrew`. The coding, diagnosis, diagram and critique
roles run on Opus; the rest run on Sonnet.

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
  <img src="assets/dashboard.png" width="100%" alt="The live dashboard: stage map, agents at work, idea lineage, debates, Elo ladder, hypotheses and lab notebook">
</p>

The dashboard shows the stage map, the agents working now and how long each run took, the ideas with their
lineage, the debates and the ladder, every hypothesis with its status, the lab notebook, the experiments with their
gains and intervals, the review scores, and the paper's figures with their critiques. `labcrew dash --once page.html`
saves the page as one self-contained file.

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
git clone <this repository> labcrew
cd your-problem/                 # the SOTA paper, its code, its benchmark
labcrew/bin/labcrew run --wait-on-limit
```

`labcrew run` drives the scientist headless with `claude -p`. All state lives in `.labcrew/`, so when a session ends
early (a usage limit, a time limit, a crash) the next one picks up where it stopped. To run it interactively instead:

```bash
claude --plugin-dir labcrew --agent labcrew:scientist
```

`examples/toy-benchmark` is a small CPU-only problem to try first. `bin/gs` is kept as an alias of `bin/labcrew`, and
sessions made under the old name (in `.gs/`) keep working.

## What `labcrew` guarantees

- **The test split stays sealed.** Hooks block every agent from reading it. It is scored once per promoted method by
  `labcrew exp final`, after selection is over.
- **Numbers come from files.** A gain is read from the comparison file a script wrote, never typed by an agent.
  Every label, verdict, hypothesis status and notebook finding names its evidence file.
- **The protocol does not move.** The metric and the evaluation script are hashed when the task card is locked.
- **Protocol questions go to you.** When an agent finds that the baseline or the protocol breaks a rule of the task
  card, it files a protocol question. The loop holds, and `labcrew run` exits, until you answer it with
  `labcrew note answer`. Agents cannot answer it, and cannot reopen a stopped run (`labcrew resume` is yours too).
- **Nothing is lost.** Every decision is in `.labcrew/log.md`, and every agent run in `.labcrew/activity.jsonl`.

The hooks deter and record a shortcut-taking agent; they are not a security boundary against a process running as
the same user. For that, add Claude Code's sandbox and permission deny rules.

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
labcrew dash                          # the live dashboard
labcrew run                           # the headless runner
```

Tests: `python -m unittest discover -s tests`. The core (the `gs` package) uses only the standard library.

## Credit

The research loop follows ScientistTwo (arXiv 2609.19644), which released no code; this is an independent
reimplementation for Claude Code. Fonts: Source Serif 4 and Cormorant Garamond, under the SIL Open Font License.

## License

MIT. See `LICENSE`.
