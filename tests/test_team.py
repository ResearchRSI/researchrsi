"""Tests of the research team of scientist mode (plan v5): stance cards with hypotheses, the debate tournament
(Swiss pairing, Elo, verdict validation, synthesis), the hypothesis ledger and its label gate, the lab notebook, and
the stage flow through `researchrsi next` / `researchrsi advance` in both modes."""
import json
import os
import subprocess
import sys
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gs import debate as D  # noqa: E402
from gs import hyp as H  # noqa: E402
from gs import ideas as I  # noqa: E402
from test_state import Base, read, write  # noqa: E402

CARD_HYP = """
## Hypotheses
- H1: Recalibrating the softmax lowers the worst-case risk.
  - prediction: risk objective, lower, by at least 0.002, on the subset dev seeds
  - falsifier: the paired gain interval includes zero
- H2: The gain comes from the rare classes.
  - prediction: per-class risk, lower on the two rarest classes, not on the others
  - falsifier: the rare-class risk does not move
"""


class Units(unittest.TestCase):
    def test_parse_bullet_and_heading_forms(self):
        hs = H.parse(CARD_HYP.split("## Hypotheses", 1)[1])
        self.assertEqual([h["id"] for h in hs], ["H1", "H2"])
        self.assertEqual(H.problems(hs), [])
        self.assertIn("0.002", hs[0]["prediction"])
        heading = "### H1: A statement\nPrediction: acc higher by 1 point on the subset\nFalsifier: no change\n"
        hs = H.parse(heading)
        self.assertEqual(H.problems(hs), [])
        self.assertTrue(H.problems(H.parse("- H1: only a statement\n")))
        self.assertTrue(H.problems([]))
        self.assertTrue(H.problems(H.parse("- H1: <a falsifiable statement>\n  - prediction: x\n  - falsifier: y\n")))

    def test_elo(self):
        self.assertAlmostEqual(D.expected(1200, 1200), 0.5)
        a, b = D.elo(1200, 1200, 1.0, 32)
        self.assertAlmostEqual(a, 1216)
        self.assertAlmostEqual(b, 1184)
        a, b = D.elo(1400, 1200, 0.0, 32)        # an upset moves the ratings more
        self.assertGreater(1400 - a, 16)
        self.assertAlmostEqual(a + b, 2600)       # Elo is zero-sum
        a, b = D.elo(1200, 1200, 0.5, 32)
        self.assertAlmostEqual(a, 1200)

    def fake(self, ids, ratings=None, rounds=()):
        st = {"ideas": {i: {"source": "seed", "seq": k, "novelty_score": 3, "round": None}
                        for k, i in enumerate(ids)},
              "tournament": {"ratings": dict(ratings or {i: 1200.0 for i in ids}), "rounds": list(rounds),
                             "debates": []}}
        return st

    def test_swiss_pairs_neighbours_without_rematch(self):
        st = self.fake(["a", "b", "c", "d"], {"a": 1300, "b": 1250, "c": 1150, "d": 1100})
        pairs, bye = D.next_pairs(st)
        self.assertEqual(pairs, [["a", "b"], ["c", "d"]])
        self.assertIsNone(bye)
        st["tournament"]["rounds"].append({"round": 1, "pairs": pairs})
        pairs, _ = D.next_pairs(st)
        self.assertEqual(pairs, [["a", "c"], ["b", "d"]])
        st["tournament"]["rounds"].append({"round": 2, "pairs": pairs})
        pairs, _ = D.next_pairs(st)
        self.assertEqual(pairs, [["a", "d"], ["b", "c"]])
        st["tournament"]["rounds"].append({"round": 3, "pairs": pairs})
        self.assertEqual(D.next_pairs(st), ([], None), "everyone has met everyone")

    def test_odd_pool_gives_rotating_byes(self):
        st = self.fake(["a", "b", "c"], {"a": 1300, "b": 1200, "c": 1100})
        pairs, bye = D.next_pairs(st)
        self.assertEqual((pairs, bye), ([["a", "b"]], "c"))
        st["tournament"]["rounds"].append({"round": 1, "pairs": pairs, "bye": bye})
        pairs, bye = D.next_pairs(st)
        self.assertNotEqual(bye, "c", "the bye moves on")
        self.assertNotIn(["a", "b"], pairs)


