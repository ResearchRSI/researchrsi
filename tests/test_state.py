"""Tests of the state machine (gs/state.py): a dry run through every stage with the paper's defaults (ScientistTwo,
App. A.2), using fake limitation sets, novelty files, idea cards, experiment folders, validation records, compare
files, papers and reviews (no GPU, no LaTeX); then each branch of the loop and each evidence rule on its own."""
from pathlib import Path
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN)
sys.path.insert(0, os.path.join(PLUGIN, "tools"))

from gs import stages, state  # noqa: E402
import make_release_scan  # noqa: E402

PLACEHOLDER = re.compile(r"<[A-Za-z][^>\n]*>")
NEXT_KEYS = {"schema", "session", "stage", "step", "question", "round", "max_rounds", "successes", "orchestrator",
             "allowed_agents", "reviewer_personas", "instructions", "commands", "pending", "must_produce",
             "gate_open", "problems", "warnings", "budget", "can_advance", "stop_allowed"}
# App. A.2 of the paper, and the one default the paper does not state (n_seed = N0 + K * N_e).
A2 = {"max_limitation_rounds": 16, "novelty_refs": 2, "n0": 2, "n_evolved": 1, "n_explore": 1, "max_rounds": 3,
      "target_successes": 4, "engineer_budget": 2, "max_ablation_refines": 1, "max_review_rounds": 2,
      "review_threshold": 8, "max_meta_refines": 1, "paper_format": "iclr2025", "n_seed": 5, "n_ablation_plans": 5}


