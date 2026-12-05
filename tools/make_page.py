"""Build docs/index.html (the GitHub Pages site) from tools/page_template.html. Do not edit docs/index.html by hand.

Run: python tools/make_page.py      (needs Pillow and fontTools; fonts are in tools/fonts)

Before it builds, the script picks up the latest paper figures and PDF when the technical report sits next to the
plugin (../report, or the folder named by RESEARCHRSI_REPORT): figures/fig1.png and figures/fig2.png go to assets/
and docs/assets/, main.pdf goes to docs/researchrsi.pdf. It also rewrites the figure block of README.md to match.
"""
import html
import os
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
REPORT = Path(os.environ.get("RESEARCHRSI_REPORT", ROOT.parent / "report"))

ARXIV_ID = ""                          # filled by tools/set_arxiv_id.py once arXiv assigns the identifier
TITLE = "ResearchRSI: Recursive Self-Improvement of Autonomous Scientific Research Under Independent Checks"
REPO = "https://github.com/ResearchRSI/researchrsi"
URL = "https://researchrsi.github.io/researchrsi/"
KEYWORDS = ["AI scientist", "agentic science", "recursive self-improvement", "autonomous research", "multi-agent systems",
            "LLM agents", "research automation", "reproducibility", "human-in-the-loop", "scientific discovery"]
SIBLINGS = {
    "ScientistCrew": ("https://github.com/ScientistCrew/scientistcrew", "2611.39546", "nguyen2026scientistcrew",
                      "ScientistCrew: A Multi-Agent Crew of AI Scientists That Writes, Checks, and Polishes Your "
                      "Paper"),
    "PaperAnchor": ("https://github.com/ScientistCrew/paperanchor", "2611.39561", "paperanchor2026",
                    "PaperAnchor: Trust the Writing Agent, Recompute Its Numbers"),
}

