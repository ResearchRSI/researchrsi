# gated-scientist

A research loop for Claude Code that seals the test set before the agent acts and recomputes the rest.

This is a work in progress; the name, the install instructions and the documentation will change before the first
release.

## What it does

A scientist agent runs the loop of an automated research project: reproduce a baseline, extract its limitations,
propose and check ideas, evaluate them on a subset and then on the full set, evolve new ideas from the traces,
select and ablate the best one, write the paper, review and rebut it, and audit the result. Every stage change,
label and promotion goes through `gs`, which refuses what the evidence does not carry. A gain is read from the
comparison file a script wrote, never typed. An audit item or a meta-review is recorded only with an evidence file
that names it.

Each session starts from a task card (`.gs/task_card.md`): the problem, the data and splits with the sealed test
paths, the primary metric and why, the baseline, the budget, and the risks of leakage and reward hacking. Domain
packs add their own required sections; `packs/medai` is the first one.

## Commands

```bash
gs init --problem "<the task>" [--pack medai]   # writes .gs/ with the task card, config, state and log
gs next                                          # what to do now; `gs next --json` for hooks and scripts
gs check                                         # problems and open gate items
gs advance                                       # move on when the gate holds
gs status
```

`bin/gs` (and `bin/gs.cmd` on Windows) runs the package with the Python 3 on your PATH (3.9 or newer). Only the standard library
is used. Tests: `python -m unittest discover -s tests`.

Building the paper needs a TeX engine. Without admin rights, `conda install -c conda-forge tectonic poppler` puts one
in a user environment.

For an unattended run with `claude -p`, set `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0`. The scientist runs its
subagents in the background, and by default `claude -p` stops any that are still running 10 minutes after the last
turn. All state is in files, so a cut-off loop resumes from `gs next` in a new session.

## Limits

The hooks deter and record a shortcut-taking agent. They are not a security boundary against a process that runs as
the same user. The strong setting for sealed data is Claude Code's sandbox together with permission deny rules.

## License

MIT. See `LICENSE`.