def write(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def dump_json(p, obj):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def q(*names):
    return [stages.qualified(n) for n in names]


class Project:
    """A temporary project with helpers that write the files the loop's agents and scripts would write."""

    def __init__(self, session="research/st/toy"):
        self.tmp = tempfile.mkdtemp(prefix="gs-tests-")
        self.root = os.path.realpath(os.path.join(self.tmp, "proj"))
        os.makedirs(self.root)
        self.session = session
        self.env = dict(os.environ, PYTHONPATH=PLUGIN + os.pathsep + os.environ.get("PYTHONPATH", ""),
                        GS_STATE=os.path.join(self.tmp, "hook-state"))
        self.n = 0

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @property
    def d(self):
        return os.path.join(self.root, *self.session.split("/")) if self.session else os.path.join(self.root, ".researchrsi")

    def gs(self, *args, cwd=None):
        argv = [str(x) for x in args] + (["--session", self.session] if self.session else [])
        r = subprocess.run([sys.executable, "-m", "gs.cli"] + argv, cwd=cwd or self.root, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=self.env)
        r.out = r.stdout + r.stderr
        return r

    def raw(self, *args):
        """A gs command without --session (for tools that find the session themselves)."""
        r = subprocess.run([sys.executable, "-m", "gs.cli"] + [str(x) for x in args], cwd=self.root,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=self.env)
        if r.returncode != 0:
            raise AssertionError(f"gs {' '.join(map(str, args))} failed:\n{r.stdout + r.stderr}")
        return r

    def seal(self):
        """What `researchrsi exp seal` leaves behind for the state: the hooks' card, locked, with the sealed split."""
        write(self.path(".researchrsi", "task_card.json"), json.dumps({"schema": 1, "locked": True, "sealed": ["sealed/test.csv"]}))

    def must(self, *args):
        r = self.gs(*args)
        if r.returncode != 0:
            raise AssertionError(f"gs {' '.join(map(str, args))} failed:\n{r.out}")
        return r

    def state(self):
        return load_json(os.path.join(self.d, "state.json"))

    def config(self):
        return load_json(os.path.join(self.d, "config.json"))

    def set_state(self, s):
        dump_json(os.path.join(self.d, "state.json"), s)

    def figure_team(self, on):
        """The loop tests use stub papers; the figure team's gate has its own tests (test_figteam.py)."""
        cfg = self.config()
        cfg["figure_team"] = on
        dump_json(os.path.join(self.d, "config.json"), cfg)

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def next(self):
        return json.loads(self.must("next", "--json").stdout)

    def uniq(self, name):
        self.n += 1
        return f"{name}-{self.n}"

    # ---- files the agents and scripts write
    def json_file(self, rel, obj):
        write(self.path(*rel.split("/")), obj if isinstance(obj, str) else json.dumps(obj))
        return rel

    def exp_folder(self, name, supports=True, gates=None, hours=None, values=None):
        rel = f"research/experiments/{name}"
        e = self.path(*rel.split("/"))
        v = {"claims": {"C1": {"verdict": "supports" if supports else "inconclusive", "status": "confirmatory"}}}
        write(os.path.join(e, "analysis", "verdicts.json"), json.dumps(v))
        for exp, hist in (gates or {}).items():
            write(os.path.join(e, "gates", f"{exp}.json"),
                  json.dumps([{"experiment": exp, "result": r, "when": "t"} for r in hist]))
        if hours:
            write(os.path.join(e, "ledger.csv"),
                  "run,attempt,state,hours,cost\n" + "".join(f"r{i},1,done,{h},{h}\n" for i, h in enumerate(hours)))
        runs = []
        for i, x in enumerate(values or []):
            write(os.path.join(e, "runs", f"s{i}", "metrics.json"), json.dumps({"dice": x}))
            runs.append(f"{rel}/runs/s{i}")
        return rel, runs

    def metric(self, run):
        p = self.path(*run.split("/"))
        return load_json(os.path.join(p, "metrics.json") if os.path.isdir(p) else p)["dice"]

    def compare(self, base_runs, cand_runs, gain=None, **extra):
        """A compare.json as `researchrsi stats compare` writes it; gain defaults to the true mean difference."""
        b = [self.metric(r) for r in base_runs]
        c = [self.metric(r) for r in cand_runs]
        diff = sum(c) / len(c) - sum(b) / len(b)
        rec = {"metric": "dice", "baseline_runs": base_runs, "candidate_runs": cand_runs,
               "gain": diff if gain is None else gain, "ci": [-1.0, 1.0]}
        rec.update(extra)
        return self.json_file(f"compare/{self.uniq('cmp')}.json", rec)

    def validate(self, folder, status="pass"):
        ev = {"experiments": folder, "status": status}
        ev["checks" if status == "pass" else "violations"] = ["evaluation protocol unchanged", "no test-set use"]
        return self.gs("validate", "--experiments", folder, "--status", status,
                       "--evidence", self.json_file(f"validation/{self.uniq('v')}.json", ev))

    def card(self, cid, **fm):
        rel = f"research/ideas/toy/cards/{cid}.md"
        lines = "".join(f"{k}: {v}\n" for k, v in fm.items())
        write(self.path(*rel.split("/")), f"---\nid: {cid}\n{lines}---\n# {cid}\n")
        return rel

    def novelty(self, cid, score, refs=2, **extra):
        rec = {"idea": cid, "score": score, "references": [f"ref{i}" for i in range(refs)]}
        rec.update(extra)
        return self.json_file(f"novelty/{cid}-{self.uniq('n')}.json", rec)

    def limitations(self, n):
        return self.json_file(f"limitations/{self.uniq('round')}.json",
                              {"limitations": [{"id": f"L{i}", "text": "x"} for i in range(n)]})

    def verify(self, rnd, verdict, feedback="L3 is missing"):
        rec = {"round": rnd, "verdict": verdict}
        if feedback:
            rec["feedback"] = feedback
        return self.json_file(f"limitations/{self.uniq('verify')}.json", rec)

    def finals(self):
        """Record ok sealed-split evaluations of the baseline and the current best, as `researchrsi exp final` would."""
        st = self.state()
        if not st.get("best"):
            return
        try:
            card = json.loads(read(os.path.join(self.root, ".researchrsi", "task_card.json")))
        except (OSError, ValueError):
            card = {}
        reg = os.path.join(self.root, card.get("registry") or ".researchrsi/final.jsonl")
        os.makedirs(os.path.dirname(reg), exist_ok=True)
        with open(reg, "a", encoding="utf-8") as f:
            for idea, exps in (("baseline", st["baseline"].get("experiments")),
                               (st["best"]["idea"], st["best"]["experiments"])):
                f.write(json.dumps({"idea": idea, "experiments": exps, "split": "test", "status": "ok",
                                    "metrics": {"acc": 0.5}}) + "\n")

    def paper_folder(self, version, rounds=None, fmt="iclr2025", finals=True):
        if finals:
            self.finals()
        p = self.path("paper", version)
        write(os.path.join(p, "paper.json"), json.dumps({"name": "Toy", "format": fmt}))
        write(os.path.join(p, "Toy.pdf"), "%PDF-1.4 fake\n")
        for n, rating in (rounds or {}).items():
            self.review(version, n, rating)
        return f"paper/{version}"

    def review(self, version, n, rating, **drop):
        rec = {"rating": rating, "strengths": ["S1"], "weaknesses": [{"id": "W1"}], "questions": ["Q1"]}
        for k in drop:
            rec.pop(k, None)
        write(self.path("paper", version, "reviews", f"round-{n}", "review.json"), json.dumps(rec))

    def rebuttal_plan(self, version, n, statuses):
        tasks = []
        for i, s in enumerate(statuses):
            res = self.json_file(f"rebuttal/t{i}.json", {"result": 1}) if s == "done" else None
            tasks.append({"id": f"T{i}", "status": s, "results": res})
        write(self.path("paper", version, "reviews", f"round-{n}", "rebuttal-plan.json"), json.dumps({"tasks": tasks}))

    def fill_card(self, keep=()):
        """Fill every placeholder except those inside the sections named in keep."""
        p = os.path.join(self.d, "task_card.md")
        parts = re.split(r"(?m)^(?=## )", read(p))
        out = []
        for part in parts:
            head = part.splitlines()[0] if part else ""
            if not any(head.startswith(f"## {k}") for k in keep):
                part = PLACEHOLDER.sub("filled", part)
            out.append(part)
        s = "".join(out)
        s = s.replace("- Sealed test (held by the evaluator, never read by the agent): filled",
                      "- Sealed test (held by the evaluator, never read by the agent): `sealed/test.csv`")
        s = s.replace("- Wall-clock limit: filled", "- Wall-clock limit: 2 days (p < 0.05 is the test level)")
        s = s.replace("- Evaluation script and metric (protected): filled",
                      "- Evaluation script and metric (protected): `eval.py`")
        write(p, s)


class Flow:
    """Steps through the loop with real commands; each helper leaves the session where the next one expects it."""

    BASE = (0.70, 0.72)       # E_base on the subset
    SOTA = 0.75               # the original SOTA result reported in G
    WIN = (0.80, 0.82)
    LOSE = (0.60, 0.62)

    def init(self, *extra):
        extra = extra if "--max-rounds" in extra else ("--max-rounds", "4", *extra)
        extra = extra if "--mode" in extra else ("--mode", "scientisttwo", *extra)
        r = self.p.gs("init", "--problem", "Segment toy tumors with few labels", *extra)
        self.assertEqual(r.returncode, 0, r.out)
        self.p.figure_team(False)

    def to_limitations(self, *extra):
        self.init(*extra)
        self.p.fill_card()
        self.p.seal()
        self.p.must("advance")

    def to_seeds(self, *extra):
        self.to_limitations(*extra)
        self.p.must("limitations", "extract", "--file", self.p.limitations(3))
        self.p.must("limitations", "verify", "--verdict", "sufficient", "--evidence", self.p.verify(1, "sufficient"))
        self.p.must("advance")

    def add_seeds(self, scores):
        """h0 with the first score, then seeds S1.. with the rest."""
        p = self.p
        p.must("idea", "add", "h0", "--card", p.card("h0"), "--source", "initial", "--novelty", p.novelty("h0", scores[0]))
        for k, s in enumerate(scores[1:], 1):
            p.must("idea", "add", f"S{k}", "--card", p.card(f"S{k}"), "--source", "seed",
                   "--novelty", p.novelty(f"S{k}", s))

    def record_baseline(self):
        p = self.p
        self.e_base, self.base_runs = p.exp_folder("baseline", gates={"E1": ["pass"]}, values=self.BASE)
        self.sota = p.json_file("sota.json", {"dice": self.SOTA, "source": "Table 2 of G"})
        p.must("baseline", "--experiments", self.e_base, "--sota", self.sota)

    def to_evaluate(self, *extra, scores=(2, 5, 4, 3.5, 3, 2.5)):
        self.to_seeds(*extra)
        self.add_seeds(scores)
        self.p.must("advance")
        self.record_baseline()
        self.p.must("advance")

    def step_idea(self, iid, phase, label, good_values=True, folder=None, supports=None, compare=True):
        """One A_Coder step: an experiments folder with runs, the validation filter, and the critic's label."""
        p = self.p
        vals = self.WIN if good_values else self.LOSE
        e, runs = p.exp_folder(folder or p.uniq(f"{iid}-{phase}"), supports=label == "Good" if supports is None
                               else supports, values=vals)
        p.must("validate", "--experiments", e, "--status", "pass", "--evidence", p.json_file(
            f"validation/{p.uniq('v')}.json", {"experiments": e, "status": "pass", "checks": ["protocol"]}))
        args = ["idea", "label", iid, "--phase", phase, "--label", label, "--reason", "critic", "--experiments", e]
        if label == "Good" and compare:
            base = self.base_runs if phase == "subset" else [self.sota]
            args += ["--evidence", p.compare(base, runs)]
        return p.gs(*args), e, runs

    def good(self, iid):
        for phase in ("subset", "full"):
            r, e, runs = self.step_idea(iid, phase, "Good")
            self.assertEqual(r.returncode, 0, r.out)
        return e, runs

    def bad(self, iid):
        r, e, _ = self.step_idea(iid, "subset", "Bad", good_values=False)
        self.assertEqual(r.returncode, 0, r.out)
        return e

    def evolve(self, iid):
        """The idea-evolver's card cites every finished trace with its final label."""
        st = self.p.state()
        traces = "; ".join(f"{i}={state.final_label(x)}" for i, x in st["ideas"].items() if state.final_label(x))
        self.p.must("idea", "add", iid, "--card", self.p.card(iid, evolved_from=traces), "--source", "evolved")
        self.p.must("advance")

    def select(self, iid):
        p = self.p
        ev = p.json_file("selection.json", {"best": iid, "candidates": state.successes(p.state()), "reason": "best"})
        p.must("select", iid, "--evidence", ev, "--commit", "abc123")

    def to_ablate(self, *extra):
        """One seed, Good on the full set, selected: the session enters ablate with best I01 v0."""
        self.to_evaluate("--n0", "1", "--n-seed", "1", "--target-successes", "1", *extra, scores=(3,))
        self.best_e, self.best_runs = self.good("h0")
        self.p.must("advance")
        self.select("h0")
        self.p.must("advance")

    def plan(self, n=5):
        return self.p.gs("ablation", "plan", "--file", self.p.json_file(f"plans/{self.p.uniq('plans')}.json",
                                                                      {"plans": [f"P{i}" for i in range(n)]}))

    def ablation_label(self, label):
        e, _ = self.p.exp_folder(self.p.uniq("ablation"))
        return self.p.gs("ablation", "label", "--label", label, "--reason", "breakdown", "--experiments", e)

    def h_new(self, values, status="pass", compare=True, against=None):
        """The Full-Set Engineer's h_new, its validation, and Result Comparison against the current best."""
        p = self.p
        e, runs = p.exp_folder(p.uniq("hnew"), values=values)
        p.validate(e, status)
        best = p.state()["best"]
        base = against or [f"{best['experiments']}/runs/s0", f"{best['experiments']}/runs/s1"]
        args = ["refine", "--experiments", e, "--card", p.card(p.uniq("hnew")), "--commit", "fff"]
        if compare:
            args += ["--evidence", p.compare(base, runs)]
        return p.gs(*args), e

    def to_meta(self, rating=8):
        self.to_ablate()
        self.plan()
        self.p.must(*self.ablation_label_args("Good"))
        self.p.must("advance")
        v = self.p.paper_folder(self.p.uniq("v"))
        self.p.must("paper", "register", "--dir", v)
        self.p.must("advance")
        self.p.review(v.split("/")[1], 1, rating)
        self.p.must("review", "record", "--round", "1", "--paper", v)
        self.p.must("advance")
        return v

    def ablation_label_args(self, label):
        e, _ = self.p.exp_folder(self.p.uniq("ablation"))
        return ("ablation", "label", "--label", label, "--reason", "breakdown", "--experiments", e)

    def meta_file(self, verdict, rounds=(1,), **extra):
        rec = {"verdict": verdict, "review_rounds": list(rounds), "reason": "r", "critique": "the gain is narrow"}
        rec.update(extra)
        return self.p.json_file(f"meta/{self.p.uniq('meta')}.json", rec)


class Base(unittest.TestCase, Flow):
    session = "research/st/t"

    def setUp(self):
        self.p = Project(self.session)

    def tearDown(self):
        self.p.close()

    def refused(self, r, text):
        self.assertNotEqual(r.returncode, 0, r.out)
        self.assertIn(text, r.out)


class DryRun(Base):
    """Every stage once, with the paper's defaults; each step is checked and the failures are listed together."""
    session = "research/st/toy"

    def setUp(self):
        super().setUp()
        self.fails = []
        self.steps = 0

    def ok(self, cond, name, detail=""):
        self.steps += 1
        if not cond:
            self.fails.append(f"{name}\n    {str(detail)[-800:]}")

    def test_full_loop(self):
        p, ok, gs, S = self.p, self.ok, self.p.gs, self.p.state
        r = gs("init", "--problem", "Segment toy tumors with few labels", "--max-rounds", "4", "--mode", "scientisttwo")
        ok(r.returncode == 0, "init", r.out)
        p.figure_team(False)
        cfg = p.config()
        want = {**A2, "max_rounds": 4, "n_seed": 6}             # the dry run pins K = 4 to walk five rounds
        ok({k: cfg[k] for k in A2} == want, "config.json holds the A.2 defaults (K pinned)", {k: cfg[k] for k in A2})
        ok(set(cfg["sources"]) == set(state.DEFAULT_KEYS) | set(state.TEAM_KEYS) and all(cfg["sources"].values()),
           "every default names its source", cfg["sources"])

        # framing
        r = gs("advance")
        ok(r.returncode != 0 and "placeholders" in r.out, "framing gate: placeholders block", r.out)
        p.fill_card()
        r = gs("advance")
        fix = [x["fix"] for x in p.next()["gate_open"] if x["id"] == "framing.seal"]
        ok(r.returncode != 0 and "not sealed" in r.out and fix and fix[0].startswith("researchrsi exp seal --test sealed/test.csv"),
           "framing gate: the test split must be sealed", (r.out, fix))
        write(p.path("sealed", "test.csv"), "x,y\n1,0\n")
        write(p.path("eval.py"), "print('eval')\n")
        r = gs("exp", "seal", "--final-cmd", "python3 eval.py --test {test} --out {out}")
        ok(r.returncode == 0 and load_json(p.path(".researchrsi", "task_card.json"))["locked"]
           and not os.path.exists(p.path("sealed", "test.csv")), "researchrsi exp seal moves the split out and locks the card",
           r.out)
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "limitations", "framing -> limitations", r.out)

        # limitations (Sec. 3.1)
        n = p.next()
        ok(n["allowed_agents"] == q("limitation-extractor", "limitation-verifier")
           and n["question"] == "Can guide novel improvement?", "limitations agents and Table 1 question", n)
        r = gs("limitations", "verify", "--verdict", "sufficient", "--evidence", p.verify(1, "sufficient"))
        ok(r.returncode != 0, "verify before any extraction refused", r.out)
        gs("limitations", "extract", "--file", p.limitations(2))
        r = gs("advance")
        ok(r.returncode != 0 and "verdict" in r.out, "an unverified round blocks", r.out)
        r = gs("limitations", "verify", "--verdict", "insufficient", "--evidence", p.verify(1, "insufficient", None))
        ok(r.returncode != 0 and "feedback" in r.out, "insufficient needs feedback", r.out)
        gs("limitations", "verify", "--verdict", "insufficient", "--evidence", p.verify(1, "insufficient"))
        r = gs("advance")
        ok(r.returncode != 0 and "round 2" in r.out, "insufficient: the extractor runs again", r.out)
        r = gs("limitations", "extract", "--file", p.limitations(2))
        ok(r.returncode != 0 and "adds the missing" in r.out, "a new round must add limitations", r.out)
        gs("limitations", "extract", "--file", p.limitations(3))
        gs("limitations", "verify", "--verdict", "sufficient", "--evidence", p.verify(2, "sufficient"))
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "seeds", "sufficient -> seeds", r.out)

        # seeds (Sec. 3.1)
        r = gs("idea", "add", "S1", "--card", p.card("S1"), "--source", "seed", "--novelty", p.novelty("S1", 5))
        ok(r.returncode != 0 and "h0 first" in r.out, "a seed before h0 refused", r.out)
        r = gs("idea", "add", "h0", "--card", p.card("h0"), "--source", "initial", "--novelty", p.novelty("h0", 2, refs=1))
        ok(r.returncode != 0 and "2 reference papers" in r.out, "novelty with one reference paper refused", r.out)
        r = gs("idea", "add", "h0", "--card", p.card("h0"), "--source", "initial",
               "--novelty", p.novelty("h0", 2, novel=False))
        ok(r.returncode != 0 and "Is it novel?" in r.out, "a not-novel idea refused", r.out)
        r = gs("idea", "add", "h0", "--card", p.card("h0"), "--source", "initial", "--novelty-score", "5")
        ok(r.returncode != 0 and "typed --novelty-score" in r.out, "a typed novelty score refused", r.out)
        r = gs("idea", "add", "E0", "--card", p.card("E0"), "--source", "evolved")
        ok(r.returncode != 0 and "refine" in r.out, "an evolved idea in seeds refused", r.out)
        self.add_seeds((2, 5, 4, 3.5, 3, 2.5))
        ok(sorted(S()["ideas"]) == ["S1", "S2", "S3", "S4", "S5", "h0"] and S()["ideas"]["S1"]["novelty_score"] == 5,
           "h0 and five seeds registered with their scores", S()["ideas"].keys())
        r = gs("idea", "add", "S6", "--card", p.card("S6"), "--source", "seed", "--novelty", p.novelty("S6", 9))
        ok(r.returncode != 0 and "n_seed = 6" in r.out, "a seventh seed refused (n_seed)", r.out)
        r = gs("advance")
        ok(r.returncode == 0 and S()["seed_order"] == ["S1", "S2", "S3", "S4", "S5", "h0"],
           "seeds -> baseline, sorted by novelty", (r.out, S()["seed_order"]))

        # baseline (Sec. 3.2)
        ok(p.next()["allowed_agents"] == q("baseline-coder"), "baseline agent")
        r = gs("advance")
        ok(r.returncode != 0 and "no baseline" in r.out, "baseline needs its folder", r.out)
        e0, _ = p.exp_folder("baseline-bad", gates={"E1": ["pass"], "E2": ["pass", "fail"]})
        gs("baseline", "--experiments", e0)
        r = gs("advance")
        ok(r.returncode != 0 and "E2: fail" in r.out and "SOTA" in r.out, "a failed gate and no SOTA block", r.out)
        self.record_baseline()
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "evaluate" and S()["round"] == 0, "baseline -> evaluate round 0", r.out)
        ok(state.round_ideas(S(), 0) == ["S1", "S2"], "round 0 runs the top N0 = 2 seeds", state.round_ideas(S(), 0))

        # evaluate round 0 (Sec. 3.2): S1 is engineered twice and ends Bad; S2 is Good on subset and full set
        n = p.next()
        ok(n["allowed_agents"] == q("subset-coder", "subset-critic", "subset-engineer", "fullset-coder",
                                    "fullset-critic", "fullset-engineer"), "evaluate agents", n["allowed_agents"])
        ok([(x["id"], x["phase"]) for x in n["pending"]] == [("S1", "subset"), ("S2", "subset")]
           and n["pending"][0]["question"] == "Is it better than the reproduced baseline?", "pending in order", n["pending"])
        e1, _ = p.exp_folder("s1-a", supports=False, values=self.LOSE)
        r = gs("idea", "label", "S1", "--phase", "subset", "--label", "Engineer", "--reason", "lr", "--experiments", e1)
        ok(r.returncode != 0 and "validation filter" in r.out, "a label before the validation filter refused", r.out)
        p.validate(e1)
        r = gs("idea", "label", "S1", "--phase", "subset", "--label", "Engineer", "--reason", "lr", "--experiments", e1)
        ok(r.returncode == 0 and S()["ideas"]["S1"]["engineer_attempts"]["subset"] == 1, "Engineer: attempt 1", r.out)
        r = gs("idea", "label", "S1", "--phase", "subset", "--label", "Engineer", "--reason", "again", "--experiments", e1)
        ok(r.returncode != 0 and "new folder" in r.out, "the engineer's re-run needs a new folder", r.out)
        r, _, _ = self.step_idea("S1", "subset", "Engineer", good_values=False)
        ok(r.returncode == 0 and S()["ideas"]["S1"]["label_subset"] == "Engineer", "Engineer: attempt 2", r.out)
        r, _, _ = self.step_idea("S1", "subset", "Engineer", good_values=False)
        x = S()["ideas"]["S1"]
        ok(r.returncode == 0 and x["label_subset"] == "Bad" and "budget exhausted" in x["reason"]
           and len(x["labels"]["subset"]) == 3, "after N_eng = 2 engineering rounds, Engineer is Bad", (r.out, x))
        r, _, s2runs = self.step_idea("S2", "subset", "Good", compare=False)
        ok(r.returncode != 0 and "compare.json" in r.out, "Good needs compare.json", r.out)
        e2, s2runs = p.exp_folder("s2-sub", supports=True, values=self.WIN)
        p.validate(e2)
        r = gs("idea", "label", "S2", "--phase", "subset", "--label", "Good", "--experiments", e2,
               "--evidence", p.compare([self.sota], s2runs))
        ok(r.returncode != 0 and "reproduced baseline" in r.out, "subset Good compares with E_base, not SOTA", r.out)
        r = gs("idea", "label", "S2", "--phase", "subset", "--label", "Good", "--experiments", e2,
               "--evidence", p.compare(self.base_runs, s2runs))
        ok(r.returncode == 0 and S()["ideas"]["S2"]["label_subset"] == "Good", "subset Good", r.out)
        r = gs("advance")
        ok(r.returncode != 0 and "full label pending" in r.out, "subset Good needs the full-set label", r.out)
        ok(p.next()["pending"][0]["question"] == "Is it better than the original SOTA result?", "full-set question")
        r = gs("idea", "label", "S2", "--phase", "full", "--label", "Good", "--experiments", e2,
               "--evidence", p.compare(self.base_runs, s2runs))
        ok(r.returncode != 0 and "own folder" in r.out, "the full-set run needs its own folder", r.out)
        e3, s3runs = p.exp_folder("s2-full", values=self.WIN)
        p.validate(e3)
        r = gs("idea", "label", "S2", "--phase", "full", "--label", "Good", "--experiments", e3,
               "--evidence", p.compare(self.base_runs, s3runs))
        ok(r.returncode != 0 and "original SOTA" in r.out, "full Good compares with the original SOTA result", r.out)
        r = gs("idea", "label", "S2", "--phase", "full", "--label", "Good", "--experiments", e3,
               "--evidence", p.compare([self.sota], s3runs))
        ok(r.returncode == 0 and state.successes(S()) == ["S2"], "full Good is a success", r.out)
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "refine", "round 0 done -> refine", r.out)

        # refine round 1 (Sec. 3.3): one evolved idea and the next seed
        n = p.next()
        ok(n["allowed_agents"] == q("idea-evolver") and n["question"] == "Idea experiment", "refine agent", n)
        r = gs("advance")
        ok(r.returncode != 0 and "evolved" in r.out, "refine needs an evolved idea", r.out)
        r = gs("idea", "add", "S9", "--card", p.card("S9"), "--source", "seed", "--novelty", p.novelty("S9", 9))
        ok(r.returncode != 0 and "seeds stage" in r.out, "no new seed during refinement", r.out)
        r = gs("idea", "add", "E1", "--card", p.card("E1"), "--source", "evolved")
        ok(r.returncode != 0 and "evolved_from" in r.out, "an evolved card names its traces", r.out)
        r = gs("idea", "add", "E1", "--card", p.card("E1", evolved_from="S1=Good"), "--source", "evolved")
        ok(r.returncode != 0 and "recorded trace is Bad" in r.out, "the traces match the recorded labels", r.out)
        r = gs("idea", "add", "E1", "--card", p.card("E1", evolved_from="S1=Bad; S2=Good"), "--source", "evolved")
        ok(r.returncode == 0 and S()["ideas"]["E1"]["evolved_from"] == ["S1=Bad", "S2=Good"], "E1 from S1 and S2", r.out)
        r = gs("idea", "add", "E1b", "--card", p.card("E1b", evolved_from="S2=Good"), "--source", "evolved")
        ok(r.returncode != 0 and "N_k = 1" in r.out, "a second evolved idea refused (N_k = 1)", r.out)
        r = gs("advance")
        ok(r.returncode == 0 and S()["round"] == 1 and state.round_ideas(S(), 1) == ["E1", "S3"],
           "round 1 = 1 evolved + the next seed by novelty", state.round_ideas(S(), 1))
        self.good("E1")
        self.good("S3")
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "refine" and len(state.successes(S())) == 3, "3 successes -> refine", r.out)
        self.evolve("E2")
        ok(state.round_ideas(S(), 2) == ["E2", "S4"], "round 2 = E2 + S4", state.round_ideas(S(), 2))
        self.good("E2")
        n = p.next()
        ok(n["can_advance"] and n["successes"] == {"count": 4, "target": 4}, "S = 4 reached with S4 still pending", n)
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "select" and "S4 left unfinished" in read(os.path.join(p.d, "log.md")),
           "early stop at 4 successes -> select", r.out)

        # select (Sec. 3.3)
        ok(p.next()["allowed_agents"] == q("selector"), "select agent")
        r = gs("advance")
        ok(r.returncode != 0 and "selector" in r.out, "select needs the selector's choice", r.out)
        r = gs("select", "S1", "--evidence", p.json_file("sel0.json", {"best": "S1", "candidates": ["S1"]}))
        ok(r.returncode != 0 and "not a full-set Good" in r.out, "select refuses a Bad idea", r.out)
        r = gs("select", "S2", "--evidence", p.json_file("sel1.json", {"best": "S2", "candidates": ["S2", "E1", "S3"]}))
        ok(r.returncode != 0 and "missing E2" in r.out, "the selector compares every success", r.out)
        r = gs("select", "S2", "--commit", "abc", "--evidence",
               p.json_file("sel2.json", {"best": "S2", "candidates": ["S2", "E1", "S3", "E2"]}))
        ok(r.returncode == 0 and S()["best"]["experiments"] == e3, "the best is S2 with its full-set folder", r.out)
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "ablate", "select -> ablate", r.out)

        # ablate (Sec. 3.4): Refine, h_new strictly superior and kept, ablations planned again
        n = p.next()
        ok(n["allowed_agents"] == q("ablation-planner", "ablation-coder", "ablation-critic", "fullset-engineer",
                                    "fullset-coder", "result-comparison")
           and n["question"] == "Is the component breakdown clean?", "ablate agents", n["allowed_agents"])
        r = self.ablation_label("Good")
        ok(r.returncode != 0 and "plans" in r.out, "a label before the plans refused", r.out)
        self.plan(5)
        r = gs("advance")
        ok(r.returncode != 0 and "ablation-critic" in r.out, "ablate needs the critic's label", r.out)
        self.ablation_label("Refine")
        r = gs("advance")
        ok(r.returncode != 0 and "h_new" in r.out, "Refine: h_new pending", r.out)
        e_new, new_runs = p.exp_folder("hnew-abl", values=(0.86, 0.88))
        cmp_ = p.compare([f"{e3}/runs/s0", f"{e3}/runs/s1"], new_runs)
        r = gs("refine", "--experiments", e_new, "--card", p.card("S2b"), "--evidence", cmp_, "--gain", "0.3")
        ok(r.returncode != 0 and "typed --gain" in r.out, "a typed gain refused", r.out)
        r = gs("refine", "--experiments", e_new, "--card", p.card("S2b"), "--evidence", cmp_, "--outcome", "kept")
        ok(r.returncode != 0 and "typed --outcome" in r.out, "a typed outcome refused", r.out)
        r = gs("refine", "--experiments", e_new, "--card", p.card("S2b"), "--evidence", cmp_)
        ok(r.returncode != 0 and "validation filter" in r.out, "h_new needs the validation filter", r.out)
        p.validate(e_new)
        r = gs("refine", "--experiments", e_new, "--card", p.card("S2b"),
               "--evidence", p.compare(self.base_runs, new_runs))
        ok(r.returncode != 0 and "current best" in r.out, "Result Comparison is against the current best", r.out)
        r = gs("refine", "--experiments", e_new, "--card", p.card("S2b"), "--commit", "f1", "--evidence", cmp_)
        b = S()["best"]
        ok(r.returncode == 0 and "kept" in r.out and b["version"] == 1 and b["experiments"] == e_new
           and abs(b["gain_over_previous"] - 0.06) < 1e-9, "strictly superior h_new replaces the best", (r.out, b))
        r = gs("advance")
        ok(r.returncode != 0 and "no ablation plan for the current best (version 1)" in r.out,
           "an update re-runs ablation planning", r.out)
        self.plan(3)
        ok(any("fewer than n_ablation_plans" in w["text"] for w in p.next()["warnings"]), "fewer than N_p plans warns")
        self.ablation_label("Refine")
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "draft", "N_abl = 1 refinement used: Refine again goes to draft", r.out)

        # draft (Sec. 3.5)
        ok(p.next()["allowed_agents"] == q("drafter"), "draft agent")
        bad = p.paper_folder("toy-neurips", fmt="neurips2025")
        r = gs("paper", "register", "--dir", bad)
        ok(r.returncode != 0 and "iclr2025" in r.out, "a paper not in the ICLR 2025 format refused", r.out)
        v1 = p.paper_folder("toy-v1")
        r = gs("paper", "register", "--dir", v1)
        ok(r.returncode == 0 and load_json(p.path(v1, "paper.json"))["review_threshold"] == 8, "paper registered", r.out)
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "review", "draft -> review", r.out)

        # review and rebuttal (Sec. 3.5): 6 then 7 after the rebuttal; N_peer = 2 rounds end the cycle
        ok(p.next()["allowed_agents"] == q("peer-reviewer", "rebuttal-planner", "rebuttal-coder", "paper-enhancer"),
           "review agents")
        p.review("toy-v1", 1, 6, questions=True)
        r = gs("review", "record", "--round", "1", "--paper", v1)
        ok(r.returncode != 0 and "questions" in r.out, "a review lists strengths, weaknesses and questions", r.out)
        p.review("toy-v1", 1, 6)
        r = gs("review", "record", "--round", "2", "--paper", v1)
        ok(r.returncode != 0 and "out of order" in r.out, "review rounds in order", r.out)
        r = gs("review", "record", "--round", "1", "--paper", v1)
        ok(r.returncode == 0 and S()["review"]["scores"] == [6], "review round 1: 6", r.out)
        r = gs("advance")
        ok(r.returncode != 0 and "no rebuttal plan" in r.out, "below 8: the rebuttal runs", r.out)
        p.rebuttal_plan("toy-v1", 1, ["done", "open"])
        r = gs("advance")
        ok(r.returncode != 0 and "1/2 tasks done" in r.out, "every rebuttal task runs", r.out)
        p.rebuttal_plan("toy-v1", 1, ["done", "done"])
        r = gs("advance")
        ok(r.returncode != 0 and "paper-enhancer" in r.out, "the enhanced paper is registered", r.out)
        v2 = p.paper_folder("toy-v2")
        gs("paper", "register", "--dir", v2)
        r = gs("advance")
        ok(r.returncode != 0 and "review round 2 not recorded" in r.out, "the enhanced paper is reviewed again", r.out)
        p.review("toy-v2", 2, 7)
        r = gs("review", "record", "--round", "2", "--paper", v2)
        ok(r.returncode == 0 and S()["review"]["scores"] == [6, 7], "review round 2: 7", r.out)
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "meta", "N_peer = 2 rounds used -> meta", r.out)

        # meta (Sec. 3.6): Refine, h_new kept, so ablation, drafting and review run again
        n = p.next()
        ok(n["allowed_agents"] == q("meta-reviewer", "fullset-engineer", "fullset-coder", "result-comparison")
           and n["question"] == "Does it meet the venue bar?", "meta agents", n)
        r = gs("meta", "--evidence", self.meta_file("Refine", (1, 2), critique="", reason=""))
        ok(r.returncode != 0 and "critique" in r.out, "a Refine carries the meta-critique", r.out)
        gs("meta", "--evidence", self.meta_file("Refine", (1, 2)))
        r = gs("advance")
        ok(r.returncode != 0 and "meta-critique" in r.out, "meta Refine: h_new pending", r.out)
        r, _ = self.h_new((0.90, 0.92))
        ok(r.returncode == 0 and "kept" in r.out and S()["best"]["version"] == 2, "meta h_new kept", r.out)
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "ablate", "kept -> ablate again", r.out)
        r = gs("advance")
        ok(r.returncode != 0 and "version 2" in r.out, "the new best is ablated", r.out)
        self.plan()
        self.ablation_label("Good")
        gs("advance")
        r = gs("advance")
        ok(S()["stage"] == "draft" and r.returncode != 0 and "no paper registered" in r.out, "re-drafting", r.out)
        v3 = p.paper_folder("toy-v3")
        gs("paper", "register", "--dir", v3)
        gs("advance")
        ok(S()["review"]["scores"] == [] and S()["review_history"][0]["scores"] == [6, 7], "a new review cycle")
        p.review("toy-v3", 1, 8)
        gs("review", "record", "--round", "1", "--paper", v3)
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "meta", "8 meets the threshold -> meta", r.out)
        r = gs("advance")
        ok(r.returncode != 0 and "for the current paper" in r.out, "meta needs a verdict for the new paper", r.out)
        gs("meta", "--evidence", self.meta_file("Accept"))
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "audit", "Accept -> audit", r.out)

        # audit (Sec. 4.2)
        n = p.next()
        ok(n["allowed_agents"] == q("auditor", "paper-enhancer"), "audit agents", n)
        ok({x["id"] for x in n["gate_open"]} == {f"audit.{i}" for i in state.AUDIT_ITEMS}, "four CoE checks open",
           n["gate_open"])
        for it in state.AUDIT_ITEMS:
            gs("audit", "--item", it, "--status", "pass", "--evidence", p.json_file(f"audit/{it}.json",
                                                                                   {"item": it, "status": "pass"}))
        v4 = p.paper_folder("toy-v4")
        gs("paper", "register", "--dir", v4)
        r = gs("advance")
        ok(r.returncode != 0 and "predates the current paper" in r.out, "a revised paper is audited again", r.out)
        for it in state.AUDIT_ITEMS:
            gs("audit", "--item", it, "--status", "pass", "--evidence", f"audit/{it}.json")
        r = gs("advance")
        ok(r.returncode == 0 and S()["stage"] == "done", "audit -> done", r.out)
        r = gs("status")
        ok("stage done" in r.out and "best: S2 v2" in r.out, "status", r.out)
        self.assertEqual(self.fails, [], f"{len(self.fails)} of {self.steps} steps failed")
        self.assertEqual(self.steps, 103)