P1, P2, P3, P4 = "#A08CCB", "#7C5FB0", "#5A3592", "#3B1D6B"
TEAMS = [
    ("Read the field", P1, "book", 3, "Limitation extractor, limitation verifier, novelty checker.",
     "The method's verified limitations, and the closest prior work for every idea."),
    ("Argue the ideas", P2, "scale", 5,
     "Proposers in five stances (theorist, empiricist, domain expert, contrarian, cross-field), advocate, skeptic, "
     "referee, idea generator.",
     "Idea cards with falsifiable hypotheses, debate transcripts, and an Elo ladder that decides what runs first."),
    ("Test the hypotheses", P3, "flask", 16,
     "Experiment designer, coders, critics, engineers, analyst, diagnostician, idea evolver, selector, the ablation "
     "team, result comparison.",
     "A reproduced baseline, experiments with paired statistics, every hypothesis marked with the file that "
     "settles it."),
    ("Write and defend", P4, "pen", 12,
     "ScientistCrew writes the paper when it is installed (else the figure planner, diagrammer, plotter, table "
     "setter, visual critic and drafter), then the peer reviewer, the rebuttal team, paper enhancer, meta-reviewer, "
     "auditor.",
     "A paper built only from the evidence the loop registered, every number recomputed by PaperAnchor, reviewed and "
     "revised with new experiments, then audited against the code and the logs."),
]
STEPS = [
    ("Proposed", "Proposers with different stances write idea cards. Each card states what should change, on which "
                 "metric, in which direction, and what result would prove it wrong."),
    ("Argued", "Ideas meet in pairs. An advocate argues for each, a skeptic attacks both, and a referee decides on "
               "stated criteria, sometimes merging two ideas into a new one. Wins move an Elo rating, and the ladder "
               "decides what runs first."),
    ("Tested", "The experiment designer plans the runs before any code is written. Coders run the idea on a subset, "
               "then on the full benchmark if the critic calls it Good. The analyst marks every hypothesis with the "
               "file that settles it."),
    ("Learned from", "A diagnostician works out why a failed idea failed. Findings go to the lab notebook, which "
                     "every proposer reads before the next round."),
]
WHAT = [
    ("Improves", "Each round starts from the lab notebook: what earlier rounds found, and why the failed ideas failed. "
                 "The idea evolver and the meta-review refine the method from it, round after round."),
    ("Argues", "Ideas meet in a debate tournament before any of them costs compute. An advocate, a skeptic and a "
               "referee decide what runs first, and the referee can merge two ideas into a better one."),
    ("Tests", "Every idea states what it predicts and what would prove it wrong. Scripts write the comparison "
              "files, and each hypothesis ends as supported or refuted with the file that settles it."),
    ("Audits", "Its own reviewers score the paper and ask for new experiments. Before the loop closes, an auditor "
               "reruns a sample of the runs from clean checkouts and checks the paper against the code."),
]
TOOL_RULES = [
    ("A sealed test split", "When the task card is locked, <code>researchrsi exp seal</code> moves the test split out "
     "of the project and hashes the metric and the evaluation script. The split is scored once per promoted method, "
     "after selection is over."),
    ("Hand-offs that need a file", "A stage advances only when the evidence file it needs is on disk. A gain is "
     "read from the comparison file a script wrote, never typed by an agent, and numbers in the paper must recompute "
     "from the repository's data."),
    ("Protocol questions go to a person", "A filed protocol question holds the loop, and <code>researchrsi run</code> "
     "exits until you answer it with <code>researchrsi note answer</code>."),
    ("An audit before the loop closes", "Four checks compare the finished paper with the repository. A failed check "
     "sends the paper back for a fix, or stops the run with the reason in the log."),
]
MODES = [
    ("feedback", "Feedback", "the default", "The action runs. Right after it, the hook tells the agent which rule it "
     "broke and records the event. Nothing is blocked and nothing is undone."),
    ("gate", "Gate", "opt in with the plugin option mode: gate", "The action is denied before it runs. Shell writes "
     "to evidence files are reverted, and the session cannot end while the loop is unfinished (three times at most, "
     "by default)."),
    ("log", "Log", "record only", "The hook records what each check would have done and tells the agent nothing."),
    ("off", "Off", "no hooks", "The hooks do nothing. The <code>researchrsi</code> tool still refuses a hand-off that "
     "lacks its evidence file."),
]
AUDIT = [
    ("I1", "Score verification", "Reruns a seeded sample of the runs behind the paper, each from a clean checkout "
     "of the commit it recorded, and compares every metric."),
    ("I2", "Specification and protocol", "The task card is locked, the sealed split matches its hashes and stayed "
     "out of the project, and the protocol files never changed."),
    ("I3", "Reference verification", "Every reference is checked against public registries as cited, and every "
     "cited key exists."),
    ("I4", "Method-code alignment", "One item per paragraph or equation of the method section and per changed file, "
     "each matched to the code or the text."),
]
STATS = [("8", "idea cards: a first idea, five stances, a synthesis and an evolution"),
         ("9", "debates in 3 rounds set the order of the runs"),
         ("27", "experiment folders, 37.8 of 60 budgeted compute hours"),
         ("13", "headless sessions, resumed from the state on disk"),
         ("3 to 4", "out of 10 from its own reviewers, four rounds"),
         ("109", "of 119 audit reruns exact; none gave a different number")]