class TeamFlow(Base):
    session = "research/st/team"

    def hcard(self, cid, hyps=True, **fm):
        rel = f"research/ideas/toy/cards/{cid}.md"
        lines = "".join(f"{k}: {v}\n" for k, v in fm.items())
        write(self.p.path(*rel.split("/")), f"---\nid: {cid}\n{lines}---\n# {cid}\n" + (CARD_HYP if hyps else ""))
        return rel

    def add(self, cid, source="seed", score=3, **kw):
        args = ["idea", "add", cid, "--card", self.hcard(cid), "--source", source, "--novelty", self.p.novelty(cid, score)]
        for k, v in kw.items():
            args += [f"--{k}", v]
        return self.p.gs(*args)

    def to_debate(self, n_seed=4, rounds=2):
        self.to_seeds("--mode", "scientist", "--max-rounds", "3", "--n-seed", str(n_seed), "--debate-rounds", str(rounds))
        r = self.p.gs("idea", "add", "h0", "--card", self.hcard("h0", hyps=False), "--source", "initial",
                      "--novelty", self.p.novelty("h0", 3))
        self.refused(r, "no `## Hypotheses` section")
        r = self.p.gs("idea", "add", "h0", "--card", self.hcard("h0", hyps=True), "--source", "initial",
                      "--novelty", self.p.novelty("h0", 3))
        self.assertEqual(r.returncode, 0, r.out)
        for k in range(1, n_seed):
            self.assertEqual(self.add(f"S{k}", score=2 + k % 3).returncode, 0)
        self.assertEqual(self.p.state()["ideas"]["S1"]["hypotheses"][0]["status"], "untested")
        self.p.must("advance")
        self.assertEqual(self.p.state()["stage"], "debate")

    def transcript(self, folder, a, b):
        files = []
        for name in (f"advocate-{a}.md", f"advocate-{b}.md", "skeptic.md"):
            write(self.p.path(*folder.split("/"), name), f"# {name}\nargument\n")
            files.append(f"{folder}/{name}")
        return files

    def verdict(self, did, a, b, winner, folder=None, synthesis=None, drop=(), **over):
        folder = folder or f"{self.p.config()['paths']['ideas']}/debates/{did}"
        rec = {"debate": did, "a": a, "b": b, "winner": winner,
               "criteria": {c: {"a": 4, "b": 3, "why": "because"} for c in D.CRITERIA},
               "reason": "a careful lab would run the winner first", "transcript": self.transcript(folder, a, b),
               "synthesis": synthesis}
        for k in drop:
            rec.pop(k, None)
        rec.update(over)
        return self.p.json_file(f"{folder}/verdict.json", rec)

    def play_round(self, winner_first=True, synthesis_on=None):
        n = self.p.next()
        self.assertTrue(n["debates"])
        for x in n["debates"]:
            syn = {"title": "merge", "rationale": "one fixes the other's risk"} if synthesis_on == x["id"] else None
            win = x["a"] if winner_first else x["b"]
            self.p.must("debate", "record", "--file", self.verdict(x["id"], x["a"], x["b"], win, synthesis=syn))
        return n["debates"]

    # ---- tests
    def test_default_mode_is_scientist_with_one_extra_seed(self):
        r = self.p.gs("init", "--problem", "x")
        self.assertEqual(r.returncode, 0, r.out)
        cfg = self.p.config()
        self.assertEqual(cfg["mode"], "scientist")
        self.assertEqual(cfg["n_seed"], 6)
        self.assertEqual((cfg["debate_rounds"], cfg["seed_order"], cfg["elo_k"], cfg["elo_start"]), (3, "elo", 32, 1200))
        self.assertEqual(cfg["paths"]["notebook"], "research/notebook.md")

    def test_debate_flow_ratings_synthesis_and_elo_order(self):
        self.to_debate(n_seed=4, rounds=2)
        n = self.p.next()
        self.assertEqual(n["mode"], "scientist")
        self.assertIn("researchrsi:advocate", n["allowed_agents"])
        self.assertFalse(n["can_advance"])
        self.refused(self.p.gs("advance"), "not paired")
        self.p.must("tourney", "pair")
        self.refused(self.p.gs("tourney", "pair"), "open debates")
        n = self.p.next()
        self.assertEqual(len(n["debates"]), 2)
        x = n["debates"][0]
        did, a, b = x["id"], x["a"], x["b"]
        self.assertTrue(os.path.isdir(self.p.path(*x["folder"].split("/"))))
        # verdict validation
        self.refused(self.p.gs("debate", "record", "--file", self.verdict(did, b, a, b)), "the file says")
        self.refused(self.p.gs("debate", "record", "--file", self.verdict(did, a, b, "zzz")), "winner must be")
        self.refused(self.p.gs("debate", "record", "--file", self.verdict(did, a, b, a, drop=("reason",))), "reason")
        bad = {c: {"a": 4, "b": 9, "why": "w"} for c in D.CRITERIA}
        self.refused(self.p.gs("debate", "record", "--file", self.verdict(did, a, b, a, criteria=bad)), "1 to 5")
        self.refused(self.p.gs("debate", "record", "--file", self.verdict(did, a, b, a, transcript=[])), "transcript")
        self.refused(self.p.gs("debate", "record", "--file",
                               self.verdict(did, a, b, a, folder="elsewhere")), "not in the debate folder")
        self.refused(self.p.gs("debate", "record", "--file", self.verdict("r9-x-vs-y", a, b, a)), "not an open debate")
        # one valid verdict per debate; the first proposes a synthesis
        self.p.must("debate", "record", "--file", self.verdict(did, a, b, a, synthesis={"title": "t", "rationale": "r"}))
        self.refused(self.p.gs("debate", "record", "--file", self.verdict(did, a, b, a)), "already recorded")
        t = self.p.state()["tournament"]
        self.assertAlmostEqual(t["ratings"][a], 1216)
        self.assertAlmostEqual(t["ratings"][b], 1184)
        y = n["debates"][1]
        self.p.must("debate", "record", "--file", self.verdict(y["id"], y["a"], y["b"], y["b"]))
        # synthesis enters at the parents' mean rating, once per debate
        r = self.add("Y1", source="synthesis")
        self.refused(r, "--debate")
        r = self.add("Y1", source="synthesis", debate=y["id"])
        self.refused(r, "proposed no synthesis")
        self.p.must("idea", "add", "Y1", "--card", self.hcard("Y1"), "--source", "synthesis", "--debate", did,
                    "--novelty", self.p.novelty("Y1", 4))
        st = self.p.state()
        self.assertAlmostEqual(st["tournament"]["ratings"]["Y1"], 1200)
        self.assertEqual(st["tournament"]["debates"][0]["synthesis"], "Y1")
        self.refused(self.add("Y2", source="synthesis", debate=did), "already registered")
        # round 2: no rematch, then the tournament is done
        self.p.must("tourney", "pair")
        st = self.p.state()
        r1 = {frozenset(p) for p in st["tournament"]["rounds"][0]["pairs"]}
        r2 = {frozenset(p) for p in st["tournament"]["rounds"][1]["pairs"]}
        self.assertFalse(r1 & r2)
        self.assertEqual(st["tournament"]["rounds"][1]["bye"] is not None, True, "five ideas: one bye")
        self.play_round()
        self.refused(self.p.gs("tourney", "pair"), "the tournament is done")
        self.p.must("advance")
        st = self.p.state()
        self.assertEqual(st["stage"], "baseline")
        r = st["tournament"]["ratings"]
        self.assertEqual(st["seed_order"], sorted(r, key=lambda i: -r[i])[:len(st["seed_order"])])
        self.assertEqual(st["seed_rank"], "elo")
        # round 0 takes the top n0 by Elo
        self.record_baseline()
        self.p.must("advance")
        st = self.p.state()
        r0 = sorted((x["scheduled_seq"], i) for i, x in st["ideas"].items() if x["round"] == 0)
        self.assertEqual([i for _, i in r0], st["seed_order"][:2])

    def test_hypothesis_gate_on_labels(self):
        self.to_debate(n_seed=2, rounds=1)
        self.p.must("tourney", "pair")
        self.play_round()
        self.p.must("advance")
        self.record_baseline()
        self.p.must("advance")
        iid = self.p.next()["pending"][0]["id"]
        self.assertEqual([h["status"] for h in self.p.next()["pending"][0]["hypotheses"]], ["untested", "untested"])
        r, e, runs = self.step_idea(iid, "subset", "Engineer")
        self.refused(r, "have no status")
        ev = f"{e}/analysis/verdicts.json"
        # evidence rules
        self.refused(self.p.gs("hyp", "set", iid, "H1", "--status", "supported", "--evidence", "sota.json",
                               "--reason", "r"), "not under the experiments root")
        fin = self.p.json_file(f"{e}/final/x/metrics.json", {"acc": 1})
        self.refused(self.p.gs("hyp", "set", iid, "H1", "--status", "supported", "--evidence", fin,
                               "--reason", "r"), "sealed-test record")
        self.refused(self.p.gs("hyp", "set", iid, "H9", "--status", "supported", "--evidence", ev,
                               "--reason", "r"), "no hypothesis H9")
        self.refused(self.p.gs("hyp", "set", iid, "H1", "--status", "supported", "--evidence", ev), "--reason")
        self.p.must("hyp", "set", iid, "H1", "--status", "supported", "--evidence", ev, "--reason", "gain held")
        r = self.p.gs("idea", "label", iid, "--phase", "subset", "--label", "Engineer", "--reason", "c",
                      "--experiments", e)
        self.refused(r, "H2")
        hj = self.p.json_file(f"{e}/analysis/hypotheses.json", {"idea": iid, "experiments": e, "hypotheses": [
            {"id": "H1", "status": "supported", "evidence": ev, "reason": "gain held"},
            {"id": "H2", "status": "refuted", "evidence": ev, "reason": "rare classes unchanged"}]})
        self.p.must("hyp", "set", iid, "--file", hj)
        self.p.must("idea", "label", iid, "--phase", "subset", "--label", "Engineer", "--reason", "c", "--experiments", e)
        st = self.p.state()
        h1 = st["ideas"][iid]["hypotheses"][0]
        self.assertEqual((h1["status"], len(h1["history"])), ("supported", 1))
        # after a label, the next label needs fresh statuses
        r, e2, _ = self.step_idea(iid, "subset", "Bad", good_values=False)
        self.refused(r, "since the previous label")
        out = json.loads(self.p.must("hyp", "list", "--idea", iid, "--json").stdout)
        self.assertEqual([h["status"] for h in out[iid]], ["supported", "refuted"])

    def test_failed_validation_needs_no_hypotheses(self):
        self.to_debate(n_seed=2, rounds=1)
        self.p.must("tourney", "pair")
        self.play_round()
        self.p.must("advance")
        self.record_baseline()
        self.p.must("advance")
        iid = self.p.next()["pending"][0]["id"]
        e, _ = self.p.exp_folder(self.p.uniq("viol"), supports=False, values=self.LOSE)
        self.p.validate(e, "fail")
        self.p.must("idea", "label", iid, "--phase", "subset", "--label", "Bad", "--reason", "rule broken",
                    "--experiments", e)

    def test_scientisttwo_mode_is_the_faithful_loop(self):
        self.to_seeds("--mode", "scientisttwo", "--n-seed", "2")
        self.p.must("idea", "add", "h0", "--card", self.hcard("h0", hyps=False), "--source", "initial",
                    "--novelty", self.p.novelty("h0", 3))
        self.p.must("idea", "add", "S1", "--card", self.hcard("S1", hyps=False), "--source", "seed",
                    "--novelty", self.p.novelty("S1", 4))
        n = self.p.next()
        self.assertEqual(n["mode"], "scientisttwo")
        self.assertNotIn("researchrsi:proposer", n["allowed_agents"])
        self.p.must("advance")
        self.assertEqual(self.p.state()["stage"], "baseline", "no debate stage")
        self.refused(self.add("Y1", source="synthesis", debate="r1-x-vs-y"), "scientist mode only")
        self.record_baseline()
        self.p.must("advance")
        st = self.p.state()
        r0 = sorted((x["scheduled_seq"], i) for i, x in st["ideas"].items() if x["round"] == 0)
        self.assertEqual([i for _, i in r0], ["S1", "h0"], "novelty order")
        r, _, _ = self.step_idea("S1", "subset", "Bad", good_values=False)
        self.assertEqual(r.returncode, 0, r.out)

    def test_pool_of_one_skips_the_debate(self):
        self.to_seeds("--mode", "scientist", "--n-seed", "1")
        self.p.must("idea", "add", "h0", "--card", self.hcard("h0"), "--source", "initial",
                    "--novelty", self.p.novelty("h0", 3))
        self.p.must("advance")
        n = self.p.next()
        self.assertEqual(n["step"], "skip")
        self.assertTrue(n["can_advance"])
        self.p.must("advance")
        self.assertEqual(self.p.state()["stage"], "baseline")

    def test_notebook(self):
        self.to_seeds("--mode", "scientist")
        self.refused(self.p.gs("note", "add", "--kind", "finding", "--text", "temperature alone helps the risk"),
                     "--evidence")
        self.refused(self.p.gs("note", "add", "--kind", "question", "--text", "short"), "full sentence")
        self.refused(self.p.gs("note", "add", "--kind", "question", "--text", "is the fold too small here?",
                               "--idea", "nope"), "unknown idea")
        ev = self.p.json_file("research/experiments/x/analysis/verdicts.json", {"claims": {}})
        self.p.must("note", "add", "--kind", "finding", "--text", "temperature alone helps the risk",
                    "--evidence", ev, "--author", "analyst")
        procs = [subprocess.Popen([sys.executable, "-m", "gs.cli", "note", "add", "--kind", "question", "--text",
                                   f"does question {k} hold on the full set?", "--session", self.session],
                                  cwd=self.p.root, env=self.p.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                 for k in range(6)]
        for pr in procs:
            pr.communicate()
            self.assertEqual(pr.returncode, 0)
        notes = json.loads(self.p.must("note", "list", "--json").stdout)
        self.assertEqual(len(notes), 7)
        self.assertEqual(sorted(n["seq"] for n in notes), list(range(1, 8)), "parallel writers get unique seqs")
        self.assertEqual(set(notes[0]), {"seq", "when", "kind", "idea", "text", "evidence", "author"})
        md = read(self.p.path("research", "notebook.md"))
        self.assertIn("## Findings", md)
        self.assertIn("temperature alone helps the risk", md)
        self.assertIn("notebook: 7 note(s)", self.p.must("status").stdout)

    def test_protocol_question_holds_the_loop_until_a_person_answers(self):
        self.to_seeds("--mode", "scientist")
        ev = self.p.json_file("research/experiments/x/analysis/verdicts.json", {"claims": {}})
        self.refused(self.p.gs("note", "add", "--kind", "protocol", "--text", "the baseline adds too little noise"),
                     "--evidence")
        self.p.must("note", "add", "--kind", "protocol", "--text", "the baseline adds too little noise to be private",
                    "--evidence", ev, "--author", "analyst")
        n = self.p.next()
        self.assertEqual(n["protocol_questions"], [1])
        self.assertTrue(n["stop_allowed"])
        self.assertFalse(n["can_advance"])
        self.assertTrue(any(g["id"] == "protocol" for g in n["gate_open"]))
        self.refused(self.p.gs("advance"), "wait for a person")
        md = read(self.p.path("research", "notebook.md"))
        self.assertIn("## Protocol questions (a person decides)", md)
        self.assertIn("Open: the loop waits", md)
        self.refused(self.p.gs("note", "answer", "1", "--text", "ok"), "full sentence")
        self.p.must("note", "answer", "1", "--text", "Use the private baseline with rows clipped to norm 1.")
        self.refused(self.p.gs("note", "answer", "1", "--text", "Use the private baseline instead."), "already")
        n = self.p.next()
        self.assertEqual(n["protocol_questions"], [])
        self.assertFalse(any(g["id"] == "protocol" for g in n["gate_open"]))
        self.assertIn("Answer (", read(self.p.path("research", "notebook.md")))
        self.assertIn("protocol question 1 answered", read(os.path.join(self.p.root, self.session, "log.md")))

    def test_hyp_sync_after_a_card_revision(self):
        self.to_debate(n_seed=2)
        card = self.p.path("research", "ideas", "toy", "cards", "S1.md")
        write(card, read(card).replace("- H1:", "- H1: (revised)", 1))
        gates = [g for g in self.p.next()["gate_open"] if g["id"] == "hyp.sync"]
        self.assertEqual([g["fix"] for g in gates], ["researchrsi hyp sync S1"])
        self.p.must("hyp", "sync", "S1")
        self.assertTrue(self.p.state()["ideas"]["S1"]["hypotheses"][0]["statement"].startswith("(revised)"))
        self.assertFalse([g for g in self.p.next()["gate_open"] if g["id"] == "hyp.sync"])
        self.assertIn("already matches", self.p.must("hyp", "sync", "S1").stdout)
        s = self.p.state()
        s["ideas"]["S1"]["hypotheses"][0]["status"] = "refuted"
        self.p.set_state(s)
        write(card, read(card).replace("(revised)", "(again)", 1))
        self.refused(self.p.gs("hyp", "sync", "S1"), "fixed")
        self.assertFalse([g for g in self.p.next()["gate_open"] if g["id"] == "hyp.sync"],
                         "a tested idea is not asked to resync")

    def test_ideas_check_wants_hypotheses_in_scientist_mode(self):
        self.to_seeds("--mode", "scientist")
        d = self.p.path("research", "ideas", "toy")
        self.hcard("A1", hyps=True, source="seed")
        self.hcard("A2", hyps=False, source="seed")
        cards, _, _ = I.load_cards(d)
        probs, _ = I.card_loop_problems(d, cards, self.p.d)
        self.assertTrue(any("A2.md" in x and "Hypotheses" in x for x in probs), probs)
        self.assertFalse(any("A1.md" in x and "Hypotheses" in x for x in probs), probs)


if __name__ == "__main__":
    unittest.main()