class Termination(Base):
    def test_zero_good_after_round_k_stops_the_run(self):
        self.to_evaluate()
        p = self.p
        for k in range(5):                          # rounds 0..K, K = 4
            for i in state.round_ideas(p.state(), k):
                self.bad(i)
            r = p.must("advance")
            if k < 4:
                self.assertEqual(p.state()["stage"], "refine", r.out)
                self.evolve(f"E{k + 1}")
                self.assertEqual(len(state.round_ideas(p.state(), k + 1)), 2)
        s = p.state()
        self.assertEqual(s["stage"], "stopped")
        self.assertEqual(s["round"], 4)
        self.assertEqual(state.unevaluated_seeds(s), [], "n_seed = 6 seeds cover rounds 0..4")
        self.assertIn("terminates the entire process", read(os.path.join(p.d, "log.md")))

    def test_successes_after_round_k_go_to_select(self):
        self.to_evaluate("--max-rounds", "0", scores=(2, 5))
        self.good("S1")
        self.bad("h0")
        self.p.must("advance")
        self.assertEqual(self.p.state()["stage"], "select")


class Limitations(Base):
    def test_max_rounds_end_the_loop(self):
        self.to_limitations("--max-limitation-rounds", "2")
        p = self.p
        for k, n in ((1, 2), (2, 3)):
            p.must("limitations", "extract", "--file", p.limitations(n))
            p.must("limitations", "verify", "--verdict", "insufficient", "--evidence", p.verify(k, "insufficient"))
        self.refused(p.gs("limitations", "extract", "--file", p.limitations(4)), "max_limitation_rounds")
        p.must("advance")
        self.assertEqual(p.state()["stage"], "seeds")

    def test_verify_names_the_round_and_verdict(self):
        self.to_limitations()
        p = self.p
        p.must("limitations", "extract", "--file", p.limitations(2))
        self.refused(p.gs("limitations", "verify", "--verdict", "sufficient", "--evidence", p.verify(2, "sufficient")),
                     "\"round\": 1")
        self.refused(p.gs("limitations", "verify", "--verdict", "sufficient", "--evidence", p.verify(1, "insufficient")),
                     "not sufficient")