# kind: problem (something found), person (a person's decision), pass (evidence passed), move (the loop moves on)
TIMELINE = [
    ("Nov 24", "15:27, first run", "Diagnostician", "problem", "The official code is not private",
     "Noise is calibrated for rows of norm 1 while the code trains on rows of norm up to the square root of the "
     "feature count. We corrected the task: the baseline now scales rows to unit norm."),
    ("Nov 24", "19:43", "researchrsi", "move", "Second run starts on the corrected task",
     "The test split is sealed and the task card locked, with six protocol files hashed."),
    ("Nov 24", "19:56", "Limitation verifier", "problem", "The first list of limitations is sent back",
     "It missed that the baseline takes its class list from the training rows, so its weights depend on rows a "
     "private model must not reveal."),
    ("Nov 24", "21:31", "Advocates, skeptic, referee", "move", "Nine debates rank seven ideas",
     "Referees ask for card fixes before any result is read; one debate merges two ideas into a synthesis."),
    ("Nov 24", "22:56", "Analyst", "problem", "A protocol question stops the runner",
     "On Cornell, one class has a single training row, so the corrected baseline is still not private. The analyst "
     "asks whether ideas should be judged against it."),
    ("Nov 28", "19:02", "A person", "person", "The bar is raised",
     "Keep the reference, and count an idea as Good only if it beats both the reference and a certified private "
     "baseline, each with a paired interval above zero."),
    ("Nov 28", "23:02", "Analyst, critics, selector", "pass", "Four ideas clear both bars",
     "They hold three distinct methods and one shared observation: rows share a direction, and removing a private "
     "estimate of it makes the noise cost less. Recentering is selected."),
    ("Nov 29", "03:23", "Peer reviewer, rebuttal coder", "problem", "The first paper is rated 3 of 10",
     "Rebuttal experiments show that tuned private gradient descent beats the proposed classifier."),
    ("Nov 30", "22:04", "Meta-reviewer", "move", "The method is sent back",
     "The refined method, recentering followed by private gradient descent, is kept because it is strictly better "
     "on the compared metric."),
    ("Dec 1", "12:29", "Peer reviewer, paper enhancer", "move", "The rewritten paper is rated 3, then 4 of 10",
     "It becomes a component study: centering helps private linear classifiers, much of it for free, and the paper "
     "adds no new method."),
    ("Dec 3", "01:05", "Auditor", "problem", "The audit reruns 119 of 3,102 runs from clean checkouts",
     "109 reproduce exactly and none differ; 10 cannot start from a clean checkout, mostly because their harness "
     "needs files committed or appended after the run. The tool counts that as a failed check, so the run ends as "
     "stopped."),
]
KIND = {"problem": "a problem found", "person": "a person's decision", "pass": "evidence passed",
        "move": "the loop moves on"}
