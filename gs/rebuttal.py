"""Rebuttal planning for a reviewed paper (Sec. 3.5): `researchrsi rebuttal ...`. Standard library only.

The plan is reviews/round-N/rebuttal-plan.json, the file the state reads. It has one row per weakness of the review:
a weakness that an experiment can answer is a task for the rebuttal-coder, the others are rows for the paper
enhancer. Every question is answered by one of the two.

  {"round": N, "rating": 6, "threshold": 8,
   "tasks":   [{"id": "T1", "weaknesses": ["W1"], "concern": "...", "experiment": "<what to run on C_best>",
                "data": "<which data>", "resolves_if": "<the result that answers the concern>",
                "status": "open|doing|done", "results": null | "<results file, relative to the project root>"}],
   "writing": [{"id": "W2", "concern": "...", "response": "rewrite|clarify|decline", "plan": "...",
                "owner": "paper-enhancer"}],
   "questions": [{"id": "Q1", "text": "...", "answer_by": "T1" | "writing"}]}

Subcommands
  plan --paper <paper dir> --round N [--force]
        drafts rebuttal-plan.json from reviews/round-N/review.json: needs-experiment weaknesses (and weaknesses
        without a class) become tasks, needs-writing and needs-clarification weaknesses become writing rows
  check --paper <paper dir> --round N [--require-done]
        every weakness has exactly one row (a plan with zero tasks is fine when every weakness is about the
        writing: N_t = 0); tasks name an experiment and what would resolve the concern; a done
        task points to a results file that exists (resolved against the project root, as the state does); a
        decline gives its reason; with --require-done every task is done. Exit 1 on problems
"""
import argparse
import json
import os
import re

from . import state as S
from .paper import read_json, session, write

STATUSES = ("open", "doing", "done")
RESPONSES = ("rewrite", "clarify", "decline")
PLACEHOLDER = re.compile(r"^\s*$|<[A-Za-z][^>\n]*>")


def rdir(d, n):
    return os.path.join(d, "reviews", f"round-{n}")


def strip_id(text, letter):
    return re.sub(rf"^{letter}\d+[:.]\s*", "", str(text)).strip()


def weakness_rows(rec):
    """[(id, text, class, severity)] of a review.json, whether its weaknesses are dicts (researchrsi review check) or strings."""
    out = []
    for k, w in enumerate(rec.get("weaknesses") or [], 1):
        if isinstance(w, dict):
            out.append((w.get("id") or f"W{k}", strip_id(w.get("text", ""), "W"), w.get("class"), w.get("severity")))
        else:
            m = re.match(r"^(W\d+)[:.]", str(w))
            tags = re.findall(r"\[([a-z-]+)\]", str(w))
            out.append((m.group(1) if m else f"W{k}", strip_id(w, "W"),
                        next((t for t in tags if t.startswith("needs-")), None),
                        next((t for t in tags if t in ("major", "minor")), None)))
    return out


def question_rows(rec):
    out = []
    for k, q in enumerate(rec.get("questions") or [], 1):
        m = re.match(r"^(Q\d+)[:.]", str(q))
        out.append((m.group(1) if m else f"Q{k}", strip_id(q, "Q")))
    return out


