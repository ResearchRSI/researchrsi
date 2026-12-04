"""Tests of gs/ideas.py: the limitation loop (ScientistTwo Sec. 3.1), novelty scores, evolution traces (Sec. 3.3)
and the ranking of the seed pool by descending novelty. No network."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN)

from gs import cli, ideas  # noqa: E402

CARD = """---
id: {id}
title: {title}
mode: original
move: fix-weakness
evidence: E1
candidate: {cand}
status: {status}
novelty: {novelty}
{extra}significance: 3
originality: 3
feasibility: 4
testability: 4
fit: 3
---

# {id}: {title}

## Hypothesis
On the shifted stream, betting over step sizes keeps coverage within 1 point of the target.

## Closest prior work
Adaptive conformal inference (arxiv:2205.12345) fixes the step size in advance; this idea removes it.

## Minimal experiment
- Data: 3 shifted streams, 5 seeds each.

## Kill criterion
Stop if coverage error is above 2 points on 2 of 3 streams.

## Scores
- significance: matters to anyone running online conformal prediction
- originality: a new update rule
- feasibility: CPU only
- testability: one metric
- fit: matches the brief
"""


class IdeaCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gs-ideas-")
        self.cwd = os.getcwd()
        os.chdir(self.tmp)
        self.d = os.path.join(self.tmp, "research", "ideas", "toy")
        code, _ = self.gs("ideas", "init", self.d, "--mode", "original", "--depth", "quick")
        self.assertEqual(code, 0)

    def tearDown(self):
        os.chdir(self.cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def gs(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
                err.write(str(e.code))
        self.last_err = err.getvalue()
        return code, out.getvalue()

    def write(self, rel, text):
        p = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return p

    def card(self, cid, score=None, source=None, evolved_from=None, status="developed", novelty="probe-overlap",
             cand=None, title=None):
        extra = "closest: arxiv:2205.12345\n"
        if score is not None:
            extra += f"novelty_score: {score}\n"
        if source:
            extra += f"source: {source}\n"
        if evolved_from:
            extra += f"evolved_from: {evolved_from}\n"
        if status == "dropped":
            extra += "reason: ranked out\n"
        return self.write(f"cards/{cid}.md", CARD.format(id=cid, title=title or f"Idea {cid}", cand=cand or "C01",
                                                         status=status, novelty=novelty, extra=extra))

    def pool(self, cands=("C01",)):
        """evidence.csv, candidates.csv and a probe file, so that check has a consistent folder."""
        self.write("evidence.csv", "id,type,statement,source,location,basis,round\n"
                   "E1,limitation,ACI needs a step size chosen in advance,arxiv:2205.12345,Sec 3,stated,\n")
        rows = "".join(f"{c},Idea {c},fix-weakness,E1,developed,,probe-overlap,arxiv:2205.12345\n" for c in cands)
        self.write("candidates.csv", "id,title,move,evidence,status,reason,novelty,closest\n" + rows)
        self.write("probes/C01-q1.jsonl", json.dumps({"key": "arxiv:2205.12345", "arxiv": "2205.12345",
                                                     "title": "Online Conformal Inference under Distribution Shift"})
                   + "\n")

    def check(self, *extra):
        code, out = self.gs("ideas", "check", self.d, *extra)
        return code, [line[8:] for line in out.splitlines() if line.startswith("PROBLEM ")]


class TestLimitationLoop(IdeaCase):
    def add(self, rnd, statement, *extra):
        return self.gs("ideas", "limitations", "add", self.d, "--round", str(rnd), "--statement", statement,
                       "--source", "arxiv:2205.12345", "--location", "Sec 3", *extra)

    def test_extract_verify_until_sufficient(self):
        self.assertEqual(self.add(1, "The step size is fixed in advance")[0], 0)
        self.assertEqual(self.add(1, "Coverage is only long-run")[0], 0)
        code, _ = self.gs("ideas", "limitations", "verify", self.d, "--round", "1", "--sufficient", "no",
                          "--reason", "only optimization limits", "--missing", "evaluation limits")
        self.assertEqual(code, 0, self.last_err)
        self.assertEqual(self.add(2, "Benchmarks use synthetic shifts only", "--type", "evaluation-gap")[0], 0)
        code, _ = self.gs("ideas", "limitations", "verify", self.d, "--round", "2", "--sufficient", "yes",
                          "--reason", "covers method and evaluation")
        self.assertEqual(code, 0)
        code, out = self.gs("ideas", "limitations", "status", self.d, "--json")
        st = json.loads(out)
        self.assertTrue(st["closed"])
        self.assertEqual(st["cap"], 16)
        self.assertEqual([(r["round"], r["rows"], r["sufficient"]) for r in st["rounds"]],
                         [(1, 2, "no"), (2, 1, "yes")])
        # JSON copies for gs/state.py (`researchrsi limitations extract --file`, `verify --evidence`).
        with open(os.path.join(self.d, "limitations", "round-2.json"), encoding="utf-8") as f:
            r2 = json.load(f)
        self.assertEqual((r2["round"], len(r2["limitations"])), (2, 3))
        with open(os.path.join(self.d, "limitations", "round-1.json"), encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["limitations"]), 2)
        with open(os.path.join(self.d, "limitations", "verify-1.json"), encoding="utf-8") as f:
            v1 = json.load(f)
        self.assertEqual((v1["round"], v1["verdict"], v1["feedback"]), (1, "insufficient", "evaluation limits"))
        with open(os.path.join(self.d, "limitations", "verify-2.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["verdict"], "sufficient")
        with open(os.path.join(self.d, "evidence.csv"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("E3,evaluation-gap,Benchmarks use synthetic shifts only", text)
        # Closed: nothing more is added.
        self.assertNotEqual(self.add(3, "late")[0], 0)

    def test_rounds_are_in_order_and_need_rows(self):
        self.assertNotEqual(self.add(2, "skips round 1")[0], 0)
        code, _ = self.gs("ideas", "limitations", "verify", self.d, "--round", "1", "--sufficient", "yes",
                          "--reason", "nothing to verify")
        self.assertNotEqual(code, 0)
        self.add(1, "one row")
        code, _ = self.gs("ideas", "limitations", "verify", self.d, "--round", "1", "--sufficient", "no",
                          "--reason", "too few")
        self.assertNotEqual(code, 0, "an insufficient verdict must say what is missing")
        self.assertNotEqual(self.gs("ideas", "limitations", "add", self.d, "--round", "1", "--statement", "x",
                                    "--basis", "shown")[0], 0, "a shown row needs a source")

    def test_cap_from_flag_and_from_session_config(self):
        self.add(1, "a")
        self.gs("ideas", "limitations", "verify", self.d, "--round", "1", "--sufficient", "no", "--reason", "r",
                "--missing", "m", "--max-rounds", "2")
        self.add(2, "b", "--max-rounds", "2")
        code, out = self.gs("ideas", "limitations", "verify", self.d, "--round", "2", "--sufficient", "no",
                            "--reason", "r", "--missing", "m", "--max-rounds", "2")
        self.assertEqual(code, 0)
        self.assertIn("cap of 2 rounds", out)
        st = json.loads(self.gs("ideas", "limitations", "status", self.d, "--json", "--max-rounds", "2")[1])
        self.assertTrue(st["closed"])
        os.makedirs(os.path.join(self.tmp, ".researchrsi"))
        with open(os.path.join(self.tmp, ".researchrsi", "config.json"), "w") as f:
            json.dump({"max_limitation_rounds": 5}, f)
        st = json.loads(self.gs("ideas", "limitations", "status", self.d, "--json")[1])
        self.assertEqual(st["cap"], 5)
        self.assertFalse(st["closed"])  # under a cap of 5, round 3 is open

    def test_check_blocks_an_open_loop(self):
        self.pool()
        self.card("I01", score=4)
        code, problems = self.check()
        self.assertEqual(code, 0, problems)
        self.add(1, "a")
        code, problems = self.check()
        self.assertEqual(code, 1)
        self.assertTrue(any("limitation loop is open at round 1" in p for p in problems), problems)


class TestCardsAndRank(IdeaCase):
    def test_valid_folder_passes_check(self):
        self.pool()
        self.card("I01", score=4)
        code, problems = self.check()
        self.assertEqual(code, 0, problems)

    def test_novelty_score_and_checked_status(self):
        self.pool()
        self.card("I01", score=7)
        self.assertTrue(any("novelty_score '7'" in p for p in self.check()[1]))
        self.card("I01", novelty="checked-novel")
        problems = self.check()[1]
        self.assertTrue(any("no novelty_score" in p for p in problems), problems)

    def test_evolved_ideas_cite_their_traces(self):
        self.pool(("C01", "C02", "C03"))
        self.card("I01", score=3)
        self.card("I02", score=2, cand="C02")
        self.card("I03", score=4, source="evolved", cand="C03")
        self.assertTrue(any("must cite the traces" in p for p in self.check()[1]))
        self.card("I03", score=4, source="evolved", evolved_from="I01=Great", cand="C03")
        self.assertTrue(any("needs a label Good or Bad" in p for p in self.check()[1]))
        self.card("I03", score=4, source="evolved", evolved_from="I09=Good", cand="C03")
        self.assertTrue(any("cites I09" in p for p in self.check()[1]))
        self.card("I03", score=4, source="evolved", evolved_from="I01=Good; I02=Bad", cand="C03")
        code, problems = self.check()
        self.assertEqual(code, 0, problems)
        self.card("I01", score=3, evolved_from="I02=Bad")
        self.assertTrue(any("a seed idea has evolved_from" in p for p in self.check()[1]))

    def test_trace_labels_agree_with_the_session(self):
        self.pool(("C01", "C02", "C03"))
        self.card("I01", score=3)
        self.card("I02", score=2, cand="C02")
        self.card("I03", score=4, source="evolved", evolved_from="I01=Good; I02=Bad", cand="C03")
        os.makedirs(os.path.join(self.tmp, ".researchrsi"))
        with open(os.path.join(self.tmp, ".researchrsi", "config.json"), "w") as f:
            json.dump({}, f)
        with open(os.path.join(self.tmp, ".researchrsi", "state.json"), "w") as f:
            json.dump({"ideas": {"I01": {"card": "research/ideas/toy/cards/I01.md", "label_subset": "Bad",
                                         "label_full": None},
                                 "I02": {"card": "research/ideas/toy/cards/I02.md", "label_subset": "Good",
                                         "label_full": "Bad"}}}, f)
        problems = self.check()[1]
        self.assertTrue(any("the session labels it Bad" in p and "I01" in p for p in problems), problems)
        self.assertFalse(any("I02" in p for p in problems), problems)

    def test_rank_sorts_the_seed_pool_by_descending_novelty(self):
        self.card("I01", score=3)
        self.card("I02", score=5, cand="C02")
        self.card("I03", cand="C03")                      # not yet scored: last
        self.card("I04", score=5, cand="C04")             # tie with I02: id order
        self.card("I05", score=4, cand="C05", status="dropped")
        self.card("I06", score=5, cand="C06", source="evolved", evolved_from="I01=Good")
        self.card("I07", score=4, cand="C07", source="initial")  # h0 belongs to the seed pool
        code, out = self.gs("ideas", "rank", self.d, "--json")
        self.assertEqual(code, 0, self.last_err)
        r = json.loads(out)
        self.assertEqual([(x["id"], x["novelty_score"]) for x in r["ideas"]],
                         [("I02", 5), ("I04", 5), ("I07", 4), ("I01", 3), ("I03", None)])
        self.assertEqual([x["rank"] for x in r["ideas"]], [1, 2, 3, 4, 5])
        self.assertEqual(r["unscored"], ["I03"])
        self.assertEqual([s["id"] for s in r["skipped"]], ["I05"])
        self.assertTrue(os.path.isabs(r["ideas"][0]["card"]))
        r = json.loads(self.gs("ideas", "rank", self.d, "--json", "--source", "all")[1])
        self.assertEqual(r["ideas"][0]["id"], "I02")
        ev = next(x for x in r["ideas"] if x["id"] == "I06")
        self.assertEqual(ev["evolved_from"], [{"id": "I01", "label": "Good"}])
        code, text = self.gs("ideas", "rank", self.d)
        self.assertIn("unscored (run a novelty check first): I03", text)

    def test_weighted_rank_is_kept(self):
        self.card("I01", score=3)
        self.card("I02", score=5, cand="C02")
        code, out = self.gs("ideas", "rank", self.d, "--by", "weighted", "--draws", "50")
        self.assertEqual(code, 0, self.last_err)
        self.assertIn("# Idea ranking", out)
        self.assertTrue(os.path.exists(os.path.join(self.d, "ranking.md")))

    def test_trace_parser(self):
        self.assertEqual(ideas.parse_traces("H2=Good; H5=bad"), [("H2", "Good"), ("H5", "Bad")])
        self.assertEqual(ideas.parse_traces("H2"), [("H2", None)])
        self.assertEqual(ideas.final_label({"label_subset": "Good", "label_full": "Engineer"}), None)


if __name__ == "__main__":
    unittest.main()