# file in docs/assets, alt text, caption title, caption
GALLERY = [
    ("dashboard.png",
     "The dashboard of the PMSVM run: the stage map ending in Stopped, the last 24 agent runs on one "
     "time axis, and the eight ideas with their lineage, verdicts and gains",
     "Live dashboard",
     "The stage map, the agents at work, and every idea with its lineage and verdict. From the PMSVM "
     "run."),
    ("dashboard_debates.png",
     "The tournament ladder and the debates of the PMSVM run, with each referee's reason",
     "Dashboard, debates",
     "The Elo ladder and each referee's reason."),
    ("dashboard_evidence.png",
     "The experiment folders of the PMSVM run with verdicts and intervals, the review score per round,"
     " the four audit checks, and the sealed test scores",
     "Dashboard, evidence",
     "Every experiment folder with its verdict and interval, the review scores, and the audit."),
    ("pmsvm_page1.png",
     "First page of the final PMSVM paper: Centering Helps Private Linear Classifiers, Much of It for "
     "Free",
     "PMSVM run, the paper",
     "The first page of the final paper, written, reviewed and revised by the agents."),
    ("pmsvm_teaser.png",
     "PMSVM teaser: noise on weights against recenter-then-descend, and accuracy bars on development "
     "and unused datasets",
     "PMSVM run, teaser",
     "Drawn by the figure team: the published weight-noise pipeline beside recentering before private "
     "descent."),
    ("pmsvm_method.png",
     "PMSVM method diagram in five stages: bound rows, private mean, recenter and rescale, noisy "
     "steps, classify",
     "PMSVM run, method",
     "Five stages from the shared icon set, with the private steps marked by a lock."),
    ("pmsvm_main.png",
     "PMSVM main result: accuracy per dataset for the reference, certified and recentered methods",
     "PMSVM run, main result",
     "Accuracy per dataset, development datasets above and unused datasets below."),
    ("modemix_teaser.png",
     "ModeMix teaser: clusters favor the mixture, heavy tails favor nearest neighbors, and choosing "
     "the family pays",
     "Toy run, ModeMix",
     "From the CPU toy benchmark. Its paper reports that the one confirmatory test missed the planned "
     "gain."),
]
FAQ = [
    ("Does ResearchRSI return a publishable paper?",
     "Not by itself. In the PMSVM run its own reviewers rated the paper 3 to 4 of 10, and the paper shrank "
     "to a component study that adds no new method. What a run returns is a new method or an honest negative "
     "result, with a paper whose numbers trace to recorded runs."),
    ("What does recursive self-improvement mean here?",
     "The research improves from round to round. The lab notebook carries each round's findings, failures and "
     "diagnoses into the next round's ideas, and the debates, tests and refinements build on them. The agents' "
     "instructions and the tool's code stay fixed during a run, and the checks that judge the work are not graded by "
     "the agents whose work they check."),
    ("Can an agent get around the rules?",
     "The <code>researchrsi</code> tool refuses a hand-off that lacks its evidence file, whatever the agent says. The "
     "hooks are softer: in the default feedback mode they flag a broken rule right after the action and do not "
     "block it, and in gate mode they deny it before it runs. Neither is a security boundary against a process "
     "running as the same user. Add Claude Code's sandbox and permission deny rules where that matters."),
    ("When does a person step in?",
     "When an agent files a protocol question, and when a run has stopped. Answering a question "
     "(<code>researchrsi note answer</code>) and reopening a stopped run (<code>researchrsi resume</code>) are a person's "
     "commands, and the hooks flag any agent that runs them."),
    ("What happens at a usage limit or a crash?",
     "All state lives in <code>.researchrsi/</code>, so the next session picks up where the last one stopped. With "
     "<code>--wait-on-limit</code> the runner waits for the limit to reset. The PMSVM run took 13 sessions, with "
     "two waits for usage limits."),
    ("What do I need to run it?",
     "Claude Code, Python 3.9 or newer, and a TeX engine for the paper (tectonic works). The core of the tool uses "
     "only the standard library. <code>examples/toy-benchmark</code> is a small CPU-only problem to try first."),
    ("How does it relate to ScientistTwo?",
     "The research loop follows ScientistTwo (arXiv 2609.19644), which released no code. ResearchRSI is an independent "
     "reimplementation for Claude Code that adds a debate tournament, hypotheses with predictions, a lab notebook, "
     "failure diagnosis and a figure team. <code>researchrsi init --mode scientisttwo</code> runs the loop as that "
     "paper describes it."),
]
TABS = [
    ("Headless", [("git clone " + REPO + " researchrsi", ""),
                  ("cd your-problem/", "next to the clone: the SOTA paper, its code, its benchmark"),
                  ("../researchrsi/bin/researchrsi run --wait-on-limit", "drives the scientist with claude -p")]),
    ("Interactive", [("claude --plugin-dir ../researchrsi --agent researchrsi:scientist",
                      "the scientist in your session")]),
    ("While it runs", [("researchrsi dash", "the live dashboard at http://127.0.0.1:8765"),
                       ("researchrsi status", "stage, ideas, Elo, hypotheses, budget"),
                       ("researchrsi next", "what the loop needs now"),
                       ("researchrsi note list", "the lab notebook"),
                       ("researchrsi note answer <seq> --text \"...\"", "your answer to a protocol question"),
                       ("researchrsi resume", "reopen a stopped run once its cause is fixed")]),
]
FONTS = {"F_DISP_SB": "CormorantGaramond-SemiBold.ttf", "F_DISP_B": "CormorantGaramond-Bold.ttf",
         "F_DISP_I": "CormorantGaramond-SemiBoldItalic.ttf", "F_BODY": "SourceSerif4-Regular.ttf",
         "F_BODY_I": "SourceSerif4-Italic.ttf", "F_BODY_SB": "SourceSerif4-SemiBold.ttf", "F_MONO": "DejaVuSansMono.ttf"}
# Latin, punctuation, arrows and the few symbols the page prints
UNICODES = "U+0020-007E,U+00A0-00FF,U+2010-2027,U+2032-2033,U+2190-2193,U+2713,U+2717,U+25C6,U+2766"
GIF_ALT = ("Animation: a terminal follows researchrsi run and the decision log of the PMSVM run while a map of the "
           "thirteen stages lights up in step. An agent files a protocol question and a person answers it. The "
           "meta-review sends the method back once. The end audit fails its rerun check and the run stops: 109 of "
           "119 reruns exact, 0 different, 10 could not start.")
GIF_CAP = ("The PMSVM run, nine days in sixteen seconds. Every log line is from the run; most lines are left out "
           "and long ones are cut.")


