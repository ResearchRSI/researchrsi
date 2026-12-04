"""Tests of gs/novelty.py: the reference-paper check of ScientistTwo (App. A.2: two reference papers), the novelty
score and its agreement with the verdict, and the score reaching the card and `researchrsi ideas rank`. Offline: searches go
through FakeNet and the fixtures of test_lit.py."""
import csv
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_lit import NetCase, read_jsonl  # noqa: E402

from gs import novelty  # noqa: E402

KEY_A = "doi:10.1234/cpup.2023"
KEY_B = "arxiv:2205.12345"

IDEA = """# Novelty check: I01

- depth: {depth}
- reference papers: {refs}
- source: ../../cards/I01.md
- target: none
- recent months: 12
- checked on: 2026-11-20

## Idea
Online conformal prediction without a step size: bet over all step sizes with a universal portfolio.

## Elements
- problem: keep long-run coverage of prediction sets under distribution shift
- mechanism: a universal portfolio over step sizes of adaptive conformal inference
- information: none beyond the data stream
- setting: online, arbitrary shift
- claim: coverage error matches the best fixed step size in hindsight

## Vocabulary
- problem: online conformal prediction | adaptive conformal inference
- mechanism: universal portfolio | betting
- setting: distribution shift | nonstationary
"""

ASSESSMENT = """# Assessment

## Position
The idea shares its problem with both reference papers and changes how the step size is set.

## Must compare against
Adaptive conformal inference with a tuned step size (arxiv:2205.12345).

## What would change the verdict
A paper that already bets over step sizes for conformal coverage.
"""

CARD = """---
id: I01
title: Step-size-free online conformal prediction
mode: original
move: fix-weakness
evidence: E1
status: developed
novelty: probe-overlap
closest: arxiv:2205.12345
originality: 3
---

# I01: Step-size-free online conformal prediction

## Closest prior work
Probe: arxiv:2205.12345.
"""


def write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_csv(p, fields, rows):
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


class NoveltyCase(NetCase):
    def setUp(self):
        super().setUp()
        self.ideas = os.path.join(self.tmp, "research", "ideas", "toy")
        self.card = os.path.join(self.ideas, "cards", "I01.md")
        write(self.card, CARD)
        self.d = os.path.join(self.ideas, "novelty", "I01")

    def prepared(self, verdict="partial-overlap", score="4", kind="substantive", compare=(KEY_A, KEY_B), refs=2):
        """A check folder at depth paper, searched, pooled and screened, with comparisons and a verdict."""
        code, _ = self.gs("novelty", "init", self.d, "--card", self.card)
        self.assertEqual(code, 0, self.last_err)
        write(os.path.join(self.d, "idea.md"), IDEA.format(depth="paper", refs=refs))
        write(os.path.join(self.d, "assessment.md"), ASSESSMENT)
        code, _ = self.gs("novelty", "search", self.d, "--block", "conformal", "--block", "portfolio")
        self.assertEqual(code, 0, self.last_err)
        self.assertEqual(self.gs("novelty", "pool", self.d)[0], 0, self.last_err)
        tiers = os.path.join(self.tmp, "tiers.tsv")
        write(tiers, f"{KEY_A}\tclose\tsame problem, bets over experts\n"
                     f"{KEY_B}\trelated\tsame problem, fixed step size\n"
                     "arxiv:2310.11111\tunrelated\n")
        self.assertEqual(self.gs("novelty", "tier", self.d, "--file", tiers)[0], 0, self.last_err)
        rows = [{"contribution": "C1", "key": k, "problem": "same", "mechanism": "partial", "information": "same",
                 "setting": "same", "claim": "partial", "read": "method", "version": "v1", "locations": "Sec 3",
                 "difference": "the step size is learned, not fixed"} for k in compare]
        write_csv(os.path.join(self.d, "comparison.csv"), novelty.COMPARE_FIELDS, rows)
        write_csv(os.path.join(self.d, "contributions.csv"), novelty.CONTRIB_FIELDS, [{
            "id": "C1", "statement": "Online conformal prediction without a step size", "novel_in": "mechanism",
            "verdict": verdict, "closest": KEY_A, "delta": "betting over step sizes replaces a tuned step size",
            "delta_kind": kind, "score": score}])

    def problems(self):
        code, out = self.gs("novelty", "check", self.d)
        return code, [line[8:] for line in out.splitlines() if line.startswith("PROBLEM ")]


