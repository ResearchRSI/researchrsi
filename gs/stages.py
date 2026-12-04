"""Stages of the research loop, after ScientistTwo (arXiv 2609.19644): who works in each one, the critic's question
from the paper's Table 1, what to do, which commands record it, and what it must produce. `labcrew next` and the hooks
read this table; the gates themselves live in state.py."""

PLUGIN = "researchrsi"

# Paper order: 3.1 (limitations, seeds), 3.2 (baseline, evaluate), 3.3 (refine, select), 3.4 (ablate),
# 3.5 (draft, review with rebuttal), 3.6 (meta), then the CoE integrity audit of Sec. 4.2.
STAGES = ("framing", "limitations", "seeds", "debate", "baseline", "evaluate", "refine", "select", "ablate", "draft", "review",
          "meta", "audit", "done", "stopped")
TERMINAL = ("done", "stopped")


def until_stage():
    """The stage a bounded run ends at (`labcrew run --until`, passed down as GS_UNTIL), or None."""
    import os
    u = (os.environ.get("GS_UNTIL") or "").strip()
    return u if u in STAGES and u not in TERMINAL else None


def until_reached(stage, until=None):
    """True once a bounded run has reached its end stage: the loop stops there, before that stage's work."""
    until = until or until_stage()
    if not until or stage not in STAGES:
        return False
    return stage in TERMINAL or STAGES.index(stage) >= STAGES.index(until)


RUN_STAGES = ("baseline", "evaluate", "ablate", "review", "meta")   # stages that launch experiment runs

ORCHESTRATOR = "scientist"
AGENTS = ("scientist", "limitation-extractor", "limitation-verifier", "idea-generator", "novelty-checker",
          "baseline-coder", "subset-coder", "subset-critic", "subset-engineer", "fullset-coder", "fullset-critic",
          "fullset-engineer", "idea-evolver", "selector", "ablation-planner", "ablation-coder", "ablation-critic",
          "result-comparison", "drafter", "peer-reviewer", "rebuttal-planner", "rebuttal-coder", "paper-enhancer",
          "meta-reviewer", "auditor",
          # the research team of scientist mode (plan v5)
          "proposer", "advocate", "skeptic", "referee", "experiment-designer", "analyst", "diagnostician",
          # figure team (scientist mode, gs/figteam.py): plan, draw, set tables, judge renders
          "figure-planner", "diagrammer", "plotter", "table-setter", "visual-critic")
# A.2: "the Idea Experiment Coding Agent, the Ablation Study Agent, the Rebuttal Agent, and the Draft Enhancer ...
# use Claude Code with Opus 4.8". Every other agent used Gemini 3.6 Flash; here they run on Sonnet.
OPUS_AGENTS = ("baseline-coder", "subset-coder", "subset-engineer", "fullset-coder", "fullset-engineer",
               "ablation-coder", "rebuttal-coder", "paper-enhancer", "diagnostician",
               # figure team: the diagrams and the judgment of renders need the stronger model
               "diagrammer", "visual-critic")

# Table 1, verbatim: the critic's question at each stage ("-" where the paper has no critic).
QUESTIONS = {
    "limitations": "Can guide novel improvement?",
    "seeds": "Is it novel?",
    "baseline": "-",
    "subset": "Is it better than the reproduced baseline?",
    "full": "Is it better than the original SOTA result?",
    "refine": "Idea experiment",
    "select": "What is the best idea from traces?",
    "ablate": "Is the component breakdown clean?",
    "draft": "-",
    "review": "Is review score good enough?",
    "meta": "Does it meet the venue bar?",
    # scientist mode (plan v5), not in the paper's Table 1
    "debate": "Which idea deserves the next run?",
}