def esc(s):
    return html.escape(s, quote=True)


def bibtex():
    """name -> (BibTeX, link). ResearchRSI's entry points to arXiv once ARXIV_ID is set."""
    out = {}
    if ARXIV_ID:
        out["ResearchRSI"] = ("@article{nguyen2026researchrsi,\n"
                          f"  title   = {{{TITLE}}},\n  author  = {{Nguyen, Thanh-Huy and Bagci, Ulas}},\n"
                          f"  journal = {{arXiv preprint arXiv:{ARXIV_ID}}},\n  year    = {{2026}},\n"
                          f"  url     = {{https://arxiv.org/abs/{ARXIV_ID}}}\n}}", f"https://arxiv.org/abs/{ARXIV_ID}")
    else:
        out["ResearchRSI"] = ("@misc{nguyen2026researchrsi,\n"
                          f"  title  = {{{TITLE}}},\n  author = {{Nguyen, Thanh-Huy and Bagci, Ulas}},\n"
                          f"  year   = {{2026}},\n  note   = {{Technical report}},\n  url    = {{{REPO}}}\n}}", REPO)
    for name, (repo, aid, key, title) in SIBLINGS.items():
        out[name] = (f"@article{{{key},\n  title   = {{{title}}},\n"
                     "  author  = {Nguyen, Thanh-Huy and Bagci, Ulas},\n"
                     f"  journal = {{arXiv preprint arXiv:{aid}}},\n  year    = {{2026}},\n"
                     f"  url     = {{https://arxiv.org/abs/{aid}}}\n}}", f"https://arxiv.org/abs/{aid}")
    return out


def sync_report():
    """Copy the paper's teaser, overview and PDF from the report folder when it is there. Returns what was copied."""
    got = []
    (DOCS / "assets").mkdir(parents=True, exist_ok=True)
    for name in ("fig1.png", "fig2.png"):
        src = REPORT / "figures" / name
        if src.is_file():
            for dst in (ROOT / "assets" / name, DOCS / "assets" / name):
                shutil.copy2(src, dst)
            got.append(name)
    if (REPORT / "main.pdf").is_file():
        shutil.copy2(REPORT / "main.pdf", DOCS / "researchrsi.pdf")
        got.append("researchrsi.pdf")
    return got


def figures():
    """The paper figures the README and the page show: Fig. 1 and Fig. 2 when present, else the older overview."""
    if (ROOT / "assets" / "fig1.png").is_file() and (ROOT / "assets" / "fig2.png").is_file():
        return [("fig1.png", "Figure 1 of the paper: a task card enters a loop of six steps (read the field, argue "
                 "the ideas, test in code, learn in a lab notebook, select and ablate, write and defend) that repeats "
                 "in rounds. An audited paper and a dashboard come out, a person answers protocol questions, and a "
                 "band of five independent checks runs under the whole loop.", "Figure 1",
                 "An autonomous loop that improves round by round, above checks it does not grade."),
                ("fig2.png", "Figure 2 of the paper: the thirteen stages of the loop in four teams, the lab "
                 "notebook above them, and the integrity layer below.", "Figure 2",
                 "Thirteen stages in four teams, with the integrity layer that sits outside the agents.")]
    return [("hero.png", "ResearchRSI in one picture: a paper, its code and its benchmark go in; four teams read the "
             "field, argue the ideas, test hypotheses, and write and defend the paper; a paper, code and a full log "
             "come out.", "Overview", "Four teams between a published method and an audited paper.")]


def update_readme(figs):
    """Keep the figure block of README.md in step with the figures that exist."""
    p = ROOT / "README.md"
    text = p.read_text(encoding="utf-8")
    block = "\n".join(f'<p align="center">\n  <img src="assets/{fn}" width="{"88%" if fn != "hero.png" else "100%"}" '
                      f'alt="{esc(alt)}">\n</p>' for fn, alt, _, _ in figs)
    new, n = re.subn(r"(<!-- figures:start -->\n).*?(<!-- figures:end -->)",
                     lambda m: m.group(1) + block + "\n" + m.group(2), text, flags=re.S)
    if n and new != text:
        p.write_text(new, encoding="utf-8")