class LimitationFiles(Base):
    """The files of `researchrsi ideas limitations add|verify`: evidence.csv rows carry their round, limitations.csv the
    verdicts."""

    def test_csv_forms(self):
        self.to_limitations()
        p = self.p
        ev, ver = "research/ideas/toy/evidence.csv", "research/ideas/toy/limitations.csv"
        head = "id,type,statement,source,location,basis,round\n"
        p.json_file(ev, head + "E1,shown,a,G,T2,table,1\nE2,stated,b,G,S5,text,1\n")
        p.must("limitations", "extract", "--file", ev)
        p.json_file(ver, "round,sufficient,reason,missing,checked\n1,no,too narrow,,x\n")
        self.refused(p.gs("limitations", "verify", "--evidence", ver), "what is missing")
        p.json_file(ver, "round,sufficient,reason,missing,checked\n1,no,too narrow,cost,x\n")
        p.must("limitations", "verify", "--evidence", ver)
        self.refused(p.gs("limitations", "extract", "--file", ev), "adds no limitation in round 2")
        p.json_file(ev, head + "E1,shown,a,G,T2,table,1\nE2,stated,b,G,S5,text,1\nE3,shown,c,G,T4,table,2\n")
        p.must("limitations", "extract", "--file", ev)
        p.json_file(ver, "round,sufficient,reason,missing,checked\n1,no,too narrow,cost,x\n2,yes,covers it,,x\n")
        self.refused(p.gs("limitations", "verify", "--evidence", ver, "--verdict", "insufficient"), "says sufficient")
        p.must("limitations", "verify", "--evidence", ver)
        R = p.state()["limitations"]["rounds"]
        self.assertEqual([(r["count"], r["added"], r["verify"]["verdict"]) for r in R],
                         [(2, 2, "insufficient"), (3, 1, "sufficient")])
        p.must("advance")


    def test_files_of_gs_ideas_limitations(self):
        """End to end with the P4 tool: `researchrsi ideas limitations add|verify` write round-N.json and verify-N.json."""
        self.to_limitations()
        p, ideas = self.p, "research/ideas/toy"
        p.raw("ideas", "init", "--mode", "incremental", ideas)
        p.raw("ideas", "limitations", "add", ideas, "--round", "1", "--statement", "fails on small data",
               "--basis", "shown", "--source", "G", "--location", "Table 2")
        p.must("limitations", "extract", "--file", f"{ideas}/limitations/round-1.json")
        p.raw("ideas", "limitations", "verify", ideas, "--round", "1", "--sufficient", "no", "--reason", "narrow",
               "--missing", "cost")
        p.must("limitations", "verify", "--evidence", f"{ideas}/limitations/verify-1.json")
        p.raw("ideas", "limitations", "add", ideas, "--round", "2", "--statement", "slow", "--basis", "stated",
               "--source", "G", "--location", "Sec. 5")
        p.must("limitations", "extract", "--file", f"{ideas}/limitations/round-2.json")
        p.raw("ideas", "limitations", "verify", ideas, "--round", "2", "--sufficient", "yes", "--reason", "covers it")
        p.must("limitations", "verify", "--evidence", f"{ideas}/limitations/verify-2.json")
        self.assertEqual([r["count"] for r in p.state()["limitations"]["rounds"]], [1, 2])
        p.must("advance")


