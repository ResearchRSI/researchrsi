"""Tests of the writer option (gs/writer.py): ScientistCrew writes the paper when its command is on PATH, else the
built-in drafter. A stand-in `scientistcrew` script records each call and writes what a finished run leaves behind,
so these tests need no network, no Claude and no LaTeX."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import test_state as TS  # noqa: E402
from gs import writer as WR  # noqa: E402
from gs.hooks import g5_paper as G5  # noqa: E402

FAKE = textwrap.dedent('''\
    import json, os, sys, time
    from pathlib import Path
    cmd, args = sys.argv[1], sys.argv[2:]
    work = Path(".scientistcrew")
    work.mkdir(exist_ok=True)
    with open(work / "calls.jsonl", "a") as f:
        f.write(json.dumps({"cmd": cmd, "args": args, "gs_mode": os.environ.get("GS_MODE")}) + "\\n")
    paper = Path("paper")
    if cmd == "init":
        venue = args[args.index("--venue") + 1]
        if venue not in ("default", "iclr") and not (Path(venue) / "main.tex").exists():
            sys.exit("unknown venue " + venue)
        Path("scientistcrew.toml").write_text('[paper]\\nconference = ""          # the target venue\\n')
        paper.mkdir(exist_ok=True)
        if not Path("brief.md").exists():
            Path("brief.md").write_text("# empty brief\\n")
        print("created scientistcrew.toml")
    elif cmd == "run":
        if os.environ.get("FAKE_SC_RUN_RC"):
            sys.exit(int(os.environ["FAKE_SC_RUN_RC"]))
        time.sleep(float(os.environ.get("FAKE_SC_SLEEP", "0")))
        paper.mkdir(exist_ok=True)
        (paper / "sources.py").write_text("# recipes\\n")
        (paper / "main.tex").write_text("Accuracy is 81.8\\\\src{acc_best}.\\n")
        (paper / "main.pdf").write_text("%PDF-1.4 fake\\n")
        (work / "state.json").write_text(json.dumps({"stages": {"story": {"status": "done"},
                                                                "final": {"status": "done"}}}))
        print("all stages done. Paper: paper/main.pdf")
    elif cmd == "check":
        files = args or [str(p) for p in paper.glob("*.tex")]
        bad = [f for f in files if "BAD" in Path(f).read_text()]
        if bad:
            print("FAIL " + bad[0] + ": 99.9 acc_best: the data gives 81.8")
            sys.exit(1)
        print("every tagged number recomputes")
    elif cmd == "build":
        time.sleep(1.1)
        (paper / "main.pdf").write_text("%PDF-1.4 rebuilt\\n")
    elif cmd == "lock":
        print("locked 3 files")
''')


def calls(ws):
    p = os.path.join(ws, ".scientistcrew", "calls.jsonl")
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


class Writer(unittest.TestCase, TS.Flow):
    def setUp(self):
        self.p = TS.Project()
        self.bin = os.path.join(self.p.tmp, "fakebin")
        os.makedirs(self.bin)
        exe = os.path.join(self.bin, "scientistcrew")
        with open(exe, "w", encoding="utf-8") as f:
            f.write(f"#!{sys.executable}\n" + FAKE)
        os.chmod(exe, os.stat(exe).st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
        self.plain_path = os.environ.get("PATH", "")

    def tearDown(self):
        self.p.close()

    def installed(self, on=True):
        self.p.env["PATH"] = (self.bin + os.pathsep + self.plain_path) if on else self.plain_path

    def to_draft(self, *extra):
        self.to_ablate("--paper-format", "article", *extra)
        self.plan()
        self.p.must(*self.ablation_label_args("Good"))
        self.p.must("advance")
        self.assertEqual(self.p.state()["stage"], "draft")
        self.p.finals()

    def ws(self, name="v1"):
        return self.p.path("writer", name)

    # ------------------------------------------------------------ choosing the writer

    def test_auto_uses_scientistcrew_when_installed(self):
        self.installed()
        self.to_draft()
        self.assertEqual(self.p.config()["writer"], "auto")
        n = self.p.next()
        self.assertEqual(n["writer"], "scientistcrew")
        self.assertIn("researchrsi paper write --dir writer/v1 --detach", n["instructions"])
        self.assertTrue(any("paper write --dir writer/v1 --wait 9" in c for c in n["commands"]))
        self.assertIn(TS.stages.qualified("drafter"), n["allowed_agents"], "the drafter stays as the fallback")
        self.assertFalse([w for w in n["warnings"] if w["id"] == "writer"])

    def test_auto_falls_back_to_the_builtin_drafter_with_a_notice(self):
        self.installed(False)
        self.to_draft()
        n = self.p.next()
        self.assertEqual(n["writer"], "builtin")
        self.assertNotIn("paper write", n["instructions"])
        notes = [w["text"] for w in n["warnings"] if w["id"] == "writer"]
        self.assertEqual(len(notes), 1)
        self.assertIn("pip install git+https://github.com/ScientistCrew/scientistcrew", notes[0])

    def test_writer_set_and_init_option(self):
        self.installed()
        self.to_draft("--writer", "builtin")
        self.assertEqual(self.p.config()["writer"], "builtin")
        self.assertEqual(self.p.next()["writer"], "builtin")
        out = self.p.must("paper", "writer", "--set", "scientistcrew").out
        self.assertIn("writer: scientistcrew", out)
        self.assertEqual(self.p.next()["writer"], "scientistcrew")

    def test_session_without_the_key_keeps_the_builtin_drafter(self):
        self.assertEqual(WR.resolve({})[0], "builtin")
        self.assertEqual(WR.resolve({"writer": "builtin"}), ("builtin", None))

    def test_missing_command_is_refused_with_the_install_hint(self):
        self.installed(False)
        self.to_draft()
        r = self.p.gs("paper", "write", "--dir", "writer/v1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("pip install", r.out)

    # ------------------------------------------------------------ the ScientistCrew path

    def test_write_exports_runs_and_registers(self):
        self.installed()
        self.to_draft()
        # a sealed file inside the best's folder must never be exported
        best = self.p.path(*self.best_e.split("/")) if not os.path.isabs(self.best_e) else self.best_e
        sealed = os.path.join(best, "sealed_test.csv")
        TS.write(sealed, "id,label\n1,0\n")
        TS.write(self.p.path(".researchrsi", "task_card.json"),
                 json.dumps({"schema": 1, "locked": True, "sealed": [os.path.relpath(sealed, self.p.root)]}))
        r = self.p.gs("paper", "write", "--dir", "writer/v1", "--name", "Toy")
        self.assertEqual(r.returncode, 0, r.out)
        ws = self.ws()
        man = TS.load_json(os.path.join(ws, "evidence", "manifest.json"))
        paths = [f["path"] for f in man["files"]]
        best_rel = os.path.relpath(best, self.p.root).replace(os.sep, "/")
        self.assertTrue(any(x.startswith(f"evidence/results/{best_rel}/") for x in paths), paths)
        self.assertFalse(any(x.endswith("sealed_test.csv") for x in paths))
        self.assertIn({"from": os.path.relpath(sealed, self.p.root).replace(os.sep, "/"), "why": "sealed test split"},
                      man["skipped"])
        for f in ("task_card.md", "hypotheses.json", "ideas.json", "cards/h0.md"):
            self.assertTrue(os.path.isfile(os.path.join(ws, "evidence", *f.split("/"))), f)
        brief = TS.read(os.path.join(ws, "brief.md"))
        self.assertIn("## Where the results live", brief)
        self.assertIn(f"evidence/results/{best_rel}", brief)
        self.assertIn("never describe a test score as tuned or selected", brief)
        cs = calls(ws)
        self.assertEqual([c["cmd"] for c in cs], ["init", "run"])
        self.assertTrue(all(c["gs_mode"] == "off" for c in cs), "ResearchRSI's hooks are off inside ScientistCrew")
        init = cs[0]["args"]
        self.assertEqual(init[init.index("--venue") + 1], "default")
        meta = TS.load_json(os.path.join(ws, "paper", "paper.json"))
        self.assertEqual((meta["writer"], meta["format"], meta["name"]), ("scientistcrew", "article", "Toy"))
        self.assertTrue(os.path.isfile(os.path.join(ws, "paper", "Toy.pdf")))
        r = self.p.gs("paper", "register", "--dir", "writer/v1/paper")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertEqual(self.p.state()["review"]["paper"], "writer/v1/paper")
        self.assertIn("check", [c["cmd"] for c in calls(ws)], "register reruns PaperAnchor through scientistcrew")

    def test_register_refuses_numbers_that_do_not_recompute(self):
        self.installed()
        self.to_draft()
        self.p.must("paper", "write", "--dir", "writer/v1")
        time.sleep(1.1)
        TS.write(os.path.join(self.ws(), "paper", "main.tex"), "Accuracy is BAD 99.9\\src{acc_best}.\n")
        r = self.p.gs("paper", "register", "--dir", "writer/v1/paper")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("do not recompute", r.out)
        self.assertIn("PDF is older", r.out)

    def test_failed_run_is_reported_and_not_registered(self):
        self.installed()
        self.to_draft()
        self.p.env["FAKE_SC_RUN_RC"] = "1"
        r = self.p.gs("paper", "write", "--dir", "writer/v1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("resumes it", r.out)
        TS.write(os.path.join(self.ws(), "paper", "paper.json"),
                 json.dumps({"name": "x", "format": "article", "writer": "scientistcrew"}))
        TS.write(os.path.join(self.ws(), "paper", "x.pdf"), "%PDF")
        r = self.p.gs("paper", "register", "--dir", "writer/v1/paper")
        self.assertIn("has not finished", r.out)
        del self.p.env["FAKE_SC_RUN_RC"]
        r = self.p.gs("paper", "write", "--dir", "writer/v1")      # resumes: no second init
        self.assertEqual(r.returncode, 0, r.out)
        self.assertEqual([c["cmd"] for c in calls(self.ws()) if c["cmd"] != "check"], ["init", "run", "run"])

    def test_detach_and_wait(self):
        self.installed()
        self.to_draft()
        self.p.env["FAKE_SC_SLEEP"] = "1"
        r = self.p.gs("paper", "write", "--dir", "writer/v1", "--detach")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("--wait 9", r.out)
        for _ in range(60):
            r = self.p.gs("paper", "write", "--dir", "writer/v1", "--wait", "0.2")
            if r.returncode != WR.EXIT_RUNNING:
                break
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("done", r.out)
        self.p.must("paper", "register", "--dir", "writer/v1/paper")

    def test_revision_copies_reexports_and_packages(self):
        self.installed()
        self.to_draft()
        self.p.must("paper", "write", "--dir", "writer/v1")
        TS.write(os.path.join(self.ws(), "paper", "reviews", "round-1", "review.json"), "{}")
        r = self.p.gs("paper", "write", "--dir", "writer/v2", "--from", "writer/v1")
        self.assertEqual(r.returncode, 0, r.out)
        ws2 = self.ws("v2")
        self.assertFalse(os.path.exists(os.path.join(ws2, "paper", "reviews")), "reviews are not copied")
        self.assertEqual(calls(ws2)[-1]["cmd"], "lock", "the data lock is taken again after the new export")
        r = self.p.gs("paper", "register", "--dir", "writer/v2/paper")
        self.assertIn("has not finished", r.out, "a copied workspace is registered only after --package")
        time.sleep(1.1)
        TS.write(os.path.join(ws2, "paper", "main.tex"), "Accuracy is 81.8\\src{acc_best}, revised.\n")
        self.p.must("paper", "write", "--dir", "writer/v2", "--package")
        self.p.must("paper", "register", "--dir", "writer/v2/paper")
        self.assertIn("writer/v2/paper", self.p.state()["review"]["papers"])
        self.assertIn("build", [c["cmd"] for c in calls(ws2)])

    def test_review_stage_tells_the_enhancer_about_the_workspace(self):
        self.installed()
        self.to_draft()
        self.p.must("paper", "write", "--dir", "writer/v1")
        self.p.must("paper", "register", "--dir", "writer/v1/paper")
        self.p.must("advance")
        n = self.p.next()
        self.assertEqual(n["stage"], "review")
        self.assertIn("--from <reviewed ws>", n["instructions"])

    def test_finished_session_can_be_written_but_not_registered(self):
        self.installed()
        self.to_draft()
        self.p.must("stop", "--reason", "the audit failed")
        r = self.p.gs("paper", "write", "--dir", "writer/v1")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertEqual(self.p.state()["stage"], "stopped", "writing does not resume the session")
        r = self.p.gs("paper", "register", "--dir", "writer/v1/paper")
        self.assertNotEqual(r.returncode, 0, "registering still needs a writing stage")

    def test_session_stopped_before_the_draft_is_refused(self):
        self.installed()
        self.to_ablate("--paper-format", "article")
        self.p.must("stop", "--reason", "out of budget")
        r = self.p.gs("paper", "write", "--dir", "writer/v1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("draft or review or audit", r.out)

    def test_copied_project_writes_into_the_copy(self):
        self.installed()
        self.to_draft()
        import shutil
        copy = os.path.join(self.p.tmp, "copy")
        shutil.copytree(self.p.root, copy, symlinks=True)
        r = subprocess.run([sys.executable, "-m", "gs.cli", "paper", "write", "--dir", "writer/v1",
                            "--session", self.p.session], cwd=copy,
                           capture_output=True, text=True, env=self.p.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(copy, "writer", "v1", "brief.md")))
        self.assertFalse(os.path.exists(self.ws()), "the original project is left alone")

    def test_card_front_matter_gives_title_and_summary(self):
        card = textwrap.dedent("""\
            ---
            id: rcd
            title: Recentered descent
            status: frozen
            ---

            ## Read this first
            Context the brief does not need.

            ## Hypothesis
            Recentering rows first makes descent more accurate. The second sentence explains why.

            - a list item
            """)
        self.assertEqual(WR.card_title(card), "Recentered descent")
        self.assertEqual(WR.card_summary(card), "Recentering rows first makes descent more accurate. The second "
                                                "sentence explains why.")
        self.assertEqual(WR.card_title("# Idea: Old style\n\nText."), "Old style")
        long = "## Hypothesis\n" + "A sentence that ends here. " * 100
        out = WR.card_summary(long, limit=200)
        self.assertTrue(out.endswith("here."), out)
        self.assertLessEqual(len(out), 200)

    def test_package_names_the_paper_title_and_key_results(self):
        man = {"files": [{"path": f"evidence/results/x/runs/r{k}.json", "from": f"x/runs/r{k}.json"} for k in range(50)]
               + [{"path": "evidence/results/x/analysis/verdicts.json", "from": "x/analysis/verdicts.json"},
                  {"path": "evidence/results/x/compare.json", "from": "x/compare.json"}]}
        self.assertEqual(WR.key_results(man), ["x/analysis/verdicts.json", "x/compare.json"])
        self.assertEqual(WR.key_results({"files": man["files"][:3]}), ["x/runs"])
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "main.tex")
            TS.write(p, "\\documentclass{article}\n\\title{Spend the Budget \\\\ on {Gradients}}\n")
            self.assertEqual(WR.tex_title(p), "Spend the Budget on Gradients")
            self.assertEqual(WR.tex_title(os.path.join(t, "none.tex")), "")

    # ------------------------------------------------------------ PaperAnchor on the enhancer's edits

    def test_g5_checks_edits_of_a_scientistcrew_paper(self):
        self.installed()
        self.to_draft()
        self.p.must("paper", "write", "--dir", "writer/v1")
        tex = os.path.join(self.ws(), "paper", "main.tex")
        old = os.environ.get("PATH")
        os.environ["PATH"] = self.p.env["PATH"]
        try:
            TS.write(tex, "Accuracy is 81.8\\src{acc_best}.\n")
            self.assertEqual(G5.writer_messages(self.p.root, "Edit", {"file_path": tex}, self.p.root), [])
            TS.write(tex, "Accuracy is BAD 99.9\\src{acc_best}.\n")
            msgs = G5.writer_messages(self.p.root, "Edit", {"file_path": tex}, self.p.root)
            self.assertEqual(len(msgs), 1)
            self.assertIn("does not recompute", msgs[0])
            other = self.p.path("notes", "x.tex")
            TS.write(other, "BAD")
            self.assertEqual(G5.writer_messages(self.p.root, "Edit", {"file_path": other}, self.p.root), [])
            review = os.path.join(self.ws(), "paper", "reviews", "round-1", "r.tex")
            TS.write(review, "BAD")
            self.assertIsNone(G5.writer_ws(self.p.root, Path(review)))
        finally:
            os.environ["PATH"] = old

    def test_iclr2025_needs_the_fetched_kit(self):
        cfg = {"paper_format": "iclr2025"}
        with tempfile.TemporaryDirectory() as t:
            old = os.environ.get("XDG_CACHE_HOME")
            os.environ["XDG_CACHE_HOME"] = t
            try:
                with self.assertRaises(WR.S.StateError) as e:
                    WR.kit_template(t, cfg)
                self.assertIn("researchrsi paper kit --fetch iclr2025", str(e.exception))
            finally:
                if old is None:
                    del os.environ["XDG_CACHE_HOME"]
                else:
                    os.environ["XDG_CACHE_HOME"] = old


if __name__ == "__main__":
    unittest.main()
