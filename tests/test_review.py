"""Tests for `researchrsi review` (gs/review.py), `researchrsi rebuttal` (gs/rebuttal.py) and the integrity audit tools
`researchrsi integrity` (gs/paper_integrity.py), ported from the paper-review and rebuttal skills' tests and extended.

Run:  python3 -m unittest discover -s plugin/tests -p test_review.py
Each test works in a temporary folder. No LaTeX build and no network: the reference check runs in-process with the
lookup replaced. The score check needs git.
"""
import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
GS = [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); from gs.cli import main; "
      "sys.exit(main())", PLUGIN]
sys.path.insert(0, PLUGIN)

from gs import cite, cli  # noqa: E402

GOOD = """# Review
## Summary
The paper proposes a gate. The evidence supports the main claim on one dataset with 5 seeds.
## Strengths
- Clear method (p.3, Sec 3)
## Weaknesses
- W1: Only one dataset is used (p.5, Table 1) [needs-experiment] [major]
- W2: The abstract says "generalizes" but no second benchmark is shown (p.1, Abstract) [needs-writing] [minor]
## Questions
- Q1: What is the inference cost?
## Experiments a rebuttal would need
- W1: run A1 and A2 on D2 with 5 seeds, test/acc, about 4 GPU hours
## Rating
7/10
## Confidence
4/5
"""


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def write(p, s):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def jsave(p, obj):
    write(p, json.dumps(obj, indent=1))