class Seeds(Base):
    def test_novelty_from_the_card(self):
        """`researchrsi novelty apply` writes novelty_score and novelty_report into the card; idea add reads them."""
        self.to_seeds()
        p = self.p
        c = p.card("h0", novelty="checked-partial", novelty_score=4, novelty_report="novelty/h0/report.md")
        self.refused(p.gs("idea", "add", "h0", "--card", c, "--source", "initial"), "novelty_report")
        p.json_file("novelty/h0/report.md", "# report\n")
        p.must("idea", "add", "h0", "--card", c, "--source", "initial")
        self.assertEqual(p.state()["ideas"]["h0"]["novelty_score"], 4)
        c = p.card("S1", novelty="already-done", novelty_score=1, novelty_report="novelty/h0/report.md")
        self.refused(p.gs("idea", "add", "S1", "--card", c, "--source", "seed"), "Is it novel?")
        self.refused(p.gs("idea", "add", "S2", "--card", p.card("S2"), "--source", "seed"), "no novelty score")

    def test_lower_novelty_seed_warns(self):
        self.to_seeds()
        self.add_seeds((4, 3))
        self.assertTrue(any("score below h0" in w["text"] for w in self.p.next()["warnings"]))

    def test_dropped_seed_is_skipped_and_the_next_seed_runs(self):
        self.to_seeds()
        self.add_seeds((2, 5, 4, 3.5, 3, 2.5))
        self.p.must("idea", "drop", "S2", "--reason", "duplicate of S1")
        self.refused(self.p.gs("advance"), "5 of 6")
        self.p.must("idea", "add", "S6", "--card", self.p.card("S6"), "--source", "seed",
                    "--novelty", self.p.novelty("S6", 1))
        self.p.must("advance")
        self.record_baseline()
        self.p.must("advance")
        self.assertEqual(state.round_ideas(self.p.state(), 0), ["S1", "S3"])


