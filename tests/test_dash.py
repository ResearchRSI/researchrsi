"""Tests for the activity hook (gs/hooks/activity.py) and `researchrsi dash` (gs/dash.py).

Run:  python3 -m unittest discover -s plugin/tests -p test_dash.py
Each test builds a synthetic session in a temporary folder (tools/dash_demo.py). No network; the server test binds
to 127.0.0.1 on a free port.
"""
import contextlib
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
sys.path.insert(0, PLUGIN)
sys.path.insert(0, os.path.join(PLUGIN, "tools"))

from gs import cli, dash  # noqa: E402
from gs.hooks import activity  # noqa: E402
import dash_demo  # noqa: E402

ACTIVITY = os.path.join(PLUGIN, "gs", "hooks", "activity.py")


def lines(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gs_dash_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = dict(os.environ)
        os.environ.pop("GS_ROOT", None)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        os.environ.clear()
        os.environ.update(self.env)


class TestActivityHook(Tmp):
    def project(self):
        root = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(root, ".researchrsi"))
        with open(os.path.join(root, ".researchrsi", "state.json"), "w") as f:
            json.dump({"stage": "evaluate", "seq": 1}, f)
        os.makedirs(os.path.join(root, "src"))
        return root

    def pre(self, cwd, tid="tu1", agent="researchrsi:subset-coder", bg=False):
        return json.dumps({"hook_event_name": "PreToolUse", "cwd": cwd, "tool_name": "Agent", "tool_use_id": tid,
                           "tool_input": {"subagent_type": agent, "description": "Implement s1", "prompt": "...",
                                          "run_in_background": bg}})

    def test_noop_outside_project(self):
        out = os.path.join(self.tmp, "plain")
        os.makedirs(out)
        self.assertIsNone(activity.handle(self.pre(out)))
        self.assertEqual(os.listdir(out), [])

    def test_records_start_and_stop_with_short_name(self):
        root = self.project()
        activity.handle(self.pre(os.path.join(root, "src")))
        activity.handle(json.dumps({"hook_event_name": "SubagentStart", "cwd": root, "agent_id": "a1",
                                    "agent_type": "researchrsi:subset-coder"}))
        activity.handle(json.dumps({"hook_event_name": "SubagentStop", "cwd": root, "agent_id": "a1",
                                    "agent_type": "researchrsi:subset-coder", "agent_transcript_path": "/x"}))
        activity.handle(json.dumps({"hook_event_name": "PostToolUse", "cwd": root, "tool_name": "Agent",
                                    "tool_use_id": "tu1", "tool_input": {"subagent_type": "researchrsi:subset-coder"},
                                    "tool_response": {"status": "completed", "agentId": "a1"}}))
        recs = lines(os.path.join(root, ".researchrsi", "activity.jsonl"))
        self.assertEqual([r["event"] for r in recs], ["start", "attach", "stop", "stop"])
        self.assertEqual(recs[0]["agent"], "subset-coder")
        self.assertEqual(recs[0]["description"], "Implement s1")
        runs = dash.pair_activity(recs, now=time.time() + 10)
        self.assertEqual(len(runs), 1)
        self.assertFalse(runs[0]["running"])

    def test_background_launch_is_not_a_stop(self):
        root = self.project()
        activity.handle(self.pre(root, bg=True))
        activity.handle(json.dumps({"hook_event_name": "PostToolUse", "cwd": root, "tool_name": "Agent",
                                    "tool_use_id": "tu1", "tool_input": {"subagent_type": "x:subset-coder",
                                                                         "run_in_background": True},
                                    "tool_response": "Async agent launched. agentId: abc123 (internal ID)"}))
        recs = lines(os.path.join(root, ".researchrsi", "activity.jsonl"))
        self.assertEqual(recs[1]["event"], "launched")
        self.assertEqual(recs[1]["agent_id"], "abc123")
        runs = dash.pair_activity(recs)
        self.assertTrue(runs[0]["running"])
        activity.handle(json.dumps({"hook_event_name": "SubagentStop", "cwd": root, "agent_id": "abc123",
                                    "agent_type": "x:subset-coder"}))
        runs = dash.pair_activity(lines(os.path.join(root, ".researchrsi", "activity.jsonl")))
        self.assertEqual(len(runs), 1)
        self.assertFalse(runs[0]["running"])

    def test_other_tools_and_events_ignored(self):
        root = self.project()
        self.assertIsNone(activity.handle(json.dumps({"hook_event_name": "PreToolUse", "cwd": root, "tool_name": "Bash",
                                                      "tool_input": {"command": "ls"}})))
        self.assertIsNone(activity.handle(json.dumps({"hook_event_name": "Stop", "cwd": root})))
        self.assertFalse(os.path.exists(os.path.join(root, ".researchrsi", "activity.jsonl")))

    def test_never_raises_and_prints_nothing(self):
        root = self.project()
        for raw in ("", "not json", "[1,2]", json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                                                          "cwd": root, "tool_input": None})):
            p = subprocess.run([sys.executable, ACTIVITY], input=raw, capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout, "")
        os.chmod(os.path.join(root, ".researchrsi"), 0o500)  # unwritable log: still exit 0
        try:
            p = subprocess.run([sys.executable, ACTIVITY], input=self.pre(root), capture_output=True, text=True,
                               timeout=30)
            self.assertEqual(p.returncode, 0)
            self.assertEqual(p.stdout, "")
        finally:
            os.chmod(os.path.join(root, ".researchrsi"), 0o700)

    def test_hooks_json_registers_activity(self):
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as f:
            h = json.load(f)["hooks"]
        for ev in ("SubagentStart", "SubagentStop"):
            self.assertIn("activity.py", h[ev][0]["hooks"][0]["command"])
        self.assertTrue(any(m.get("matcher") == "Agent|Task" for m in h["PreToolUse"]))
        self.assertTrue(any("dispatch.py\" pre" in m["hooks"][0]["command"] for m in h["PreToolUse"]))