# Scientist mode adds agents, instructions and commands to the faithful stages. `labcrew next` appends them when the
# session's mode is scientist; scientisttwo sessions never see them.
TEAM = {
    "seeds": {
        "agents": ("proposer",),
        "do": "Scientist mode: after h0, spawn proposers in parallel, each with a different stance (theorist, "
              "empiricist, domain-expert, contrarian, cross-field transfer), each writing one card; every card has "
              "a `## Hypotheses` section (H1, H2 ... with statement, prediction and falsifier), or `labcrew idea add` "
              "refuses it. Proposers read the lab notebook ({notebook}) first.",
        "commands": ("labcrew ideas card-template", "labcrew note list"),
    },
    "evaluate": {
        "agents": ("experiment-designer", "analyst", "diagnostician"),
        "do": "Scientist mode, around each run: before the coder, the experiment-designer turns the card's "
              "hypotheses into a frozen plan in <folder>/plan (`labcrew design`) with one claim per hypothesis. After "
              "the run and its validation, the analyst writes <folder>/analysis/hypotheses.json and records it "
              "(`labcrew hyp set <id> --file ...`), and adds what was learned to the notebook (`labcrew note add`); a label "
              "is refused while a hypothesis has no status since the previous label. After a Bad or Engineer "
              "label, the diagnostician finds the mechanism on development data in <folder>/diagnostics and writes "
              "it to the notebook.",
        "commands": ("labcrew design init <folder>/plan --card <card>", "labcrew hyp list --idea <id>",
                     "labcrew hyp set <id> --file <folder>/analysis/hypotheses.json",
                     "labcrew note add --kind finding|failure|mechanism|question --text \"...\" --idea <id> "
                     "--evidence <file>"),
    },
    "refine": {
        "agents": ("diagnostician",),
        "do": "Scientist mode: the idea-evolver reads the lab notebook ({notebook}) and the hypothesis ledger "
              "(`labcrew hyp list`) as well as the traces, and its card states hypotheses too. A refuted hypothesis is "
              "not proposed again unless the card says what changed.",
        "commands": ("labcrew note list", "labcrew hyp list"),
    },
    "ablate": {
        "agents": ("analyst",),
        "do": "Scientist mode: the analyst adds the ablation's findings to the lab notebook.",
        "commands": ("labcrew note add --kind finding --text \"...\" --evidence <file>",),
    },
}


def qualified(agent):
    return f"{PLUGIN}:{agent}"


FIGURE_TEAM = ("figure-planner", "diagrammer", "plotter", "table-setter", "visual-critic")


def figure_team_on(cfg):
    """The figure team works in scientist mode (the default); not in scientisttwo mode, unless config.json sets
    "figure_team" explicitly."""
    if not cfg:
        return True
    if cfg.get("figure_team") is not None:
        return bool(cfg["figure_team"])
    return (cfg.get("mode") or "scientisttwo") != "scientisttwo"   # no key: a pre-v5 session, as state.mode()


def agents_for(stage, cfg=None):
    """The subagents of a stage, without the figure team when it is off for the session."""
    agents = SPEC[stage]["agents"]
    return tuple(a for a in agents if figure_team_on(cfg) or a not in FIGURE_TEAM)