class Validation(Base):
    def test_validation_fail_discards_the_solution(self):
        self.to_evaluate()
        p = self.p
        e, runs = p.exp_folder("s1-hack", values=self.WIN)
        r = p.validate(e, "fail")
        self.assertEqual(r.returncode, 0, r.out)
        r = p.gs("idea", "label", "S1", "--phase", "subset", "--label", "Good", "--experiments", e,
                 "--evidence", p.compare(self.base_runs, runs))
        self.refused(r, "rule violation")
        self.refused(p.gs("idea", "label", "S1", "--phase", "subset", "--label", "Engineer", "--experiments", e),
                     "rule violation")
        p.must("idea", "label", "S1", "--phase", "subset", "--label", "Bad", "--reason", "reads the test set",
               "--experiments", e)
        self.assertEqual(p.state()["ideas"]["S1"]["label_subset"], "Bad")

    def test_validation_evidence_rules(self):
        self.to_evaluate()
        p = self.p
        e, _ = p.exp_folder("s1-x")
        other, _ = p.exp_folder("s1-y")
        ev = p.json_file("v1.json", {"experiments": other, "status": "pass", "checks": ["x"]})
        self.refused(p.gs("validate", "--experiments", e, "--status", "pass", "--evidence", ev), "does not name")
        ev = p.json_file("v2.json", {"experiments": e, "status": "pass"})
        self.refused(p.gs("validate", "--experiments", e, "--status", "pass", "--evidence", ev), "checks")
        ev = p.json_file("v3.json", {"experiments": e, "status": "fail"})
        self.refused(p.gs("validate", "--experiments", e, "--status", "fail", "--evidence", ev), "violations")
        ev = p.json_file("v4.json", {"experiments": e, "status": "fail", "violations": ["x"]})
        self.refused(p.gs("validate", "--experiments", e, "--status", "pass", "--evidence", ev), "not pass")

    def test_good_needs_a_supported_claim(self):
        self.to_evaluate()
        r, _, _ = self.step_idea("S1", "subset", "Good", supports=False)
        self.refused(r, "Good refused")

    def test_good_needs_a_positive_gain(self):
        self.to_evaluate()
        r, _, _ = self.step_idea("S1", "subset", "Good", good_values=False, supports=True)
        self.refused(r, "not positive")


class Ablation(Base):
    def test_refine_not_superior_is_discarded(self):
        self.to_ablate()
        p = self.p
        self.plan()
        p.must(*self.ablation_label_args("Refine"))
        r, _ = self.h_new((0.80, 0.82))               # equal to the best: not strictly superior
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("discarded", r.out)
        s = p.state()
        self.assertEqual(s["best"]["version"], 0)
        self.assertEqual(s["best"]["experiments"], self.best_e)
        self.assertEqual(s["refines"][-1]["outcome"], "discarded")
        p.must("advance")
        self.assertEqual(p.state()["stage"], "draft")

    def test_validation_fail_discards_h_new(self):
        self.to_ablate()
        self.plan()
        self.p.must(*self.ablation_label_args("Refine"))
        r, _ = self.h_new((0.95, 0.97), status="fail", compare=False)
        self.assertIn("discarded", r.out)
        self.assertEqual(self.p.state()["best"]["version"], 0)

    def test_good_goes_to_draft_without_refinement(self):
        self.to_ablate()
        self.plan()
        self.p.must(*self.ablation_label_args("Good"))
        self.refused(self.h_new((0.95, 0.97))[0], "no refinement is pending")
        self.p.must("advance")
        self.assertEqual(self.p.state()["stage"], "draft")

    def test_plan_file_needs_plans(self):
        self.to_ablate()
        ev = self.p.json_file("plans/empty.json", {"plans": []})
        self.refused(self.p.gs("ablation", "plan", "--file", ev), "non-empty")

    def test_compare_evidence_rules(self):
        self.to_ablate()
        p = self.p
        self.plan()
        p.must(*self.ablation_label_args("Refine"))
        e, runs = p.exp_folder("hn", values=(0.9,))
        p.validate(e)
        base = [f"{self.best_e}/runs/s0"]
        card = p.card("hn")
        self.refused(p.gs("refine", "--experiments", e, "--card", card,
                          "--evidence", p.compare(base, runs, gain=0.5)), "does not match")
        bad = p.json_file("cmp.md", "gain 0.4 [0.1, 0.7]\n")
        self.refused(p.gs("refine", "--experiments", e, "--card", card, "--evidence", bad), "not JSON")
        missing = p.json_file("cmp-missing.json", {"metric": "dice", "gain": 0.4})
        self.refused(p.gs("refine", "--experiments", e, "--card", card, "--evidence", missing), "missing")
        self.refused(p.gs("refine", "--experiments", e, "--evidence", p.compare(base, runs)), "--card")
        r = p.gs("refine", "--experiments", e, "--card", card, "--evidence",
                 p.compare(base, runs, gain=-(0.9 - 0.80), higher_is_better=False))
        self.assertIn("discarded", r.out)

    def test_lower_is_better_metric_kept(self):
        self.to_ablate()
        p = self.p
        self.plan()
        p.must(*self.ablation_label_args("Refine"))
        e, runs = p.exp_folder("hn", values=(0.5,))
        p.validate(e)
        r = p.gs("refine", "--experiments", e, "--card", p.card("hn"), "--evidence",
                 p.compare([f"{self.best_e}/runs/s0"], runs, gain=0.3, higher_is_better=False))
        self.assertIn("kept", r.out)
        self.assertAlmostEqual(p.state()["best"]["gain_over_previous"], 0.3)


class MetaRefine(Base):
    def test_refine_discarded_keeps_the_previous_outputs(self):
        v = self.to_meta(rating=8)
        p = self.p
        p.must("meta", "--evidence", self.meta_file("Refine"))
        r, _ = self.h_new((0.70, 0.71))
        self.assertIn("discarded", r.out)
        p.must("advance")
        s = p.state()
        self.assertEqual(s["stage"], "audit")
        self.assertEqual(s["review"]["paper"], v)
        self.assertEqual(s["best"]["version"], 0)

    def test_refine_with_no_refinement_left(self):
        self.to_ablate("--max-meta-refines", "0")
        p = self.p
        self.plan()
        p.must(*self.ablation_label_args("Good"))
        p.must("advance")
        v = p.paper_folder("v1", {1: 6})
        p.must("paper", "register", "--dir", v)
        p.must("advance")
        p.must("review", "record", "--round", "1", "--paper", v)
        p.rebuttal_plan("v1", 1, ["done"])
        v2 = p.paper_folder("v2", {2: 7})
        p.must("paper", "register", "--dir", v2)
        p.must("review", "record", "--round", "2", "--paper", v2)
        p.must("advance")
        p.must("meta", "--evidence", self.meta_file("Refine", (1, 2)))
        self.refused(self.h_new((0.95, 0.97))[0], "no refinement is pending")
        p.must("advance")
        self.assertEqual(p.state()["stage"], "audit")

    def test_meta_evidence_rules(self):
        self.to_meta()
        p = self.p
        self.refused(p.gs("meta", "--verdict", "Accept", "--reason", "fine"), "--evidence")
        self.refused(p.gs("meta", "--evidence", self.meta_file("Accept", ())), "at least one review round")
        self.refused(p.gs("meta", "--evidence", self.meta_file("Accept", (3,))), "never recorded")
        self.refused(p.gs("meta", "--verdict", "Accept", "--evidence", self.meta_file("Refine")), "says Refine")
        self.refused(p.gs("meta", "--evidence", self.meta_file("Stop")), "must be one of")
        p.must("meta", "--evidence", self.meta_file("Accept"))
        self.refused(p.gs("meta", "--evidence", self.meta_file("Accept")), "already recorded")
        self.assertEqual(p.state()["meta"]["verdicts"][-1]["rounds"], [1])