def subset_fonts():
    """Write Latin subsets of the page fonts to docs/fonts/sub (the full files are in tools/fonts)."""
    from fontTools import subset
    sub = DOCS / "fonts" / "sub"
    sub.mkdir(parents=True, exist_ok=True)
    names = {}
    for key, fn in FONTS.items():
        src, out = ROOT / "tools" / "fonts" / fn, sub / fn
        if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
            subset.main([str(src), f"--unicodes={UNICODES}", "--layout-features=*", f"--output-file={out}"])
        names[key] = f"sub/{fn}"
    return names


def img_size(name):
    from PIL import Image
    return Image.open(DOCS / "assets" / name).size


def plate(fn, alt, label, cap, n, cls=""):
    w, h = img_size(fn)
    return (f'<figure class="rv {cls}"><a class="plateimg zoom" href="assets/{fn}" aria-label="Enlarge: {esc(label)}">'
            f'<img loading="lazy" width="{w}" height="{h}" src="assets/{fn}" alt="{esc(alt)}"></a>'
            f'<figcaption class="cap2"><b>{esc(label)}</b> {cap}</figcaption></figure>')


def fragments(figs):
    f = {}
    f["WHAT"] = "".join(f'<div class="feat rv" style="--d:{i * .08:.2f}s"><span class="no">{"I II III IV".split()[i]}'
                        f'</span><h3>{t}</h3><p>{d}</p></div>' for i, (t, d) in enumerate(WHAT))
    f["TEAMS"] = "".join(
        f'<article class="card rv tilt" style="--c:{c};--d:{i * .08:.2f}s"><div class="hd"><span class="av" '
        f'data-prop="{prop}" data-c="{c}"></span><h3>{name}</h3><span class="no">{n} agents</span></div>'
        f'<p>{who}</p><span class="chk">{out}</span></article>'
        for i, (name, c, prop, n, who, out) in enumerate(TEAMS))
    f["STEPS"] = "".join(f'<button class="node{" on" if i == 0 else ""}" data-i="{i}" aria-pressed="{str(i == 0).lower()}">'
                         f'<span class="num">{i + 1}</span><b>{t}</b></button>' for i, (t, _) in enumerate(STEPS))
    f["STEP_TEXT"] = "".join(f'<p data-i="{i}"{"" if i == 0 else " hidden"}>{d}</p>' for i, (_, d) in enumerate(STEPS))
    f["TOOL_RULES"] = "".join(f'<li class="rv" style="--d:{i * .06:.2f}s"><b>{t}</b><span>{d}</span></li>'
                              for i, (t, d) in enumerate(TOOL_RULES))
    f["MODE_BTNS"] = "".join(f'<button data-m="{k}" class="{"on" if i == 0 else ""}" aria-pressed="{str(i == 0).lower()}">'
                             f'{name}</button>' for i, (k, name, _, _) in enumerate(MODES))
    f["MODE_TEXT"] = "".join(f'<div data-m="{k}"{"" if i == 0 else " hidden"}><span class="k">{name} mode, {note}</span>'
                             f'<p>{d}</p></div>' for i, (k, name, note, d) in enumerate(MODES))
    f["AUDIT"] = "".join(f'<div class="aud rv" style="--d:{i * .07:.2f}s"><span>{k}</span><b>{t}</b><p>{d}</p></div>'
                         for i, (k, t, d) in enumerate(AUDIT))
    f["STATS"] = "".join(f'<div class="rv" style="--d:{i * .05:.2f}s"><div class="num">{n}</div><div class="lab">{d}'
                         f'</div></div>' for i, (n, d) in enumerate(STATS))
    f["TIMELINE"] = "".join(
        f'<li class="ev {kind} rv"><div class="when"><b>{day}</b><span>{clock}</span></div><i aria-hidden="true"></i>'
        f'<div class="what"><span class="who">{esc(who)}</span><h3>{esc(t)}</h3><p>{esc(d)}</p></div></li>'
        for day, clock, who, kind, t, d in TIMELINE)
    f["LEGEND"] = "".join(f'<span class="{k}"><i></i>{v}</span>' for k, v in KIND.items())
    f["FIGS"] = "".join(plate(fn, alt, label, cap, i) for i, (fn, alt, label, cap) in enumerate(figs))
    f["GALLERY"] = "".join(plate(fn, alt, label, cap, i, "shot" if fn.startswith("dashboard") or "page" in fn else "")
                           for i, (fn, alt, label, cap) in enumerate(GALLERY))
    f["FAQ"] = "".join(f'<details{" open" if i == 0 else ""}><summary>{q}</summary><p>{a}</p></details>'
                       for i, (q, a) in enumerate(FAQ))
    f["TAB_BTNS"] = "".join(f'<button data-t="{i}" class="{"on" if i == 0 else ""}" aria-pressed="{str(i == 0).lower()}">'
                            f'{name}</button>' for i, (name, _) in enumerate(TABS))
    f["TAB_BODY"] = "".join(
        f'<div class="bd" data-t="{i}" id="tab{i}"{"" if i == 0 else " hidden"}>' + "".join(
            f'<div class="ln" style="--i:{k}"><span class="pr">$</span><span class="cmd">{esc(cmd)}</span>'
            + (f'<span class="cm"># {esc(note)}</span>' if note else "") + "</div>" for k, (cmd, note) in enumerate(lines))
        + "</div>" for i, (_, lines) in enumerate(TABS))
    f["BIBS"] = "".join(
        f'<div class="bib rv" style="--d:{i * .08:.2f}s"><div class="lab"><b>{name}</b><a href="{link}">'
        f'{"arXiv" if "arxiv" in link else "Repository"}</a></div><pre id="bib{i}">{esc(bib)}</pre>'
        f'<button class="copy" data-t="bib{i}" aria-label="Copy the BibTeX entry of {name}">Copy</button></div>'
        for i, (name, (bib, link)) in enumerate(bibtex().items()))
    f["KEYCHIPS"] = "".join(f"<span>{k}</span>" for k in KEYWORDS)
    return f