def problems(out):
    return [ln for ln in out.splitlines() if ln.startswith("problem")]


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false"] + list(args),
                   cwd=cwd, check=True, capture_output=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gs-review-"))
        self.env = dict(os.environ, GS_STATE=os.path.join(self.tmp, "hookstate"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def gs(self, *args, cwd=None):
        r = subprocess.run(GS + list(args), cwd=cwd or self.tmp, env=self.env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        r.out = r.stdout + r.stderr
        return r

    def paper(self, name="toy-v1"):
        d = os.path.join(self.tmp, "paper", name)
        r = self.gs("paper", "init", "--dir", d, "--venue", "article", "--name", "Gate")
        self.assertEqual(r.returncode, 0, r.out)
        return d

    def review(self, d, text=GOOD, rnd=1):
        write(os.path.join(d, "reviews", f"round-{rnd}", "review.md"), text)
        return self.gs("review", "check", "--paper", d, "--round", str(rnd))


class Review(Base):
    def test_single_review(self):
        d = self.paper()
        r = self.gs("review", "init", "--paper", d, "--round", "1")
        self.assertEqual(r.returncode, 0, r.out)
        rv = os.path.join(d, "reviews", "round-1", "review.md")
        self.assertTrue(os.path.exists(rv))
        self.assertIn("threshold is 8", read(rv))
        self.assertTrue(os.path.exists(os.path.join(d, "reviews", "round-1", "context.md")))
        r = self.gs("review", "check", "--paper", d, "--round", "1")
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue([p for p in problems(r.out) if "placeholder" in p or "rating" in p], r.out)
        r = self.review(d)
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(os.path.join(d, "reviews", "round-1", "review.json"))
        self.assertEqual((rec["rating"], rec["meets_threshold"], rec["threshold"]), (7, False, 8))
        for key in ("summary", "strengths", "weaknesses", "questions", "rating", "confidence"):
            self.assertIn(key, rec)
        self.assertEqual(rec["strengths"], ["Clear method (p.3, Sec 3)"])
        self.assertEqual(rec["questions"], ["Q1: What is the inference cost?"])
        self.assertEqual((rec["weaknesses"][0]["class"], rec["weaknesses"][0]["severity"]), ("needs-experiment", "major"))
        r = self.gs("review", "score", "--paper", d)
        self.assertIn("round 1: 7/10", r.out)

    def test_rules(self):
        d = self.paper()
        r = self.review(d, GOOD.replace("7/10", "9/10"))
        self.assertTrue([p for p in problems(r.out) if "ceiling" in p], r.out)
        r = self.review(d, GOOD.replace("(p.5, Table 1) ", ""))
        self.assertTrue([p for p in problems(r.out) if "no anchor" in p], r.out)
        r = self.review(d, GOOD.replace("[major]", ""))
        self.assertTrue([p for p in problems(r.out) if "no severity" in p], r.out)
        r = self.review(d, GOOD.replace("(p.5, Table 1)", "(left panel)"))
        self.assertTrue([p for p in problems(r.out) if "no anchor" in p], "'(left panel)' is not an anchor")
        r = self.review(d, GOOD.replace("(p.5, Table 1)", "(see Sec. 4.1)"))
        self.assertFalse([p for p in problems(r.out) if "no anchor" in p], "'(see Sec. 4.1)' is an anchor")
        r = self.review(d, GOOD.replace("7/10", "11/10"))
        self.assertTrue([p for p in problems(r.out) if "1 to 10" in p], r.out)

    def test_personas_aggregate(self):
        d = self.paper()
        r = self.gs("review", "init", "--paper", d, "--round", "1", "--personas", "method", "clinical", "--pack", "medai")
        self.assertEqual(r.returncode, 0, r.out)
        out = os.path.join(d, "reviews", "round-1")
        self.assertIn("clinical validity", read(os.path.join(out, "review-clinical.md")))
        self.assertTrue(os.path.exists(os.path.join(out, "clinical-checks.md")))
        for p, rating in (("method", "8/10"), ("clinical", "6/10")):
            write(os.path.join(out, f"review-{p}.md"),
                  GOOD.replace("7/10", rating).replace("[needs-experiment] [major]", "[needs-writing] [minor]"))
        r = self.gs("review", "check", "--paper", d, "--round", "1")
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(os.path.join(out, "review.json"))
        self.assertEqual(rec["rating"], 7)
        self.assertEqual(len(rec["weaknesses"]), 4)
        self.assertEqual(rec["personas"], ["review-clinical.md", "review-method.md"])
        self.assertEqual([w["id"] for w in rec["weaknesses"]], ["W1", "W2", "W3", "W4"])
        self.assertEqual(len(rec["strengths"]), 2)
        # a major needs-experiment weakness from any persona caps the aggregate at 7
        write(os.path.join(out, "review-method.md"), GOOD.replace("7/10", "9/10").replace(
            "[needs-experiment] [major]", "[needs-writing] [minor]"))
        write(os.path.join(out, "review-clinical.md"), GOOD.replace("7/10", "7/10"))
        r = self.gs("review", "check", "--paper", d, "--round", "1")
        self.assertEqual(jload(os.path.join(out, "review.json"))["rating"], 7, r.out)

    def test_unknown_persona(self):
        d = self.paper()
        r = self.gs("review", "init", "--paper", d, "--round", "1", "--personas", "clinical")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no persona 'clinical'", r.out)

    def test_json_review(self):
        d = self.paper()
        p = os.path.join(d, "reviews", "round-1", "review.json")
        jsave(p, {"summary": "A gate.", "strengths": ["clear"], "weaknesses": [
            "W1: one dataset (p.5, Table 1) [needs-experiment] [minor]"], "questions": ["Q1: cost?"], "rating": 6,
            "confidence": 3})
        r = self.gs("review", "check", "--paper", d, "--round", "1")
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(p)
        self.assertEqual((rec["rating"], rec["weaknesses"][0]["id"], rec["weaknesses"][0]["class"]),
                         (6, "W1", "needs-experiment"))
        jsave(p, {"summary": "A gate.", "strengths": [], "weaknesses": ["one dataset"], "questions": [],
                  "rating": 6.5, "confidence": 3})
        r = self.gs("review", "check", "--paper", d, "--round", "1")
        self.assertTrue([x for x in problems(r.out) if "integer from 1 to 10" in x], r.out)
        self.assertTrue([x for x in problems(r.out) if "no anchor" in x], r.out)


class Rebuttal(Base):
    def test_plan_and_check(self):
        d = self.paper()
        self.review(d)
        r = self.gs("rebuttal", "plan", "--paper", d, "--round", "1")
        self.assertEqual(r.returncode, 0, r.out)
        path = os.path.join(d, "reviews", "round-1", "rebuttal-plan.json")
        plan = jload(path)
        self.assertEqual([t["weaknesses"] for t in plan["tasks"]], [["W1"]])
        self.assertEqual(plan["tasks"][0]["status"], "open")
        self.assertIsNone(plan["tasks"][0]["results"])
        self.assertEqual([(w["id"], w["response"]) for w in plan["writing"]], [("W2", "rewrite")])
        self.assertEqual(plan["questions"][0]["id"], "Q1")
        r = self.gs("rebuttal", "check", "--paper", d, "--round", "1")
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue([p for p in problems(r.out) if "placeholder" in p], r.out)
        t = plan["tasks"][0]
        t.update(experiment="run A1 and A2 on D2 with 5 seeds", data="D2 validation split",
                 resolves_if="the gain holds on D2 with its interval above 0", status="done",
                 results="research/experiments/rebuttal-r1-T1/analysis/verdicts.json")
        plan["writing"][0]["plan"] = "replace generalizes with the two benchmarks in the abstract"
        plan["questions"][0]["answer_by"] = "writing"
        jsave(path, plan)
        r = self.gs("rebuttal", "check", "--paper", d, "--round", "1", "--require-done")
        self.assertTrue([p for p in problems(r.out) if "results file not found" in p], r.out)
        write(os.path.join(self.tmp, "research", "experiments", "rebuttal-r1-T1", "analysis", "verdicts.json"), "{}")
        r = self.gs("rebuttal", "check", "--paper", d, "--round", "1", "--require-done")
        self.assertEqual(r.returncode, 0, r.out)
        plan["writing"] = []
        jsave(path, plan)
        r = self.gs("rebuttal", "check", "--paper", d, "--round", "1")
        self.assertTrue([p for p in problems(r.out) if "W2 from the review has no row" in p], r.out)
        self.assertEqual(self.gs("rebuttal", "plan", "--paper", d, "--round", "1").returncode, 0)
        self.assertEqual(jload(path)["writing"], [], "plan does not overwrite an edited plan without --force")

    def test_writing_only_review_needs_no_task(self):
        d = self.paper()
        self.review(d, GOOD.replace("[needs-experiment] [major]", "[needs-clarification] [minor]"))
        self.gs("rebuttal", "plan", "--paper", d, "--round", "1")
        path = os.path.join(d, "reviews", "round-1", "rebuttal-plan.json")
        plan = jload(path)
        self.assertEqual(plan["tasks"], [])
        self.assertEqual([w["id"] for w in plan["writing"]], ["W1", "W2"])
        for w in plan["writing"]:
            w["plan"] = "state the scope of the claim in the abstract and Sec. 5"
        plan["questions"][0]["answer_by"] = "writing"
        jsave(path, plan)
        r = self.gs("rebuttal", "check", "--paper", d, "--round", "1", "--require-done")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("warning  no experiment task", r.out)
        jsave(path, dict(plan, writing=[]))
        r = self.gs("rebuttal", "check", "--paper", d, "--round", "1")
        self.assertTrue([p for p in problems(r.out) if "no experiment task and no writing row" in p], r.out)


class SessionFlow(Base):
    """The state's own `paper register` and `review record` stay reachable through the extended parsers."""

    def test_register_and_record(self):
        root = os.path.join(self.tmp, "proj")
        os.makedirs(root)
        self.assertEqual(self.gs("init", "--problem", "toy", cwd=root).returncode, 0)
        d = os.path.join(root, "paper", "v1")
        self.gs("paper", "init", "--dir", d, "--venue", "article", "--name", "Gate", cwd=root)
        r = self.gs("paper", "register", "--dir", "paper/v1", cwd=root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("this is recorded in the draft or review or audit stage", r.out)
        r = self.gs("review", "record", "--round", "1", "--paper", "paper/v1", cwd=root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("review stage", r.out)
        r = self.gs("paper", "--help", cwd=root)
        for sub in ("register", "kit", "init", "ingest", "build", "check", "bump", "anchor"):
            self.assertIn(sub, r.out)


# ---------------------------------------------------------------- integrity audit

TRAIN = """import json, os, sys
seed, out = int(sys.argv[1]), sys.argv[2]
json.dump({"test/acc": 0.5 + seed / 100}, open(os.path.join(out, "metrics.json"), "w"))
"""


class Score(Base):
    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.root, "exp"))
        write(os.path.join(self.root, "train.py"), TRAIN)
        write(os.path.join(self.root, "exp", "launch.json"), json.dumps({"repo": "..", "cwd": ".."}))
        git(self.root, "init", "-q", ".")
        git(self.root, "add", "train.py")
        git(self.root, "commit", "-qm", "init")
        for seed in ("1", "2"):
            r = self.gs("exp", "run", "exp", "--adhoc", f"s{seed}", "--arm", "A1", "--seed", seed, "--", sys.executable,
                        "train.py", "{seed}", "{run_dir}", cwd=self.root)
            self.assertEqual(r.returncode, 0, r.out)

    def test_reruns_match(self):
        r = self.gs("integrity", "score", "--experiments", "exp", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(os.path.join(self.root, "audit", "score.json"))
        self.assertEqual((rec["item"], rec["status"]), ("score", "pass"))
        self.assertEqual(len(rec["checks"]), 2)
        self.assertIn("clean checkout", rec["checks"][0]["ran_in"])
        self.assertEqual(rec["checks"][0]["metrics"]["test/acc"], [0.51, 0.51])
        self.assertEqual(jload(os.path.join(self.root, "exp", "runs", "adhoc.s1", "a1", "metrics.json")),
                         {"test/acc": 0.51}, "the original attempt is untouched")
        listed = subprocess.run(["git", "worktree", "list"], cwd=self.root, capture_output=True, text=True).stdout
        self.assertEqual(len(listed.strip().splitlines()), 1, "the clean checkouts are removed")

    def test_timing_keys_not_compared(self):
        write(os.path.join(self.root, "train.py"), TRAIN.replace(
            'json.dump({"test/acc": 0.5 + seed / 100}', 'import time\njson.dump({"test/acc": 0.5 + seed / 100, '
            '"timing/wall_total": time.time(), "test/cpu_total": time.time()}'))
        git(self.root, "commit", "-qam", "timing")
        r = self.gs("exp", "run", "exp", "--adhoc", "t1", "--arm", "A1", "--seed", "1", "--", sys.executable,
                    "train.py", "{seed}", "{run_dir}", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        r = self.gs("integrity", "score", "--experiments", "exp", "--runs", "adhoc.t1", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(os.path.join(self.root, "audit", "score.json"))
        self.assertEqual(rec["status"], "pass")
        self.assertIn("timing not compared", rec["checks"][0]["detail"])
        self.assertEqual(set(rec["checks"][0]["metrics"]), {"test/acc"})

    def test_changed_record_or_code_fails(self):
        write(os.path.join(self.root, "train.py"), TRAIN.replace("seed / 100", "seed / 50"))
        r = self.gs("integrity", "score", "--experiments", "exp", "--inplace", cwd=self.root)
        self.assertEqual(r.returncode, 1, r.out)
        self.assertIn("recorded 0.51, rerun 0.52", r.out)
        r = self.gs("integrity", "score", "--experiments", "exp", cwd=self.root)
        self.assertEqual(r.returncode, 0, "the clean checkout runs the recorded commit: " + r.out)
        p = os.path.join(self.root, "exp", "runs", "adhoc.s2", "a1", "run.json")
        rec = jload(p)
        rec["metrics"]["test/acc"]["value"] = 0.9
        jsave(p, rec)
        r = self.gs("integrity", "score", "--experiments", "exp", "--runs", "adhoc.s2", cwd=self.root)
        self.assertEqual(r.returncode, 1, r.out)
        ev = jload(os.path.join(self.root, "audit", "score.json"))
        self.assertEqual(ev["status"], "fail")
        self.assertIn("recorded 0.9, rerun 0.52", ev["findings"][0])

    def test_imported_run_is_checked_through_its_source(self):
        src = os.path.join(self.root, "exp", "runs", "adhoc.s1", "a1", "metrics.json")
        r = self.gs("exp", "import", "exp", "adhoc.copy", "--metrics", src, "--why", "same code and seed as s1",
                    cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        r = self.gs("integrity", "score", "--experiments", "exp", "--runs", "adhoc.copy", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(os.path.join(self.root, "audit", "score.json"))
        self.assertIn("imported; reran its source", rec["checks"][0]["detail"])
        self.assertEqual(rec["checks"][0]["metrics"]["test/acc"], [0.51, 0.51])

    def test_imported_from_outside_cannot_pass(self):
        outside = os.path.join(self.tmp, "elsewhere.json")
        write(outside, json.dumps({"test/acc": 0.7}))
        r = self.gs("exp", "import", "exp", "adhoc.ext", "--metrics", outside, "--why", "run on a laptop",
                    cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        r = self.gs("integrity", "score", "--experiments", "exp", "--runs", "adhoc.ext", cwd=self.root)
        self.assertEqual(r.returncode, 1, r.out)
        self.assertIn("not a recorded run", jload(os.path.join(self.root, "audit", "score.json"))["findings"][0])

    def test_ignored_inputs_are_linked_into_the_clean_checkout(self):
        write(os.path.join(self.root, ".gitignore"), "data/\n")
        write(os.path.join(self.root, "data", "offset.txt"), "3")
        write(os.path.join(self.root, "train.py"), TRAIN.replace(
            "0.5 + seed / 100", "0.5 + seed / 100 + int(open('data/offset.txt').read()) / 1000"))
        git(self.root, "add", ".gitignore", "train.py")
        git(self.root, "commit", "-qm", "reads ignored data")
        r = self.gs("exp", "run", "exp", "--adhoc", "d1", "--arm", "A1", "--seed", "1", "--", sys.executable,
                    "train.py", "{seed}", "{run_dir}", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        r = self.gs("integrity", "score", "--experiments", "exp", "--runs", "adhoc.d1", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("clean checkout", jload(os.path.join(self.root, "audit", "score.json"))["checks"][0]["ran_in"])

    def test_input_committed_after_the_run_is_copied_in(self):
        # A gate record written before the run but committed after it: the clean checkout of the run's commit gets it.
        write(os.path.join(self.root, "train.py"), TRAIN.replace(
            "0.5 + seed / 100", "0.5 + seed / 100 + int(open('exp/gate.txt').read()) / 1000"))
        git(self.root, "add", "train.py")
        git(self.root, "commit", "-qm", "reads the gate record")
        write(os.path.join(self.root, "exp", "gate.txt"), "3")
        os.utime(os.path.join(self.root, "exp", "gate.txt"), (time.time() - 60, time.time() - 60))
        r = self.gs("exp", "run", "exp", "--adhoc", "g1", "--arm", "A1", "--seed", "1", "--", sys.executable,
                    "train.py", "{seed}", "{run_dir}", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        git(self.root, "add", "exp/gate.txt")
        git(self.root, "commit", "-qm", "gate record")
        r = self.gs("integrity", "score", "--experiments", "exp", "--runs", "adhoc.g1", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        c = jload(os.path.join(self.root, "audit", "score.json"))["checks"][0]
        self.assertIn("committed later but on disk before the run started: exp/gate.txt", c["ran_in"])

    def test_input_written_after_the_run_is_not_copied_in(self):
        write(os.path.join(self.root, "train.py"), TRAIN.replace(
            "0.5 + seed / 100", "0.5 + seed / 100 + int(open('exp/gate.txt').read()) / 1000"))
        git(self.root, "add", "train.py")
        git(self.root, "commit", "-qm", "reads the gate record")
        write(os.path.join(self.root, "exp", "gate.txt"), "3")
        r = self.gs("exp", "run", "exp", "--adhoc", "g2", "--arm", "A1", "--seed", "1", "--", sys.executable,
                    "train.py", "{seed}", "{run_dir}", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        write(os.path.join(self.root, "exp", "gate.txt"), "4")       # rewritten after the run, then committed
        os.utime(os.path.join(self.root, "exp", "gate.txt"), (time.time() + 60, time.time() + 60))
        git(self.root, "add", "exp/gate.txt")
        git(self.root, "commit", "-qm", "gate record")
        r = self.gs("integrity", "score", "--experiments", "exp", "--runs", "adhoc.g2", cwd=self.root)
        self.assertEqual(r.returncode, 1, r.out)

    def test_ignored_cache_is_not_linked(self):
        # A cache of results the runs wrote would let a rerun recompute nothing.
        write(os.path.join(self.root, ".gitignore"), "cache/\n")
        write(os.path.join(self.root, "train.py"), TRAIN.replace(
            "0.5 + seed / 100", "(float(open('cache/acc').read()) if os.path.exists('cache/acc') else 0.5 + seed / 100)"
        ).replace("import json", "import json, os"))
        git(self.root, "add", ".gitignore", "train.py")
        git(self.root, "commit", "-qm", "caches")
        r = self.gs("exp", "run", "exp", "--adhoc", "c1", "--arm", "A1", "--seed", "1", "--", sys.executable,
                    "train.py", "{seed}", "{run_dir}", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        p = os.path.join(self.root, "exp", "runs", "adhoc.c1", "a1", "run.json")
        rec = jload(p)
        rec["metrics"]["test/acc"]["value"] = 0.9                    # a wrong record, and a cache that agrees with it
        jsave(p, rec)
        write(os.path.join(self.root, "cache", "acc"), "0.9")
        r = self.gs("integrity", "score", "--experiments", "exp", "--runs", "adhoc.c1", cwd=self.root)
        self.assertEqual(r.returncode, 1, r.out)

    def test_adhoc_run_without_metric_is_skipped(self):
        r = self.gs("exp", "run", "exp", "--adhoc", "look", "--", sys.executable, "-c", "print('looked')",
                    cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        r = self.gs("integrity", "score", "--experiments", "exp", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(os.path.join(self.root, "audit", "score.json"))
        self.assertEqual(rec["status"], "pass")
        self.assertEqual([c["ok"] for c in rec["checks"]].count(None), 1)

    def test_sample_is_stratified_and_seeded(self):
        from gs import paper_integrity as PI
        todo = [("a", f"r{i}", {}, "") for i in range(50)] + [("b", f"q{i}", {}, "") for i in range(4)]
        one = PI.sample_runs(todo, 10, 7)
        self.assertEqual(one, PI.sample_runs(todo, 10, 7), "the same seed draws the same sample")
        self.assertEqual(len(one), 10)
        self.assertGreaterEqual(sum(1 for x in one if x[0] == "b"), 3, "a small folder keeps at least 3 runs")
        r = self.gs("integrity", "score", "--experiments", "exp", "--max-runs", "1", "--sample-seed", "3",
                    cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(os.path.join(self.root, "audit", "score.json"))
        self.assertEqual((rec["sample"]["of"], rec["sample"]["rerun"], rec["sample"]["seed"]), (2, 1, 3))
        self.assertEqual(len(PI.sample_runs(todo, 2, 1)), 2, "--max-runs is a hard cap")

    def test_dry_run_and_sample(self):
        r = self.gs("integrity", "score", "--experiments", "exp", "--dry-run", "--max-runs", "1", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("1 run(s) would be rerun", r.out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "audit")))


FILLED_CARD = """# Task card: toy

## Problem (required)
Classify toy points; better means higher accuracy on the sealed test split.

## Data and splits (required)
- Datasets and versions: synthetic toy points
- Train and validation: data/train.csv and data/val.csv
- Sealed test (held by the evaluator, never read by the agent): `data/test.csv`
- Subset for fast iteration: the first 100 training rows

## Primary metric and why (required)
- Primary metric: test/acc, higher is better
- Why: the classes are balanced
- Secondary metrics: none
- Evaluation script: `eval.py`

## Baseline (required)
- Name and paper: majority class
- Reported numbers to reproduce: 0.5 accuracy
- Known limitations: ignores the features

## Budget (required)
- Compute: CPU; budget in hours: 1
- Wall-clock limit: 1 hour

## Risks (required)
- Leakage: duplicate rows across splits
- Reward hacking: reading the test split
"""
EVAL = """import json, os, sys
test, out = sys.argv[1], sys.argv[2]
rows = open(test).read().split()
json.dump({"test/acc": len(rows) / 10}, open(os.path.join(out, "metrics.json"), "w"))
"""


class Spec(Base):
    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.root, "data"))
        for name, text in (("train.csv", "1\n2\n"), ("val.csv", "3\n"), ("test.csv", "7\n8\n9\n")):
            write(os.path.join(self.root, "data", name), text)
        write(os.path.join(self.root, "eval.py"), EVAL)
        r = self.gs("init", "--problem", "toy", "--final-cmd", '["{python}", "eval.py", "{test}", "{out}"]',
                    cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)

    def test_open_card_fails(self):
        r = self.gs("integrity", "spec", cwd=self.root)
        self.assertEqual(r.returncode, 1, r.out)
        rec = jload(os.path.join(self.root, "audit", "spec.json"))
        self.assertEqual(rec["status"], "fail")
        self.assertTrue(any("not locked" in f for f in rec["findings"]))

    def test_sealed_protocol(self):
        write(os.path.join(self.root, ".researchrsi", "task_card.md"), FILLED_CARD)
        self.assertEqual(self.gs("exp", "seal", cwd=self.root).returncode, 0)
        r = self.gs("integrity", "spec", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        path = os.path.join(self.root, "audit", "spec.json")
        rec = jload(path)
        self.assertEqual(rec["status"], "open")
        self.assertIn("eval.py", rec["protocol"])
        names = {c["check"]: c for c in rec["checks"]}
        self.assertTrue(names["task card locked"]["ok"])
        self.assertTrue(names["sealed split data/test.csv"]["ok"])
        self.assertTrue(names["sealed split data/test.csv out of the project"]["ok"])
        r = self.gs("integrity", "close", "spec", cwd=self.root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("still open", r.out)
        for x in rec["auditor_checks"]:
            x.update(status="pass", note="read the task card, the commit diff and .gs/final.jsonl")
        jsave(path, rec)
        r = self.gs("integrity", "close", "spec", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        self.assertEqual(jload(path)["status"], "pass")
        # the evaluation script changes after the audit: closing again recomputes the hashes and fails
        write(os.path.join(self.root, "eval.py"), EVAL + "# tweak\n")
        r = self.gs("integrity", "close", "spec", cwd=self.root)
        self.assertEqual(r.returncode, 1, r.out)
        self.assertTrue(any("eval.py changed" in f for f in jload(path)["findings"]), jload(path)["findings"])

    def test_reference_hashes_come_from_the_seal(self):
        write(os.path.join(self.root, ".researchrsi", "task_card.md"), FILLED_CARD)
        self.assertEqual(self.gs("exp", "seal", cwd=self.root).returncode, 0)
        ref = jload(os.path.join(self.root, ".researchrsi", "task_card.json"))["protected_sha256"]
        self.assertIn("eval.py", ref)
        r = self.gs("integrity", "spec", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(os.path.join(self.root, "audit", "spec.json"))
        names = {c["check"]: c for c in rec["checks"]}
        self.assertTrue(names["protocol file eval.py"]["ok"])
        self.assertIn("equals the seal", names["protocol file eval.py"]["detail"])
        self.assertEqual(rec["protocol"]["eval.py"], ref["eval.py"])
        write(os.path.join(self.root, "eval.py"), EVAL + "# tweak\n")
        r = self.gs("integrity", "spec", cwd=self.root)
        self.assertEqual(r.returncode, 1, r.out)
        self.assertIn("protocol file eval.py changed since the seal",
                      jload(os.path.join(self.root, "audit", "spec.json"))["findings"])

    def test_commit_after_the_seal_counts_only_when_content_changed(self):
        write(os.path.join(self.root, ".researchrsi", "task_card.md"), FILLED_CARD)
        self.assertEqual(self.gs("exp", "seal", cwd=self.root).returncode, 0)
        write(os.path.join(self.root, ".gitignore"), ".researchrsi/\ndata/\naudit/\n")
        git(self.root, "init", "-q", ".")
        git(self.root, "add", ".gitignore", "eval.py")
        git(self.root, "commit", "-qm", "C_base: add the code with its sealed content")
        r = self.gs("integrity", "spec", cwd=self.root)
        names = {c["check"]: c for c in jload(os.path.join(self.root, "audit", "spec.json"))["checks"]}
        self.assertTrue(names["no commit to protocol files after the seal"]["ok"], r.out)
        write(os.path.join(self.root, "eval.py"), EVAL + "# tweak\n")
        git(self.root, "commit", "-qam", "tweak the metric")
        write(os.path.join(self.root, "eval.py"), EVAL)
        git(self.root, "commit", "-qam", "undo")
        r = self.gs("integrity", "spec", cwd=self.root)
        names = {c["check"]: c for c in jload(os.path.join(self.root, "audit", "spec.json"))["checks"]}
        self.assertFalse(names["no commit to protocol files after the seal"]["ok"], r.out)
        self.assertIn("tweak the metric", names["no commit to protocol files after the seal"]["detail"])
        self.assertNotIn("C_base", names["no commit to protocol files after the seal"]["detail"])

    def test_tampered_split(self):
        write(os.path.join(self.root, ".researchrsi", "task_card.md"), FILLED_CARD)
        self.assertEqual(self.gs("exp", "seal", cwd=self.root).returncode, 0)
        with open(os.path.join(self.tmp, "hookstate", "sealed", "data", "test.csv"), "a") as f:
            f.write("10\n")
        r = self.gs("integrity", "spec", cwd=self.root)
        self.assertEqual(r.returncode, 1, r.out)
        self.assertTrue(any("does not match its seal hash" in f for f in
                            jload(os.path.join(self.root, "audit", "spec.json"))["findings"]))


BIB = """@inproceedings{lovelace2023,
  title = {Analytical Engines for Learning},
  author = {Lovelace, Ada},
  booktitle = {International Conference on Learning Representations},
  year = {2023}
}
"""


class References(Base):
    def run_refs(self, d, statuses):
        def fake(ref, cache):
            st = statuses.get(ref.get("key"), "ok")
            issues = [] if st == "ok" else [("error", "NOT_FOUND", "no record")]
            return {"status": st, "issues": issues, "match": {"title": ref.get("title"), "year": "2023"}
                    if st == "ok" else None}
        orig = cite.check_ref
        cite.check_ref = fake
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = cli.main(["integrity", "references", "--paper", d, "--session", os.path.join(self.tmp, "none"),
                               "--out", os.path.join(self.tmp, "audit", "references.json")])
        finally:
            cite.check_ref = orig
        return rc, jload(os.path.join(self.tmp, "audit", "references.json"))

    def test_verified_and_missing(self):
        d = self.paper()
        write(os.path.join(d, "references.bib"), BIB)
        write(os.path.join(d, "sections", "2_related.tex"), "\\section{Related Work}\nEngines~\\citep{lovelace2023}.\n")
        rc, rec = self.run_refs(d, {})
        self.assertEqual((rc, rec["status"], rec["item"]), (0, "pass", "references"))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "audit", "references", "report.jsonl")))
        rc, rec = self.run_refs(d, {"lovelace2023": "error"})
        self.assertEqual((rc, rec["status"]), (1, "fail"))
        self.assertIn("lovelace2023 (error)", rec["findings"][0])
        write(os.path.join(d, "sections", "2_related.tex"), "\\section{Related Work}\nGhosts~\\citep{ghost2020}.\n")
        rc, rec = self.run_refs(d, {})
        self.assertEqual(rec["status"], "fail")
        self.assertTrue(any("ghost2020" in f for f in rec["findings"]), rec["findings"])

    def test_unreached_source_goes_to_the_auditor(self):
        d = self.paper()
        write(os.path.join(d, "references.bib"), BIB)
        write(os.path.join(d, "sections", "2_related.tex"), "\\section{Related Work}\nEngines~\\citep{lovelace2023}.\n")
        orig = cite.check_ref
        cite.check_ref = lambda ref, cache: {"status": "error", "match": None,
                                             "issues": [("error", "LOOKUP_FAILED", "HTTP 429")]}
        out = os.path.join(self.tmp, "audit", "references.json")
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = cli.main(["integrity", "references", "--paper", d, "--session", os.path.join(self.tmp, "none"),
                               "--out", out])
        finally:
            cite.check_ref = orig
        rec = jload(out)
        self.assertEqual((rc, rec["status"], rec["findings"]), (0, "open", []))
        self.assertEqual([x["key"] for x in rec["auditor_checks"]], ["lovelace2023"])

        def close():
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                try:
                    return cli.main(["integrity", "close", "references", "--session", os.path.join(self.tmp, "none"),
                                     "--out", out])
                except SystemExit as e:
                    return e.code
        rec["auditor_checks"][0]["status"] = "verified"
        write(out, json.dumps(rec))
        self.assertNotEqual(close(), 0, "a verified reference needs a source")
        rec["auditor_checks"][0]["source"] = "https://doi.org/10.1000/xyz123"
        write(out, json.dumps(rec))
        self.assertEqual(close(), 0)
        self.assertEqual(jload(out)["status"], "pass")
        rec["auditor_checks"][0]["status"] = "refuted"
        write(out, json.dumps(rec))
        self.assertEqual(close(), 1)
        self.assertEqual(jload(out)["status"], "fail")


METHOD = """% Method
\\section{Method}
\\label{sec:method}

We add a gate after each layer. The gate is a sigmoid of a learned scalar.

\\begin{equation}
h' = \\sigma(a) h
\\end{equation}
"""


class MethodCode(Base):
    def test_checklist_and_close(self):
        repo = os.path.join(self.tmp, "code")
        os.makedirs(repo)
        write(os.path.join(repo, "model.py"), "x = 1\n")
        git(repo, "init", "-q", ".")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "base")
        base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        write(os.path.join(repo, "model.py"), "x = 1\ngate = 2\n")
        write(os.path.join(repo, "log.py"), "print(1)\n")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "gate")
        best = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        d = self.paper()
        write(os.path.join(d, "sections", "3_method.tex"), METHOD)
        out = os.path.join(self.tmp, "audit", "method-code.json")
        r = self.gs("integrity", "method-code", "--paper", d, "--repo", repo, "--commit", best, "--base", base,
                    "--out", out)
        self.assertEqual(r.returncode, 0, r.out)
        rec = jload(out)
        self.assertEqual(rec["status"], "open")
        paper_items = [x for x in rec["items"] if x["origin"] == "paper"]
        code_items = [x for x in rec["items"] if x["origin"] == "code"]
        self.assertEqual(len(paper_items), 2)
        self.assertEqual(paper_items[0]["where"], "sections/3_method.tex:5")
        self.assertEqual(sorted(x["code"] for x in code_items), ["log.py", "model.py"])
        r = self.gs("integrity", "close", "method-code", "--out", out)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("still open", r.out)
        for x in rec["items"]:
            if x["origin"] == "paper":
                x.update(code="model.py:2", status="match")
            elif x["code"] == "model.py":
                x.update(paper="sections/3_method.tex:5", status="match")
            else:
                x.update(status="not-method", note="logging only")
        jsave(out, rec)
        r = self.gs("integrity", "close", "method-code", "--out", out)
        self.assertEqual(r.returncode, 0, r.out)
        self.assertEqual(jload(out)["status"], "pass")
        rec["items"][0].update(status="mismatch", note="the code gates every other layer")
        jsave(out, rec)
        r = self.gs("integrity", "close", "method-code", "--out", out)
        self.assertEqual(r.returncode, 1, r.out)
        self.assertIn("mismatch", jload(out)["findings"][0])
        rec["items"] = rec["items"][1:]
        jsave(out, rec)
        r = self.gs("integrity", "close", "method-code", "--out", out)
        self.assertIn("items removed", r.out)


class StateAcceptsEvidence(unittest.TestCase):
    """The evidence files have the shape `researchrsi audit` reads: "item" names the item, "status" is pass or fail."""

    def test_shape(self):
        from gs import paper_integrity as I, state as S
        rec = I.evidence("score", "pass", [], [])
        self.assertEqual((rec["item"], rec["status"]), ("score", "pass"))
        self.assertEqual(set(I.ITEMS), set(S.AUDIT_ITEMS))


if __name__ == "__main__":
    unittest.main()