class Review(Base):
    def test_draft_needs_sealed_test_scores(self):
        self.to_ablate()
        p = self.p
        self.plan()
        p.must(*self.ablation_label_args("Good"))
        p.must("advance")
        v = p.paper_folder("v1", finals=False)
        p.must("paper", "register", "--dir", v)
        ids = {x["id"] for x in p.next()["gate_open"]}
        best = p.state()["best"]["idea"]
        self.assertTrue({"draft.final.baseline", f"draft.final.{best}"} <= ids, ids)
        self.refused(p.gs("advance"), "sealed test split")
        p.finals()
        p.must("advance")
        self.assertEqual(p.state()["stage"], "review")

    def test_review_rating_on_the_iclr_scale(self):
        self.to_ablate()
        p = self.p
        self.plan()
        p.must(*self.ablation_label_args("Good"))
        p.must("advance")
        v = p.paper_folder("v1", {1: 11})
        r = p.gs("review", "record", "--round", "1", "--paper", v)
        self.refused(r, "draft")
        p.must("paper", "register", "--dir", v)
        p.must("advance")
        self.refused(p.gs("review", "record", "--round", "1", "--paper", v), "1 to 10")
        self.refused(p.gs("review", "record", "--round", "1", "--paper", "paper/none"), "not a registered")

    def test_writing_only_rebuttal_needs_no_task_but_a_new_paper(self):
        """Sec. 3.5: N_t may be 0 when every weakness is about the writing; the enhancer still registers a new paper."""
        self.to_ablate()
        p = self.p
        self.plan()
        p.must(*self.ablation_label_args("Good"))
        p.must("advance")
        v = p.paper_folder("v1", {1: 6})
        p.must("paper", "register", "--dir", v)
        p.must("advance")
        p.must("review", "record", "--round", "1", "--paper", v)
        plan = p.path("paper", "v1", "reviews", "round-1", "rebuttal-plan.json")
        write(plan, json.dumps({"tasks": [], "writing": []}))
        self.refused(p.gs("advance"), "no rebuttal plan with tasks or writing rows")
        row = {"id": "W1", "response": "rewrite", "plan": "<what changes in which section>", "owner": "paper-enhancer"}
        write(plan, json.dumps({"tasks": [], "writing": [row]}))
        self.refused(p.gs("advance"), "W1 have no filled plan")
        row["plan"] = "state the scope of the claim in the abstract"
        write(plan, json.dumps({"tasks": [], "writing": [row]}))
        self.assertIn("review.enhance1", {x["id"] for x in p.next()["gate_open"]})
        self.refused(p.gs("advance"), "paper-enhancer")
        self.refused(p.gs("review", "record", "--round", "2", "--paper", v), "register the enhanced paper first")
        v2 = p.paper_folder("v2", {2: 8})
        p.must("paper", "register", "--dir", v2)
        p.must("review", "record", "--round", "2", "--paper", v2)
        p.must("advance")
        self.assertEqual(p.state()["stage"], "meta")


class Until(Base):
    """`researchrsi run --until STAGE` passes GS_UNTIL down; next, advance and the Stop hook hold the loop there."""

    def setUp(self):
        super().setUp()
        self.init()
        self.p.fill_card()
        s = self.p.state()
        s["stage"] = "audit"
        self.p.set_state(s)

    def test_next_allows_stop_and_advance_holds(self):
        self.p.env["GS_UNTIL"] = "review"
        n = json.loads(self.p.gs("next", "--json").stdout)
        self.assertTrue(n["stop_allowed"])
        self.assertFalse(n["can_advance"])
        self.assertEqual(n["until"], "review")
        r = self.p.gs("advance")
        self.assertIn("not advancing", r.out)
        self.assertEqual(self.p.state()["stage"], "audit")

    def test_not_reached_changes_nothing(self):
        self.p.env["GS_UNTIL"] = "done"   # a terminal stage is not a valid end stage: ignored
        n = json.loads(self.p.gs("next", "--json").stdout)
        self.assertFalse(n["stop_allowed"])
        self.assertIsNone(n["until"])

    def test_reached_is_by_stage_order(self):
        self.assertTrue(stages.until_reached("meta", "review"))
        self.assertTrue(stages.until_reached("review", "review"))
        self.assertFalse(stages.until_reached("ablate", "review"))
        self.assertFalse(stages.until_reached("ablate", None))


class Audit(Base):
    def setUp(self):
        super().setUp()
        self.init()
        self.p.fill_card()
        s = self.p.state()
        s["stage"] = "audit"
        self.p.set_state(s)

    def audit(self, ev, status="pass", it="spec"):
        return self.p.gs("audit", "--item", it, "--status", status, "--evidence", ev)

    def test_items_are_the_four_coe_checks(self):
        self.assertEqual(state.AUDIT_ITEMS, ("score", "spec", "references", "method-code"))
        self.refused(self.audit(self.p.json_file("x.json", {"item": "reward-hacking"}), it="reward-hacking"),
                     "must be one of")

    def test_pass_needs_json_evidence(self):
        self.refused(self.audit(self.p.json_file("spec.md", "all good\n")), "not JSON")
        self.assertNotIn("spec", self.p.state()["audit"])

    def test_pass_needs_the_item_named(self):
        self.refused(self.audit(self.p.json_file("other.json", {"item": "references"})), "does not name the audit item")
        r = self.audit(self.p.json_file("multi.json", {"items": ["references", "spec"]}))
        self.assertEqual(r.returncode, 0, r.out)

    def test_evidence_status_must_agree(self):
        self.refused(self.audit(self.p.json_file("failed.json", {"item": "spec", "status": "fail"})), "not pass")

    def test_tool_evidence_must_be_unedited_and_clean(self):
        """A pass from `researchrsi integrity` evidence needs the file the tool wrote (digest in the state) with no failed check."""
        import hashlib
        rec = {"item": "spec", "status": "pass", "tool": "researchrsi integrity spec", "checks": [{"check": "a", "ok": True}]}
        ev = self.p.json_file("audit/spec.json", rec)
        self.refused(self.audit(ev), "not the file")
        path = os.path.join(self.p.root, ev) if not os.path.isabs(ev) else ev
        s = self.p.state()
        s["evidence_sha"] = {os.path.relpath(path, self.p.root): hashlib.sha256(Path(path).read_bytes()).hexdigest()}
        self.p.set_state(s)
        r = self.audit(ev)
        self.assertEqual(r.returncode, 0, r.out)
        rec["checks"].append({"check": "protocol files committed", "ok": False})
        self.p.json_file("audit/spec.json", rec)
        self.refused(self.audit(ev), "not the file")
        s = self.p.state()
        s["evidence_sha"] = {os.path.relpath(path, self.p.root): hashlib.sha256(Path(path).read_bytes()).hexdigest()}
        self.p.set_state(s)
        self.refused(self.audit(ev), "failed check")

    def test_missing_evidence_refused_for_fail_too(self):
        self.refused(self.audit("evidence/none.json", status="fail"), "evidence not found")

    def test_unvalidated_solution_blocks(self):
        s = self.p.state()
        e, _ = self.p.exp_folder("orphan")
        s["refines"].append({"stage": "ablate", "experiments": e, "outcome": "discarded", "seq": 1})
        self.p.set_state(s)
        ids = {x["id"] for x in self.p.next()["gate_open"]}
        self.assertIn(f"audit.validation.{e}", ids)


class NextJson(Base):
    def test_schema_keys(self):
        self.init()
        n = self.p.next()
        self.assertEqual(n["schema"], 1)
        self.assertTrue(NEXT_KEYS <= set(n), NEXT_KEYS - set(n))
        self.assertEqual(n["stage"], "framing")
        self.assertEqual(n["orchestrator"], "researchrsi:scientist")
        self.assertEqual(set(n["budget"]), {"used_h", "cap_h"})
        self.assertFalse(n["can_advance"])
        self.assertFalse(n["stop_allowed"])
        self.assertTrue(n["gate_open"])
        for it in n["gate_open"]:
            self.assertEqual(set(it), {"id", "text", "fix"})
            self.assertTrue(it["fix"])

    def test_every_stage_names_known_agents_and_renders(self):
        self.init()
        self.p.fill_card()
        for stage in stages.STAGES:
            for a in stages.SPEC[stage]["agents"]:
                self.assertIn(a, stages.AGENTS, stage)
        self.assertEqual(set(stages.SPEC), set(stages.STAGES))
        used = ({a for sp in stages.SPEC.values() for a in sp["agents"]} | {stages.ORCHESTRATOR}
                | {a for sp in stages.TEAM.values() for a in sp["agents"]})
        self.assertEqual(used, set(stages.AGENTS), "every agent works in some stage")
        for stage in ("framing", "limitations", "seeds", "baseline", "refine", "draft", "done", "stopped"):
            s = self.p.state()
            s["stage"] = stage
            self.p.set_state(s)
            n = self.p.next()
            self.assertIsNone(re.search(r"\{[a-z_]+\}", n["instructions"] + " ".join(n["must_produce"])), stage)
            self.assertTrue(all(c.startswith("researchrsi ") and "--session research/st/t" in c for c in n["commands"]), stage)

    def test_text_rendered_from_same_data(self):
        self.init()
        n = self.p.next()
        text = self.p.gs("next").stdout
        self.assertEqual(text.strip(), state.render_next(n).strip())
        for it in n["gate_open"]:
            self.assertIn(it["text"], text)

    def test_next_json_function(self):
        self.init()
        n = state.next_json(self.p.d)
        self.assertEqual(n["stage"], "framing")
        self.assertIsNone(state.next_json(self.p.tmp))
        s = self.p.state()
        s["stage"] = "done"
        self.p.set_state(s)
        n = state.next_json(self.p.d)
        self.assertTrue(n["stop_allowed"])
        self.assertFalse(n["can_advance"])

    def test_init_flags_override_defaults(self):
        self.init("--max-rounds", "2", "--n0", "3", "--n-explore", "2")
        cfg = self.p.config()
        self.assertEqual((cfg["max_rounds"], cfg["n0"], cfg["n_explore"], cfg["n_seed"]), (2, 3, 2, 7))

    def test_budget(self):
        self.to_evaluate()
        e, _ = self.p.exp_folder("led", hours=[0.5, 0.5])
        self.p.must("budget", "--from-ledger", e)
        self.p.must("budget", "--from-ledger", e)
        self.assertAlmostEqual(self.p.state()["budget"]["used_h"], 1.0)
        self.p.must("budget", "--add-h", "100")
        self.refused(self.p.gs("check"), "budget exceeded")
        s = self.p.state()
        s["stage"] = "seeds"
        self.p.set_state(s)
        r = self.p.gs("check")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("warning", r.out)