class TestPairing(unittest.TestCase):
    def test_attach_without_start_makes_a_run(self):
        runs = dash.pair_activity([{"t": 1, "event": "attach", "agent_id": "z", "agent": "auditor"},
                                   {"t": 5, "event": "stop", "agent_id": "z"}], now=10)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["agent"], "auditor")
        self.assertEqual(runs[0]["seconds"], 4)

    def test_duplicate_stop_keeps_first(self):
        runs = dash.pair_activity([{"t": 1, "event": "start", "id": "t", "agent": "a"},
                                   {"t": 3, "event": "stop", "id": "t"}, {"t": 9, "event": "stop", "id": "t"}])
        self.assertEqual(runs[0]["seconds"], 2)

    def test_stray_stop_ignored(self):
        self.assertEqual(dash.pair_activity([{"t": 1, "event": "stop", "id": "nope"}]), [])


class TestView(Tmp):
    def test_rich_session(self):
        root = dash_demo.build(os.path.join(self.tmp, "p"), rich=True)
        v = dash.build_view(root)
        self.assertEqual(v["project"]["stage"], "evaluate")
        self.assertEqual([r["id"] for r in v["tournament"]["ladder"]], ["s1", "s2", "h0", "s3"])
        self.assertEqual(v["tournament"]["ladder"][0]["wins"], 2)
        ideas = {i["id"]: i for i in v["ideas"]}
        self.assertEqual(ideas["e1"]["parents"], ["s1", "h0"])
        self.assertEqual(ideas["s1"]["full"]["label"], "Good")
        self.assertAlmostEqual(ideas["s1"]["full"]["ci"][0], 0.004)
        self.assertEqual(ideas["s1"]["title"], "Shape prior from a learned atlas")
        self.assertEqual(len(ideas["s1"]["hypotheses"]), 2)
        self.assertEqual(v["notebook"][0]["seq"], 4)  # newest first
        self.assertEqual(len(v["running"]), 2)
        self.assertEqual(len(v["recent"]), 5)
        figs = v["papers"]["versions"][0]["figures"]
        self.assertEqual({f["stem"]: f["pass"] for f in figs},
                         {"fig_method": True, "fig_results": False, "fig_teaser": True})
        self.assertTrue(figs[0]["thumb"].startswith("/files/"))
        stages = {s["stage"]: s["status"] for s in v["stages"]}
        self.assertEqual(stages["debate"], "done")
        self.assertEqual(stages["evaluate"], "current")
        ex = {e["name"]: e for e in v["experiments"]}
        self.assertEqual(ex["s1_eng1_full"]["label"], "Good")
        self.assertEqual(ex["baseline"]["kind"], "baseline")

    def test_v4_session_hides_new_panels(self):
        root = dash_demo.build(os.path.join(self.tmp, "p"), rich=False)
        v = dash.build_view(root)
        self.assertIsNone(v["tournament"])
        self.assertEqual(v["notebook"], [])
        self.assertFalse(v["has_activity"])
        self.assertTrue(all(i["hypotheses"] == [] for i in v["ideas"]))
        self.assertEqual({s["stage"]: s["status"] for s in v["stages"]}["debate"], "skipped")
        self.assertEqual(v["papers"]["versions"], [])

    def test_no_session(self):
        with self.assertRaises(SystemExit):
            dash.build_view(self.tmp)

    def test_snapshot_is_self_contained(self):
        root = dash_demo.build(os.path.join(self.tmp, "p"), rich=True)
        out = os.path.join(self.tmp, "snap.html")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["dash", "--dir", root, "--once", out]), 0)
        with open(out, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("<script src", text)
        self.assertNotIn("<link", text)
        self.assertNotIn("http://", text.replace("http://www.w3.org", ""))
        self.assertIn("data:image/png;base64,", text)
        self.assertIn("Shape prior from a learned atlas", text)
        self.assertNotIn("secret", text)  # the sealed split never reaches the page

    def test_snapshot_refuses_dot_gs(self):
        root = dash_demo.build(os.path.join(self.tmp, "p"), rich=True)
        with self.assertRaises(SystemExit):
            cli.main(["dash", "--dir", root, "--once", os.path.join(root, ".researchrsi", "x.html")])


class TestSafePath(Tmp):
    def setUp(self):
        super().setUp()
        self.root = dash_demo.build(os.path.join(self.tmp, "p"), rich=True)
        self.sealed = dash.sealed_paths(self.root, os.path.join(self.root, ".researchrsi"))
        with open(os.path.join(self.tmp, "outside.png"), "wb") as f:
            f.write(b"x")

    def refused(self, rel, why):
        with self.assertRaises(dash.Refused) as c:
            dash.safe_path(self.root, rel, self.sealed)
        self.assertIn(why, str(c.exception))

    def test_allows_paper_files(self):
        p = dash.safe_path(self.root, "paper/v1/demo.pdf", self.sealed)
        self.assertTrue(p.endswith("demo.pdf"))
        dash.safe_path(self.root, "data/val/readme.md", self.sealed)

    def test_refuses_outside(self):
        self.refused("../outside.png", "outside")
        self.refused("paper/../../outside.png", "outside")
        self.refused(os.path.join(self.tmp, "outside.png"), "no such")  # an absolute path is read under the root
        os.symlink(os.path.join(self.tmp, "outside.png"), os.path.join(self.root, "paper", "link.png"))
        self.refused("paper/link.png", "outside")

    def test_refuses_sealed(self):
        self.assertIn("data/test", self.sealed)
        self.refused("data/test/labels.json", "sealed")
        self.refused("data/val/../test/labels.json", "sealed")
        os.symlink(os.path.join(self.root, "data", "test", "labels.json"), os.path.join(self.root, "paper", "l.json"))
        self.refused("paper/l.json", "sealed")

    def test_refuses_hidden_and_types(self):
        self.refused(".researchrsi/state.json", "hidden")
        self.refused(".researchrsi/task_card.json", "hidden")
        with open(os.path.join(self.root, "run.py"), "w") as f:
            f.write("print(1)\n")
        self.refused("run.py", "type")
        self.refused("paper/v1/missing.pdf", "no such")


class TestServer(Tmp):
    def test_routes(self):
        root = dash_demo.build(os.path.join(self.tmp, "p"), rich=True)
        srv = dash.make_server(root, "127.0.0.1", 0)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]

        def get(path):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", path)
            r = c.getresponse()
            body = r.read()
            c.close()
            return r.status, body

        code, body = get("/")
        self.assertEqual(code, 200)
        self.assertIn(b"/api/state.json", body)
        code, body = get("/api/state.json")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["project"]["slug"], "demo-seg")
        self.assertEqual(get("/files/paper/v1/figures/fig_teaser.png")[0], 200)
        self.assertEqual(get("/files/data/test/labels.json")[0], 403)
        self.assertEqual(get("/files/../../etc/passwd")[0], 403)
        self.assertEqual(get("/files/%2e%2e/%2e%2e/etc/passwd")[0], 403)
        self.assertEqual(get("/files/.researchrsi/state.json")[0], 403)
        self.assertEqual(get("/nothing")[0], 404)



class CutRuns(unittest.TestCase):
    def test_open_run_closes_at_its_session_end(self):
        recs = [{"t": 100.0, "event": "start", "id": "a", "agent": "plotter", "description": "x"},
                {"t": 500.0, "event": "start", "id": "b", "agent": "drafter", "description": "y"}]
        runs = dash.pair_activity(recs, now=1000.0, ends=[300.0])
        self.assertFalse(runs[0]["running"])
        self.assertTrue(runs[0]["cut"])
        self.assertEqual(runs[0]["seconds"], 200.0)
        self.assertTrue(runs[1]["running"])   # started after the last session end: still at work


if __name__ == "__main__":
    unittest.main()