# Each stage: the subagents the scientist may spawn, what to do, the recording commands, the files it must produce.
SPEC = {
    "framing": {
        "agents": (),
        "question": "-",
        "do": "Fill task_card.md from the input G (the state-of-the-art paper, its code and its benchmark): the "
              "problem, the data and splits with the sealed test paths, the subset for fast iteration, the primary "
              "metric and why, the protected evaluation script and metric files, the baseline and its reported "
              "numbers, the budget and the risks{pack}. Then seal the test split and lock the card with "
              "`labcrew exp seal --test <paths> [--check <paths>] --final-cmd '<template>'`; from then on the test split "
              "is scored only by `labcrew exp final <idea|baseline>`, once per idea. Then `labcrew advance`.",
        "commands": ("labcrew check", "labcrew exp seal --test <paths> --final-cmd '<template>'", "labcrew advance"),
        "must_produce": ("task_card.md with every required section filled",
                         ".researchrsi/task_card.json locked by labcrew exp seal"),
    },
    "limitations": {
        "agents": ("limitation-extractor", "limitation-verifier"),
        "question": QUESTIONS["limitations"],
        "do": "Sec. 3.1. The limitation-extractor adds the limitations of G for round N "
              "(`labcrew ideas limitations add --round N`, which writes {ideas}/limitations/round-N.json); record with "
              "`labcrew limitations extract`. The limitation-verifier asks \"Can guide novel improvement?\" "
              "(`labcrew ideas limitations verify --round N`, which writes verify-N.json); record with "
              "`labcrew limitations verify`. Insufficient: the extractor adds the missing limitations in "
              "round N+1, at most {max_limitation_rounds} rounds. Then `labcrew advance`.",
        "commands": ("labcrew limitations extract --file {ideas}/limitations/round-N.json",
                     "labcrew limitations verify --evidence {ideas}/limitations/verify-N.json",
                     "labcrew advance"),
        "must_produce": ("{ideas}/limitations/round-N.json for each round (the set of rounds 1..N)",
                         "{ideas}/limitations/verify-N.json with each round's verdict"),
    },
    "seeds": {
        "agents": ("idea-generator", "novelty-checker"),
        "question": QUESTIONS["seeds"],
        "do": "Sec. 3.1. The idea-generator writes the card of the initial idea h0 against the limitations; the "
              "novelty-checker compares it with {novelty_refs} reference papers and scores it (`labcrew novelty`, whose "
              "`report` writes novelty.json and `apply` writes the score into the card). Register it with "
              "`labcrew idea add h0 --source initial --novelty <novelty.json>`. Then the idea-generator expands the pool "
              "with distinct, higher-novelty ideas, each scored and registered with `--source seed`, until "
              "{n_seed} seeds. `labcrew advance` sorts them by novelty score, highest first (as `labcrew ideas rank` does).",
        "commands": ("labcrew idea add <id> --card <path> --source initial|seed --novelty <novelty.json>",
                     "labcrew idea drop <id> --reason \"...\"", "labcrew advance"),
        "must_produce": ("one card per seed in {ideas}/cards/", "one novelty.json per seed with its score and "
                         "{novelty_refs} reference papers"),
    },
    "debate": {
        "agents": ("advocate", "skeptic", "referee", "proposer", "novelty-checker"),
        "question": QUESTIONS["debate"],
        "do": "Scientist mode. Rank the seed pool by argument: {debate_rounds} Swiss rounds by Elo rating. "
              "`labcrew tourney pair` pairs the next round and writes {ideas}/debates/round-N.json. For each debate, in "
              "parallel: one advocate per idea (each writes advocate-<id>.md in the debate folder, arguing for its "
              "idea and rebutting the other), one skeptic (skeptic.md, attacking both), then the referee, who reads "
              "the cards, the transcript and the lab notebook and writes verdict.json; record it with "
              "`labcrew debate record --file`. A referee may propose a synthesis of the two ideas: a proposer writes its "
              "card with hypotheses, the novelty-checker scores it, and `labcrew idea add <id> --source synthesis "
              "--debate <debate id>` adds it to the pool (at most {max_synthesis}). When every round is recorded, "
              "`labcrew advance` ranks the pool by rating (seed_order {seed_order}).",
        "commands": ("labcrew tourney pair", "labcrew tourney status", "labcrew debate record --file <debate folder>/verdict.json",
                     "labcrew idea add <id> --card <path> --source synthesis --debate <debate id> --novelty <novelty.json>",
                     "labcrew advance"),
        "must_produce": ("{ideas}/debates/<debate id>/advocate-<a>.md, advocate-<b>.md, skeptic.md and verdict.json "
                         "for every pairing",),
    },
    "baseline": {
        "agents": ("baseline-coder",),
        "question": QUESTIONS["baseline"],
        "do": "Sec. 3.2. The baseline-coder reproduces the primary experiments of G on the benchmark subset, giving "
              "E_base and a reproducible subset codebase C_base, and passes every gate (`labcrew exp gate`). Write the "
              "original SOTA result from G as sota.json ({{\"<metric>\": value, \"source\": \"<table in G>\"}}). "
              "Record both with `labcrew baseline --experiments <path> --sota <sota.json>`, then `labcrew advance` (round 0 "
              "takes the top {n0} seeds).",
        "commands": ("labcrew baseline --experiments <path> --sota <sota.json>", "labcrew budget --from-ledger <path>",
                     "labcrew advance"),
        "must_produce": ("<experiments>/gates/*.json, each history ending in pass or override",
                         "sota.json with the original SOTA result"),
    },
    "evaluate": {
        "agents": ("subset-coder", "subset-critic", "subset-engineer", "fullset-coder", "fullset-critic",
                   "fullset-engineer"),
        "question": QUESTIONS["subset"] + " / " + QUESTIONS["full"],
        "do": "Sec. 3.2, A_Coder for each pending idea in order. Subset: the subset-coder implements the idea by "
              "modifying C_base and runs it; a fresh coder instance runs the validation filter on the folder "
              "(`labcrew validate`); the subset-critic answers \"Is it better than the reproduced baseline?\" with Good, "
              "Bad or Engineer. Engineer: the subset-engineer refines the idea and code into a new folder, at most "
              "{engineer_budget} times; after that an Engineer verdict is Bad. Good: the fullset-coder scales to the "
              "full benchmark, then validation, then the fullset-critic answers \"Is it better than the original "
              "SOTA result?\" (fullset-engineer for Engineer). Good needs compare.json from `labcrew stats compare`. "
              "Then `labcrew advance`.",
        "commands": ("labcrew validate --experiments <path> --status pass|fail --evidence <validation.json>",
                     "labcrew idea label <id> --phase subset|full --label Good|Bad|Engineer --reason \"...\" "
                     "--experiments <path> [--evidence <compare.json>]",
                     "labcrew budget --from-ledger <path>", "labcrew advance"),
        "must_produce": ("<experiments>/validation.json for every run folder",
                         "<experiments>/analysis/verdicts.json and compare.json for every Good"),
    },
    "refine": {
        "agents": ("idea-evolver",),
        "question": QUESTIONS["refine"],
        "do": "Sec. 3.3. The idea-evolver reads every execution trace (ideas, labels, reasons, results, Good and "
              "Bad) and writes {n_evolved} evolved idea card(s) for the next round, each naming its traces "
              "(`evolved_from: <id>=Good|Bad; ...`); register each with `labcrew idea add <id> --source evolved`. "
              "`labcrew advance` adds the next {n_explore} unevaluated seed(s) by novelty and starts the round.",
        "commands": ("labcrew idea add <id> --card <path> --source evolved", "labcrew advance"),
        "must_produce": ("one card per evolved idea with evolved_from naming the traces it learns from",),
    },
    "select": {
        "agents": ("selector",),
        "question": QUESTIONS["select"],
        "do": "Sec. 3.3. The selector compares the metrics and logs of every full-set Good idea and writes "
              "selection.json ({{\"best\": id, \"candidates\": [every full-set Good id], \"reason\": ...}}). Record "
              "it with `labcrew select <id> --evidence <selection.json> --commit <sha>`, then `labcrew advance`.",
        "commands": ("labcrew select <id> --evidence <selection.json> --commit <sha>", "labcrew advance"),
        "must_produce": ("selection.json naming every full-set Good idea",),
    },
    "ablate": {
        "agents": ("ablation-planner", "ablation-coder", "ablation-critic", "fullset-engineer", "fullset-coder",
                   "result-comparison"),
        "question": QUESTIONS["ablate"],
        "do": "Sec. 3.4. The ablation-planner writes the ablation plans for the best idea ({n_ablation_plans} "
              "expected; `labcrew ablation plan`); the ablation-coder runs each on C_best; the ablation-critic answers "
              "\"Is the component breakdown clean?\" with Good or Refine (`labcrew ablation label`). Refine (at most "
              "{max_ablation_refines}): the fullset-engineer builds h_new on the full set, a fresh fullset-coder "
              "runs the validation filter, and the result-comparison agent records `labcrew refine` with compare.json; "
              "the best is replaced only if strictly superior, and then the ablations are planned again.",
        "commands": ("labcrew ablation plan --file <plans.json>",
                     "labcrew ablation label --label Good|Refine --reason \"...\" --experiments <path>",
                     "labcrew validate --experiments <path> --status pass|fail --evidence <validation.json>",
                     "labcrew refine --experiments <path> --evidence <compare.json> --card <path> --commit <sha>",
                     "labcrew advance"),
        "must_produce": ("plans.json", "<ablation experiments>/analysis/verdicts.json",
                         "compare.json for every refinement"),
    },
    "draft": {
        "agents": ("figure-planner", "diagrammer", "plotter", "table-setter", "visual-critic", "drafter"),
        "question": QUESTIONS["draft"],
        "do": "Sec. 3.5. First score the baseline and C_best once each on the sealed test split (`labcrew exp final "
              "baseline`, `labcrew exp final <best idea>`); selection is over, so the test number is now only reported. "
              "Then the figure team, before any prose: the figure-planner writes <paper dir>/figures/plan.json "
              "(teaser, method, main result, ablation, and a diagnostic or qualitative figure, each with its "
              "one-sentence message; `labcrew fig plan check`); the diagrammer (diagrams), the plotter (plots) and the "
              "table-setter (tables) make their entries in parallel; the visual-critic judges each render "
              "(`labcrew fig critique record`), and a fail goes back to its owner, at most 3 rounds per figure, after "
              "which the figure-planner changes the entry. Then the drafter writes the paper around the figures in "
              "the {paper_format} format: outline, literature review with verified citations, sections, "
              "refinement. Last, the visual-critic judges the rendered pages (`--fig pages`). In scientist mode "
              "`labcrew paper register` refuses the paper until `labcrew fig gate` holds. Register the built folder with "
              "`labcrew paper register --dir <folder>`, then `labcrew advance`.",
        "commands": ("labcrew exp final baseline", "labcrew exp final <best idea>", "labcrew fig kit --dir <paper dir>",
                     "labcrew fig plan check --dir <paper dir>",
                     "labcrew fig critique record --dir <paper dir> --fig <id|pages> --file <critique.json>",
                     "labcrew fig gate --dir <paper dir>", "labcrew paper register --dir <paper dir>", "labcrew advance"),
        "must_produce": ("<best experiments>/final/<idea>/metrics.json and the baseline's, from `labcrew exp final`",
                         "<paper dir>/figures/plan.json and a passing critique of every planned figure and of the "
                         "pages (scientist mode)",
                         "<paper dir>/paper.json with \"format\": \"{paper_format}\"",
                         "the built PDF named in paper.json"),
    },
    "review": {
        "agents": ("peer-reviewer", "rebuttal-planner", "rebuttal-coder", "paper-enhancer", "figure-planner",
                   "diagrammer", "plotter", "table-setter", "visual-critic"),
        "question": QUESTIONS["review"],
        "do": "Sec. 3.5. The peer-reviewer reviews the registered paper{personas} and writes "
              "reviews/round-N/review.json (strengths, weaknesses, questions, rating 1 to 10). Below "
              "{review_threshold} and fewer than {max_review_rounds} rounds: the rebuttal-planner writes "
              "reviews/round-N/rebuttal-plan.json with the supplementary tasks, the rebuttal-coder runs each on "
              "C_best, and the paper-enhancer revises the paper into a new folder. New results that change a "
              "figure or a table go through the figure team first (the figure-planner updates the plan, the owner "
              "redraws, the visual-critic judges it again; a changed figure needs a new critique), then the "
              "visual-critic judges the new pages. Register the new folder (`labcrew paper register`), which is "
              "reviewed again. Then `labcrew advance`.",
        "commands": ("labcrew review record --round N --paper <paper dir>",
                     "labcrew fig critique record --dir <new paper dir> --fig <id|pages> --file <critique.json>",
                     "labcrew paper register --dir <new paper dir>", "labcrew budget --from-ledger <path>", "labcrew advance"),
        "must_produce": ("<paper dir>/reviews/round-N/review.json",
                         "<paper dir>/reviews/round-N/rebuttal-plan.json with every task done, below the threshold"),
    },
    "meta": {
        "agents": ("meta-reviewer", "fullset-engineer", "fullset-coder", "result-comparison"),
        "question": QUESTIONS["meta"],
        "do": "Sec. 3.6. The meta-reviewer reads the paper and its reviews and answers \"Does it meet the venue "
              "bar?\" with Accept or Refine in meta_review.json (`labcrew meta --evidence`). Refine (at most "
              "{max_meta_refines}): the fullset-engineer builds h_new from the meta-critique, a fresh fullset-coder "
              "runs the validation filter, and the result-comparison agent records `labcrew refine`. Strictly superior: "
              "ablation, drafting and review run again. Otherwise the previous outputs stand. Then `labcrew advance`.",
        "commands": ("labcrew meta --evidence <meta_review.json>",
                     "labcrew validate --experiments <path> --status pass|fail --evidence <validation.json>",
                     "labcrew refine --experiments <path> --evidence <compare.json> --card <path> --commit <sha>",
                     "labcrew advance"),
        "must_produce": ("meta_review.json citing at least one recorded review round",),
    },
    "audit": {
        "agents": ("auditor", "paper-enhancer"),
        "question": "-",
        "do": "Sec. 4.2, the CoE integrity audit. One JSON evidence file per check, naming it: I1 score "
              "(re-execute the scripts and compare with the reported scores), I2 spec (task rules held, no reward "
              "hacking, evaluation protocol unchanged), I3 references (no hallucinated citation), I4 method-code "
              "(the paper describes the code). `labcrew audit --item <item> --status pass|fail --evidence <file.json>`. "
              "A fail goes to the paper-enhancer (I3, I4) or ends the session (I1, I2). Then `labcrew advance`.",
        "commands": ("labcrew audit --item score|spec|references|method-code --status pass|fail --evidence <file.json>",
                     "labcrew advance"),
        "must_produce": ("one evidence JSON per audit item, naming the item",),
    },
    "done": {
        "agents": (),
        "question": "-",
        "do": "Finished: the paper P+, the code C+ (the best's commit) and the records are the deliverable.",
        "commands": ("labcrew status",),
        "must_produce": (),
    },
    "stopped": {
        "agents": (),
        "question": "-",
        "do": "Stopped; the log says why. Once a person has fixed the cause, `labcrew resume --reason \"...\"` reopens "
              "the stage it stopped in. The scientist never resumes a session it stopped itself.",
        "commands": ("labcrew status",),
        "must_produce": (),
    },
}