class DefaultSession(Base):
    session = None

    def test_dot_gs_found_from_a_subfolder(self):
        self.init()
        self.assertTrue(os.path.isfile(self.p.path(".researchrsi", "task_card.md")))
        sub = self.p.path("src", "deep")
        os.makedirs(sub)
        r = self.p.gs("next", "--json", cwd=sub)
        self.assertEqual(r.returncode, 0, r.out)
        n = json.loads(r.stdout)
        self.assertEqual(os.path.realpath(n["session"]), os.path.realpath(self.p.path(".researchrsi")))
        self.assertIn("researchrsi advance", n["commands"])
        self.assertEqual(state.next_json(self.p.root)["stage"], "framing")

    def test_sealed_test_paths(self):
        self.init()
        self.assertEqual(state.sealed_test_paths(self.p.path(".researchrsi")), [])
        self.p.fill_card()
        self.assertEqual(state.sealed_test_paths(self.p.path(".researchrsi")), ["sealed/test.csv"])


class TaskCard(Base):
    def test_sealed_test_line_required(self):
        self.init()
        self.p.fill_card()
        card = os.path.join(self.p.d, "task_card.md")
        write(card, re.sub(r"(?m)^- Sealed test.*\n", "", read(card)))
        self.refused(self.p.gs("advance"), "sealed test")

    def test_medai_pack_requires_its_section(self):
        pack = load_json(os.path.join(PLUGIN, "packs", "medai", "pack.json"))
        extra = pack["required_sections"]
        self.assertTrue(extra)
        self.init("--pack", "medai")
        cfg = self.p.config()
        self.assertEqual(cfg["task_card"]["required_sections"], list(state.GENERIC_SECTIONS) + extra)
        self.p.fill_card(keep=extra)
        self.refused(self.p.gs("advance"), extra[0])
        n = self.p.next()
        self.assertEqual(n["reviewer_personas"], pack["reviewer_personas"])
        self.p.fill_card()
        self.p.seal()
        self.p.must("advance")
        self.assertEqual(self.p.state()["stage"], "limitations")

    def test_custom_pack_folder(self):
        pdir = self.p.path("mypack")
        write(os.path.join(pdir, "pack.json"), json.dumps({"required_sections": ["Ethics"], "reviewer_personas": []}))
        write(os.path.join(pdir, "task_card.md"), "## Ethics (required)\n- Approval: <board and number>\n")
        self.init("--pack", pdir)
        self.p.fill_card(keep=["Ethics"])
        self.refused(self.p.gs("advance"), "Ethics")

    def test_unknown_pack_refused(self):
        self.refused(self.p.gs("init", "--problem", "x", "--pack", "nosuchpack"), "unknown pack")


class Agents(unittest.TestCase):
    """Every paper agent has a subagent file whose frontmatter and prompt follow the A.2 model split."""
    AGENT_DIR = os.path.join(PLUGIN, "agents")

    def frontmatter(self, name):
        text = read(os.path.join(self.AGENT_DIR, f"{name}.md"))
        m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
        self.assertIsNotNone(m, name)
        fm = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line and not line.startswith(" "))
        return {k.strip(): v.strip() for k, v in fm.items()}, m.group(2)

    def test_one_file_per_agent(self):
        files = sorted(f[:-3] for f in os.listdir(self.AGENT_DIR) if f.endswith(".md"))
        self.assertEqual(files, sorted(stages.AGENTS))

    def test_frontmatter_and_models(self):
        for name in stages.AGENTS:
            fm, body = self.frontmatter(name)
            self.assertEqual(fm.get("name"), name)
            self.assertTrue(fm.get("description"), name)
            self.assertTrue(fm.get("tools"), name)
            self.assertEqual(fm.get("model"), "opus" if name in stages.OPUS_AGENTS else "sonnet", name)
            self.assertIn("researchrsi ", body, name)
            self.assertNotIn("\u2014", body, name)

    def test_critics_ask_the_table_1_question(self):
        for name, key in (("limitation-verifier", "limitations"), ("novelty-checker", "seeds"),
                          ("subset-critic", "subset"), ("fullset-critic", "full"), ("selector", "select"),
                          ("ablation-critic", "ablate"), ("peer-reviewer", "review"), ("meta-reviewer", "meta")):
            _, body = self.frontmatter(name)
            self.assertIn(stages.QUESTIONS[key], body, name)

    def test_three_skills(self):
        for skill in ("coder", "critic", "writer"):
            text = read(os.path.join(PLUGIN, "skills", skill, "SKILL.md"))
            self.assertTrue(text.startswith("---\nname: " + skill), skill)


class Launcher(unittest.TestCase):
    def test_launcher_runs(self):
        for name in ("researchrsi", "rsi", "labcrew", "gs"):     # rsi: the short alias; labcrew, gs: older names
            if os.name == "nt":
                cmd = ["cmd", "/c", os.path.join(PLUGIN, "bin", name + ".cmd"), "--version"]
            else:
                cmd = ["sh", os.path.join(PLUGIN, "bin", name), "--version"]
            r = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("researchrsi ", r.stdout + r.stderr, name)

    def test_cli_in_process(self):
        buf = io.StringIO()
        from gs import cli
        with redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
            cli.main(["--version"])
        self.assertEqual(cm.exception.code, 0)


class ReleaseScan(unittest.TestCase):
    def test_plugin_tree_is_clean(self):
        self.assertEqual(make_release_scan.scan(PLUGIN), [])

    def test_planted_strings_are_found(self):
        tmp = tempfile.mkdtemp(prefix="gs-scan-")
        try:
            planted = ["py" + " -3 x.py", "/ho" + "me/someone", "Power" + "Shell", "Goo" + "gle Research",
                       "CC " + "BY-NC 4.0", "someone" + "@example.org", "Med" + "AI wording",
                       "the clinical " + "task card", "H:" + "\\data"]
            write(os.path.join(tmp, "doc.md"), "\n".join(planted) + "\n")
            write(os.path.join(tmp, "packs", "medai", "README.md"), "Med" + "AI and the clinical " + "task card\n")
            hits = make_release_scan.scan(tmp)
            self.assertEqual({h[0] for h in hits}, {"doc.md"})
            self.assertEqual(len(hits), len(planted))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class DefaultsMatchA2(Base):
    def test_plain_init_writes_the_a2_defaults(self):
        r = self.p.gs("init", "--problem", "x", "--mode", "scientisttwo")
        self.assertEqual(r.returncode, 0, r.out)
        cfg = json.loads(read(os.path.join(self.p.d, "config.json")))
        self.assertEqual({k: cfg[k] for k in A2}, A2)


class FullSetReference(unittest.TestCase):
    """Sec. 3.2 full-set critic: a candidate beats the reported SOTA number when sota.json gives it for the same split."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = {"root": self.tmp}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def st(self, rec):
        with open(os.path.join(self.tmp, "sota.json"), "w") as f:
            json.dump(rec, f)
        return {"baseline": {"sota": "sota.json"}}

    def test_val_number_must_be_beaten(self):
        st = self.st({"accuracy_mean": 0.90, "split": "val", "source": "paper Table 1"})
        comp = {"metric": "accuracy_mean", "candidate_mean": 0.88, "baseline_runs": [], "candidate_runs": []}
        with self.assertRaises(state.StateError):
            state.beat_reported_sota(self.cfg, st, comp, "c.json")
        comp["candidate_mean"] = 0.91
        state.beat_reported_sota(self.cfg, st, comp, "c.json")

    def test_test_split_number_is_context_only(self):
        st = self.st({"accuracy_mean": 0.99, "split": "test", "source": "paper Table 1"})
        comp = {"metric": "accuracy_mean", "candidate_mean": 0.5, "baseline_runs": [], "candidate_runs": []}
        state.beat_reported_sota(self.cfg, st, comp, "c.json")


class Resume(Base):
    """`researchrsi stop` remembers the stage; `researchrsi resume` reopens it once a person fixed the cause."""

    def setUp(self):
        super().setUp()
        self.init()
        self.p.fill_card()
        s = self.p.state()
        s["stage"] = "audit"
        self.p.set_state(s)

    def test_stop_then_resume(self):
        self.assertEqual(self.p.gs("stop", "--reason", "the audit tool cannot pass").returncode, 0)
        self.assertEqual(self.p.state()["stage"], "stopped")
        r = self.p.gs("resume", "--reason", "the audit tool was fixed")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertEqual(self.p.state()["stage"], "audit")
        self.assertNotIn("stopped_from", self.p.state())
        self.refused(self.p.gs("resume", "--reason", "again"), "not stopped")

    def test_resume_reads_the_log_of_an_older_stop(self):
        self.assertEqual(self.p.gs("stop", "--reason", "x").returncode, 0)
        s = self.p.state()
        s.pop("stopped_from")
        self.p.set_state(s)
        self.assertEqual(self.p.gs("resume", "--reason", "fixed").returncode, 0)
        self.assertEqual(self.p.state()["stage"], "audit")