def cmd_plan(a):
    d = os.path.abspath(a.paper)
    out = rdir(d, a.round)
    rec = read_json(os.path.join(out, "review.json"))
    if not isinstance(rec, dict):
        S.die(f"no review.json in {out}: run `researchrsi review check` first")
    path = os.path.join(out, "rebuttal-plan.json")
    if os.path.exists(path) and not a.force:
        print(f"exists: {path} (edit it; --force rewrites it from the review)")
        return 0
    tasks, writing = [], []
    for wid, text, cls, sev in weakness_rows(rec):
        if cls in ("needs-writing", "needs-clarification"):
            writing.append({"id": wid, "severity": sev, "concern": text,
                            "response": "rewrite" if cls == "needs-writing" else "clarify",
                            "plan": "<what changes in which section>", "owner": "paper-enhancer"})
        else:
            tasks.append({"id": f"T{len(tasks) + 1}", "weaknesses": [wid], "severity": sev, "concern": text,
                          "experiment": "<what to run on C_best>", "data": "<which data and split>",
                          "resolves_if": "<the result that would answer the concern>", "status": "open",
                          "results": None})
    questions = [{"id": qid, "text": text, "answer_by": "<a task id, or writing>"} for qid, text in question_rows(rec)]
    plan = {"round": a.round, "rating": rec.get("rating"), "threshold": rec.get("threshold"), "tasks": tasks,
            "writing": writing, "questions": questions}
    write(path, json.dumps(plan, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {path}: {len(tasks)} task(s) for the rebuttal-coder, {len(writing)} writing row(s) for the paper "
          f"enhancer, {len(questions)} question(s); fill the <...> fields, then `researchrsi rebuttal check`")
    return 0


def results_path(cfg, p):
    """Where the state looks for a task's results: relative paths are resolved against the project root."""
    return S.resolve(cfg, p) if cfg else os.path.abspath(p)


def cmd_check(a):
    d = os.path.abspath(a.paper)
    out = rdir(d, a.round)
    path = os.path.join(out, "rebuttal-plan.json")
    plan = read_json(path)
    if not isinstance(plan, dict):
        S.die(f"no readable rebuttal-plan.json in {out}: run `researchrsi rebuttal plan` first")
    rec = read_json(os.path.join(out, "review.json"), {}) or {}
    _, _, cfg = session(a)
    P, W = [], []
    tasks = plan.get("tasks") if isinstance(plan.get("tasks"), list) else []
    writing = plan.get("writing") if isinstance(plan.get("writing"), list) else []
    if not isinstance(plan.get("tasks"), list):
        P.append("\"tasks\" must be a list")
    if not tasks and not writing:
        P.append("no experiment task and no writing row: every weakness of the review needs a row (Sec. 3.5)")
    elif not tasks:
        W.append("no experiment task: N_t = 0, so the paper enhancer answers the review in writing alone (Sec. 3.5)")
    covered = {}
    for t in tasks:
        if not isinstance(t, dict):
            P.append("a task is not a JSON object")
            continue
        tid = t.get("id") or "?"
        for wid in t.get("weaknesses") or []:
            covered.setdefault(wid, []).append(tid)
        for key in ("concern", "experiment", "resolves_if"):
            if not isinstance(t.get(key), str) or PLACEHOLDER.search(t.get(key)):
                P.append(f"{tid}: '{key}' is empty or a placeholder")
        if t.get("status") not in STATUSES:
            P.append(f"{tid}: status must be one of {', '.join(STATUSES)}")
        if t.get("status") == "done":
            res = t.get("results")
            if not isinstance(res, str) or not res.strip():
                P.append(f"{tid}: done, but 'results' names no results file")
            elif not os.path.exists(results_path(cfg, res)):
                extra = " (it exists relative to the paper folder; the state resolves it against the project root)" \
                    if os.path.exists(os.path.join(d, res)) else ""
                P.append(f"{tid}: results file not found: {res}{extra}")
        elif a.require_done:
            P.append(f"{tid}: status {t.get('status')}")
    for r in writing:
        if not isinstance(r, dict):
            P.append("a writing row is not a JSON object")
            continue
        wid = r.get("id") or "?"
        covered.setdefault(wid, []).append("writing")
        if r.get("response") not in RESPONSES:
            P.append(f"{wid}: response must be one of {', '.join(RESPONSES)}")
        plan_text = r.get("plan") if isinstance(r.get("plan"), str) else ""
        if PLACEHOLDER.search(plan_text):
            P.append(f"{wid}: plan is empty or a placeholder")
        if r.get("response") == "decline":
            if len(plan_text) < 20:
                P.append(f"{wid}: a decline gives its reason in the plan")
            if r.get("severity") == "major":
                W.append(f"{wid}: a major weakness is declined; the meta-reviewer will weigh the reason")
    for wid, _, _, _ in weakness_rows(rec):
        rows = covered.get(wid, [])
        if not rows:
            P.append(f"{wid} from the review has no row in the plan (a task's 'weaknesses' or a writing row)")
        elif len(rows) > 1:
            W.append(f"{wid} has {len(rows)} rows ({', '.join(rows)})")
    task_ids = {t.get("id") for t in tasks if isinstance(t, dict)}
    answered = {q.get("id"): q.get("answer_by") for q in plan.get("questions") or [] if isinstance(q, dict)}
    for qid, _ in question_rows(rec):
        by = answered.get(qid)
        if by is None:
            P.append(f"{qid} from the review is not in the plan's questions")
        elif by != "writing" and by not in task_ids:
            P.append(f"{qid}: answer_by must be a task id or 'writing', not {by!r}")
    for p in P:
        print(f"problem  {p}")
    for w in W:
        print(f"warning  {w}")
    done = sum(isinstance(t, dict) and t.get("status") == "done" for t in tasks)
    print(f"{done}/{len(tasks)} task(s) done, {len(writing)} writing row(s); {len(P)} problem(s), {len(W)} warning(s)")
    return 1 if P else 0


def add_parsers(sub):
    top = sub.add_parser("rebuttal", help="rebuttal plan: one row per weakness (plan, check)", description=__doc__,
                         formatter_class=argparse.RawDescriptionHelpFormatter)
    rs = top.add_subparsers(dest="rebuttal_cmd", metavar="<subcommand>")
    rs.required = True
    for name, fn, help_ in (("plan", cmd_plan, "draft rebuttal-plan.json from the review"),
                            ("check", cmd_check, "check the plan; exit 1 on problems")):
        p = rs.add_parser(name, help=help_)
        p.add_argument("--paper", required=True)
        p.add_argument("--round", type=int, required=True)
        p.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the working directory)")
        if name == "plan":
            p.add_argument("--force", action="store_true", help="rewrite an existing plan from the review")
        else:
            p.add_argument("--require-done", action="store_true")
        p.set_defaults(fn=fn)