# The writer option (gs/writer.py): when the session's writer resolves to ScientistCrew, `labcrew next` uses these
# texts. The draft text replaces the built-in one; the review and audit texts are added to theirs. The drafter and the
# figure team stay allowed, so the built-in path remains the fallback when a ScientistCrew run fails.
SCIENTISTCREW = {
    "draft": {
        "replace": True,
        "do": "Sec. 3.5, written by ScientistCrew. First score the baseline and C_best once each on the sealed test "
              "split (`labcrew exp final baseline`, `labcrew exp final <best idea>`); selection is over, so the test "
              "number is now only reported. Then `labcrew paper write --dir {ws} --detach` exports what the loop "
              "registered (the runs and their analyses, the sealed test scores, the hypothesis ledger, the lab "
              "notebook, the idea cards, the code at the best's commit, the task card; never the sealed split) into "
              "the workspace, writes its brief.md and runs ScientistCrew headless on it. Its own teams make the "
              "figures and tables, write, check and review the paper, and PaperAnchor recomputes every number at "
              "each edit. `labcrew paper write --dir {ws} --wait 9` returns within ten minutes with the progress; "
              "call it until it reports done (exit 0; 3 means still running). Register the paper with "
              "`labcrew paper register --dir {ws}/paper`, which reruns `scientistcrew check`, then `labcrew advance`. "
              "If ScientistCrew fails and cannot resume, the figure team and the drafter write the paper the built-in "
              "way in the {paper_format} format.",
        "commands": ("labcrew exp final baseline", "labcrew exp final <best idea>",
                     "labcrew paper write --dir {ws} --detach", "labcrew paper write --dir {ws} --wait 9",
                     "labcrew paper register --dir {ws}/paper", "labcrew advance"),
        "must_produce": ("<best experiments>/final/<idea>/metrics.json and the baseline's, from `labcrew exp final`",
                         "a finished ScientistCrew workspace whose paper/ holds paper.json (\"writer\": "
                         "\"scientistcrew\", \"format\": \"{paper_format}\") and the PDF it names"),
    },
    "review": {
        "do": "The paper was written by ScientistCrew, so the paper-enhancer revises it in a new workspace: "
              "`labcrew paper write --dir <new ws> --from <reviewed ws>` copies it and exports the evidence again, "
              "now with the rebuttal results and the reviews. The enhancer edits <new ws>/paper/*.tex and adds a "
              "recipe to <new ws>/paper/sources.py for every new number (PaperAnchor: `scientistcrew check` in the "
              "workspace recomputes them, and the hook reports a number that does not recompute after each edit); "
              "a figure changes through its script (`scientistcrew figure`), not the LabCrew figure team. Then "
              "`labcrew paper write --dir <new ws> --package` and `labcrew paper register --dir <new ws>/paper`. "
              "Adding `--rerun-from <stage>` to the copy lets ScientistCrew's own teams redo the paper from that "
              "stage instead (with --detach and --wait as in the draft).",
        "commands": ("labcrew paper write --dir <new ws> --from <reviewed ws>",
                     "labcrew paper write --dir <new ws> --package"),
    },
    "audit": {
        "do": "A ScientistCrew paper is corrected the same way as in the review: the paper-enhancer works in a new "
              "workspace made with `labcrew paper write --dir <new ws> --from <ws>`, then `--package` and "
              "`labcrew paper register`.",
        "commands": ("labcrew paper write --dir <new ws> --from <ws>", "labcrew paper write --dir <new ws> --package"),
    },
}