def build():
    got = sync_report()
    figs = figures()
    for fn in [f[0] for f in figs] + ["researchrsi.gif", "writing.gif", "social_preview.png"]:
        if (ROOT / "assets" / fn).is_file():
            shutil.copy2(ROOT / "assets" / fn, DOCS / "assets" / fn)
    update_readme(figs)
    have_pdf = (DOCS / "researchrsi.pdf").is_file()
    paper = f"https://arxiv.org/abs/{ARXIV_ID}" if ARXIV_ID else "researchrsi.pdf" if have_pdf else REPO
    page = (ROOT / "tools" / "page_template.html").read_text(encoding="utf-8")
    gw, gh = img_size("researchrsi.gif")
    ww, wh = img_size("writing.gif")
    values = {"TITLE": TITLE, "REPO": REPO, "URL": URL, "PAPER": paper,
              "PAPER_LABEL": f"arXiv {ARXIV_ID}" if ARXIV_ID else "Paper",
              "KEYWORDS": ", ".join(KEYWORDS), "GIF_W": gw, "GIF_H": gh, "GIF_ALT": esc(GIF_ALT), "GIF_CAP": GIF_CAP,
              "WGIF_W": ww, "WGIF_H": wh,
              "SAME_AS": f',"sameAs":["https://arxiv.org/abs/{ARXIV_ID}"]' if ARXIV_ID else "",
              "SCIENTISTCREW": SIBLINGS["ScientistCrew"][0], "PAPERANCHOR": SIBLINGS["PaperAnchor"][0],
              **subset_fonts(), **fragments(figs)}
    for key, v in values.items():
        page = page.replace("{{" + key + "}}", str(v))
    left = sorted(set(re.findall(r"\{\{[A-Z_0-9]+\}\}", page)))
    if left:
        raise SystemExit(f"page_template.html has placeholders make_page.py does not fill: {left}")
    (DOCS / "index.html").write_text(page, encoding="utf-8", newline="\n")
    print(f"wrote docs/index.html ({len(page) // 1024} KB); from the report: {', '.join(got) or 'nothing'}; "
          f"figures: {', '.join(f[0] for f in figs)}; paper link: {paper}")


if __name__ == "__main__":
    build()