class TestPaperDepth(NoveltyCase):
    def test_init_defaults_to_two_reference_papers(self):
        self.assertEqual(self.gs("novelty", "init", self.d, "--card", self.card)[0], 0)
        with open(os.path.join(self.d, "idea.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("- depth: paper", text)
        self.assertIn("- reference papers: 2", text)
        info = novelty.parse_idea(self.d)
        self.assertEqual((info["depth"], info["refs"]), ("paper", 2))
        with open(os.path.join(self.d, "contributions.csv"), encoding="utf-8") as f:
            self.assertEqual(f.readline().strip(), ",".join(novelty.CONTRIB_FIELDS))

    def test_reference_papers_from_session_config(self):
        os.makedirs(os.path.join(self.tmp, ".researchrsi"))
        write(os.path.join(self.tmp, ".researchrsi", "config.json"), json.dumps({"novelty_refs": 3}))
        self.gs("novelty", "init", self.d)
        self.assertEqual(novelty.parse_idea(self.d)["refs"], 3)

    def test_search_writes_numbered_runs_through_lit(self):
        self.gs("novelty", "init", self.d)
        self.assertEqual(self.gs("novelty", "search", self.d, "--block", "conformal")[0], 0, self.last_err)
        self.assertEqual(self.gs("novelty", "search", self.d, "--known", "2301.00001", "--note", "web")[0], 0,
                         self.last_err)
        runs = sorted(os.listdir(os.path.join(self.d, "runs")))
        self.assertEqual(runs, ["01-exact.jsonl", "01-exact.run.json", "02-known-web.jsonl"])
        with open(os.path.join(self.d, "runs", "01-exact.run.json"), encoding="utf-8") as f:
            log = json.load(f)
        self.assertEqual(log["args"]["limit"], novelty.SEARCH_LIMIT["paper"])
        self.assertTrue(read_jsonl(os.path.join(self.d, "runs", "02-known-web.jsonl"))[0]["verified"])

    def test_full_check_report_apply_and_rank(self):
        self.prepared()
        code, problems = self.problems()
        self.assertEqual(code, 0, problems)
        code, out = self.gs("novelty", "report", self.d)
        self.assertEqual(code, 0, self.last_err)
        with open(os.path.join(self.d, "report.md"), encoding="utf-8") as f:
            report = f.read()
        self.assertIn("novelty_score: 4", report)
        self.assertIn("reference_papers: 2", report)
        self.assertIn("compared with 2 reference papers", report)
        # novelty.json is what gs/state.py reads with `researchrsi idea add --novelty`: a numeric score, at least
        # novelty_refs reference papers, the idea's id, and a verdict other than already-done.
        with open(os.path.join(self.d, "novelty.json"), encoding="utf-8") as f:
            rec = json.load(f)
        self.assertEqual((rec["idea"], rec["score"], rec["verdict"], rec["novel"]), ("I01", 4, "partial-overlap", True))
        self.assertEqual(sorted(r["key"] for r in rec["references"]), sorted([KEY_A, KEY_B]))
        self.assertEqual(rec["reference_papers"], 2)
        code, out = self.gs("novelty", "apply", self.d, "--card", self.card)
        self.assertEqual(code, 0, self.last_err)
        with open(self.card, encoding="utf-8") as f:
            card = f.read()
        self.assertIn("novelty: checked-partial", card)
        self.assertIn("novelty_score: 4", card)
        self.assertIn(f"closest: {KEY_A}", card)
        self.assertIn("novelty_report: novelty/I01/report.md", card)
        r = json.loads(self.gs("ideas", "rank", self.ideas, "--json")[1])
        self.assertEqual([(x["id"], x["novelty_score"], x["novelty"]) for x in r["ideas"]],
                         [("I01", 4, "checked-partial")])

    def test_fewer_comparisons_than_reference_papers(self):
        self.prepared(compare=(KEY_A,))
        code, problems = self.problems()
        self.assertEqual(code, 1)
        self.assertTrue(any("compared with 1 paper(s)" in p and "2 reference paper(s)" in p for p in problems),
                        problems)

    def test_score_must_agree_with_the_verdict(self):
        for verdict, score, kind, ok in (("partial-overlap", "", "substantive", False),
                                         ("partial-overlap", "5", "substantive", False),
                                         ("partial-overlap", "3", "cosmetic", False),
                                         ("partial-overlap", "2", "cosmetic", True),
                                         ("partial-overlap", "3", "weak-combination", True)):
            with self.subTest(verdict=verdict, score=score, kind=kind):
                self.prepared(verdict=verdict, score=score, kind=kind)
                code, problems = self.problems()
                score_problems = [p for p in problems if "score" in p]
                self.assertEqual(not score_problems, ok, problems)

    def test_score_rules_for_the_other_verdicts(self):
        cov = {"depth": "quick"}
        for verdict, score, ok in (("already-done", "1", True), ("already-done", "2", False),
                                   ("no-close-prior-work", "4", True), ("no-close-prior-work", "3", False),
                                   ("undetermined", "2", True), ("undetermined", "x", False)):
            with self.subTest(verdict=verdict, score=score):
                got = novelty.score_problems({"comparison": []}, {"C1": {"verdict": verdict, "score": score}}, cov)
                self.assertEqual(not got, ok, got)

    def test_apply_refuses_a_stale_report(self):
        self.prepared()
        self.gs("novelty", "report", self.d)
        with open(os.path.join(self.d, "contributions.csv"), encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        rows[0]["score"] = "3"
        write_csv(os.path.join(self.d, "contributions.csv"), novelty.CONTRIB_FIELDS, rows)
        code, _ = self.gs("novelty", "apply", self.d, "--card", self.card)
        self.assertNotEqual(code, 0)
        with open(self.card, encoding="utf-8") as f:
            self.assertNotIn("novelty_score", f.read())

    def test_deeper_search_is_still_available(self):
        self.prepared()
        write(os.path.join(self.d, "idea.md"), IDEA.format(depth="standard", refs=2))
        code, problems = self.problems()
        self.assertEqual(code, 1)
        self.assertTrue(any("perspectives required at depth standard" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
