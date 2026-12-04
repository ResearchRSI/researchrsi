"""Tests for `researchrsi run` (gs/run.py), the headless runner, with a fake `claude` executable.

Run:  python3 -m unittest discover -s plugin/tests -p test_run.py
The fake reads a plan (one entry per call) from $FAKE_PLAN, changes .gs/state.json the way a session would, and
writes a stream-json transcript. No real Claude session runs.
"""
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
sys.path.insert(0, PLUGIN)

from gs import cli, run as R  # noqa: E402

FAKE = r'''#!%s
import json, os, sys, time
plan = json.load(open(os.environ["FAKE_PLAN"]))
cnt = os.environ["FAKE_PLAN"] + ".n"
n = int(open(cnt).read()) if os.path.exists(cnt) else 0
open(cnt, "w").write(str(n + 1))
step = plan[min(n, len(plan) - 1)]
prompt = sys.stdin.read()
open(os.environ["FAKE_PLAN"] + ".prompt%%d" %% n, "w").write(prompt + "\n--args--\n" + " ".join(sys.argv[1:]))
st_path = os.path.join(os.getcwd(), ".researchrsi", "state.json")
if step.get("state"):
    st = json.load(open(st_path)) if os.path.exists(st_path) else {"seq": 0}
    st.update(step["state"])
    os.makedirs(os.path.dirname(st_path), exist_ok=True)
    json.dump(st, open(st_path, "w"))
print(json.dumps({"type": "system", "subtype": "init", "model": "claude-sonnet-5-5"}), flush=True)
print(json.dumps({"type": "assistant", "message": {"id": "m%%d" %% n, "model": "claude-sonnet-5-5",
      "usage": {"input_tokens": 10, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 100,
                "output_tokens": 50}}}), flush=True)
if step.get("sleep"):
    time.sleep(step["sleep"])
if step.get("limit"):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "num_turns": 1,
                      "result": step["limit"]}), flush=True)
elif not step.get("no_result"):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 7, "result": "ok",
                      "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 20, "outputTokens": 300,
                                     "cacheReadInputTokens": 5000, "cacheCreationInputTokens": 400},
                                     "claude-opus-5-5": {"inputTokens": 5, "outputTokens": 100,
                                     "cacheReadInputTokens": 2000, "cacheCreationInputTokens": 0}}}), flush=True)
sys.exit(step.get("rc", 0))
''' % sys.executable


class TestRunner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gs_run_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.root, ".researchrsi"))
        self.fake = os.path.join(self.tmp, "claude")
        with open(self.fake, "w") as f:
            f.write(FAKE)
        os.chmod(self.fake, os.stat(self.fake).st_mode | stat.S_IEXEC)
        self.plan = os.path.join(self.tmp, "plan.json")
        self.env = dict(os.environ)
        os.environ["FAKE_PLAN"] = self.plan
        os.environ["ANTHROPIC_API_KEY"] = "must-not-leak"
        self.addCleanup(self._restore)
        self.sleeps = []
        self._sleep = R.SLEEP
        R.SLEEP = self.sleeps.append

    def _restore(self):
        R.SLEEP = self._sleep
        os.environ.clear()
        os.environ.update(self.env)

    def state(self, **kw):
        with open(os.path.join(self.root, ".researchrsi", "state.json"), "w") as f:
            json.dump(kw, f)

    def go(self, plan, *extra):
        with open(self.plan, "w") as f:
            json.dump(plan, f)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["run", "--dir", self.root, "--claude", self.fake, "--max-sessions", "4", *extra])
        self.out = buf.getvalue()
        return rc

    def summary(self):
        with open(os.path.join(self.root, ".researchrsi", "runs", "summary.json")) as f:
            return json.load(f)

    def calls(self):
        with open(self.plan + ".n") as f:
            return int(f.read())

    def test_normal_end(self):
        self.state(stage="evaluate", seq=10)
        rc = self.go([{"state": {"stage": "done", "seq": 30}}])
        self.assertEqual(rc, 0)
        s = self.summary()
        self.assertEqual(len(s["sessions"]), 1)
        self.assertEqual(s["sessions"][0]["stage_after"], "done")
        self.assertEqual(s["total"]["claude-sonnet-5-5"]["cache_read"], 5000)
        self.assertEqual(s["total"]["claude-opus-5-5"]["output"], 100)
        self.assertNotIn("cost", json.dumps(s).lower())
        self.assertNotIn("usd", json.dumps(s).lower())
        for name in ("session.jsonl", "stderr.txt", "prompt.txt"):
            self.assertTrue(os.path.isfile(os.path.join(self.root, ".researchrsi", "runs", "1", name)))
        with open(self.plan + ".prompt0") as f:
            args = f.read()
        self.assertIn("--agent researchrsi:scientist", args)
        self.assertIn("--output-format stream-json", args)

    def test_until_stops_at_the_stage(self):
        self.state(stage="evaluate", seq=10)
        rc = self.go([{"state": {"stage": "review", "seq": 40}}, {"state": {"stage": "meta", "seq": 50}}],
                     "--until", "review")
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls(), 1)
        with open(self.plan + ".prompt0") as f:
            self.assertIn("ends at stage review", f.read())

    def test_until_already_reached_runs_nothing(self):
        self.state(stage="meta", seq=10)
        self.assertEqual(self.go([{"state": {"stage": "audit", "seq": 20}}], "--until", "review"), 0)
        self.assertFalse(os.path.exists(self.plan + ".n"))

    def test_open_protocol_question_waits_for_a_person(self):
        self.state(stage="evaluate", seq=10)
        with open(os.path.join(self.root, ".researchrsi", "notebook.jsonl"), "w") as f:
            f.write(json.dumps({"seq": 1, "kind": "protocol", "text": "the baseline is not private"}) + "\n")
        self.assertEqual(self.go([{"state": {"stage": "evaluate", "seq": 11}}]), 6)
        self.assertFalse(os.path.exists(self.plan + ".n"), "no session starts")
        self.assertIn("wait for a person", self.out)
        with open(os.path.join(self.root, ".researchrsi", "notebook.jsonl"), "a") as f:
            f.write(json.dumps({"seq": 2, "kind": "answer", "answers": 1, "text": "use the private one"}) + "\n")
        self.assertEqual(R.open_protocol(self.root), [])

    def test_until_env(self):
        self.assertEqual(R.session_env("draft")["GS_UNTIL"], "draft")
        os.environ["GS_UNTIL"] = "review"
        self.assertNotIn("GS_UNTIL", R.session_env())

    def test_env_of_the_session(self):
        with open(os.path.join(self.tmp, "envcheck.py"), "w") as f:
            f.write("#!%s\nimport os, json\nprint(json.dumps({'type': 'result', 'is_error': False, 'result': "
                    "json.dumps({k: os.environ.get(k) for k in ('ANTHROPIC_API_KEY', "
                    "'CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS')})}))\n" % sys.executable)
        exe = os.path.join(self.tmp, "envcheck.py")
        os.chmod(exe, 0o755)
        self.state(stage="evaluate", seq=1)
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["run", "--dir", self.root, "--claude", exe, "--max-sessions", "1"])
        with open(os.path.join(self.root, ".researchrsi", "runs", "1", "session.jsonl")) as f:
            env = json.loads(json.loads(f.readline())["result"])
        self.assertIsNone(env["ANTHROPIC_API_KEY"])
        self.assertEqual(env["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"], "0")

    def test_resume_after_non_terminal_end(self):
        self.state(stage="evaluate", seq=10)
        rc = self.go([{"state": {"stage": "ablate", "seq": 20}, "no_result": True, "rc": 1},
                      {"state": {"stage": "done", "seq": 40}}])
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls(), 2)
        with open(self.plan + ".prompt1") as f:
            self.assertIn("Resume the research loop", f.read())
        s = self.summary()
        self.assertTrue(s["sessions"][0]["usage"]["claude-sonnet-5-5"]["partial"])  # summed from messages
        self.assertEqual(s["sessions"][0]["usage"]["claude-sonnet-5-5"]["cache_read"], 1000)

    def test_first_prompt_without_session(self):
        os.rmdir(os.path.join(self.root, ".researchrsi"))
        pf = os.path.join(self.tmp, "problem.txt")
        with open(pf, "w") as f:
            f.write("Problem G is this repository.")
        rc = self.go([{"state": {"stage": "done", "seq": 3}}], "--prompt-file", pf, "--prompt-extra", "Use 4 CPUs.")
        self.assertEqual(rc, 0)
        with open(self.plan + ".prompt0") as f:
            p = f.read()
        self.assertTrue(p.startswith("Problem G is this repository."))
        self.assertIn("Use 4 CPUs.", p)

    def test_usage_limit_stops(self):
        self.state(stage="review", seq=46)
        rc = self.go([{"limit": "You've hit your weekly limit · resets Nov 23"}])
        self.assertEqual(rc, R.EXIT_LIMIT)
        self.assertEqual(self.summary()["sessions"][0]["outcome"], "limit")
        self.assertIn("usage limit", self.out)
        self.assertEqual(self.sleeps, [])

    def test_usage_limit_waits_then_resumes(self):
        self.state(stage="review", seq=46)
        rc = self.go([{"limit": "You've hit your session limit · resets 3pm"},
                      {"state": {"stage": "done", "seq": 60}}], "--wait-on-limit")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.sleeps), 1)
        self.assertTrue(0 < self.sleeps[0] <= 24 * 3600 + 120)

    def test_usage_limit_unparsed_reset_stops_even_when_waiting(self):
        self.state(stage="review", seq=46)
        rc = self.go([{"limit": "You've hit your weekly limit"}], "--wait-on-limit")
        self.assertEqual(rc, R.EXIT_LIMIT)
        self.assertEqual(self.sleeps, [])

    def test_no_progress_stops(self):
        self.state(stage="evaluate", seq=10)
        rc = self.go([{}, {}, {}])
        self.assertEqual(rc, R.EXIT_STALLED)
        self.assertEqual(self.calls(), 2)

    def test_max_sessions(self):
        self.state(stage="evaluate", seq=1)
        rc = self.go([{"state": {"seq": k + 2}} for k in range(10)])
        self.assertEqual(rc, R.EXIT_MAX)
        self.assertEqual(self.calls(), 4)

    def test_timeout_is_resumable(self):
        self.state(stage="evaluate", seq=1)
        rc = self.go([{"state": {"seq": 2}, "sleep": 30}, {"state": {"stage": "done", "seq": 3}}],
                     "--session-timeout-h", str(1.5 / 3600))
        self.assertEqual(rc, 0)
        self.assertEqual(self.summary()["sessions"][0]["outcome"], "timeout")

    def test_already_done(self):
        self.state(stage="done", seq=99)
        self.assertEqual(self.go([{}]), 0)
        self.assertFalse(os.path.exists(self.plan + ".n"))

    def test_dry_run(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli.main(["run", "--dir", self.root, "--dry-run", "--model", "opus"]), 0)
        self.assertIn("--agent researchrsi:scientist", buf.getvalue())
        self.assertIn("--model opus", buf.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.root, ".researchrsi", "runs")))


class TestParsing(unittest.TestCase):
    NOW = dt.datetime(2026, 11, 21, 23, 52).timestamp()

    def test_reset_date(self):
        t = R.reset_time("You've hit your weekly limit · resets Nov 23", self.NOW)
        self.assertEqual((t.month, t.day, t.hour), (11, 23, 0))

    def test_reset_date_and_time_with_zone(self):
        t = R.reset_time("limit reached · resets Nov 23, 5:30pm (America/Chicago)", self.NOW)
        self.assertEqual((t.day, t.hour, t.minute), (23, 17, 30))

    def test_reset_time_only_rolls_to_tomorrow(self):
        t = R.reset_time("You've hit your session limit · resets 3pm", self.NOW)
        self.assertEqual((t.day, t.hour), (22, 15))
        t = R.reset_time("resets 12am", self.NOW)
        self.assertEqual((t.day, t.hour), (22, 0))

    def test_reset_year_wraps(self):
        t = R.reset_time("resets Jan 2", dt.datetime(2026, 12, 30).timestamp())
        self.assertEqual((t.year, t.month), (2027, 1))

    def test_reset_unparsed(self):
        self.assertIsNone(R.reset_time("You've hit your limit", self.NOW))
        self.assertIsNone(R.reset_time("resets soon", self.NOW))

    def test_limit_text(self):
        self.assertTrue(R.limit_text({"is_error": True, "result": "You've hit your weekly limit · resets Nov 23"}))
        self.assertIsNone(R.limit_text({"is_error": False, "result": "The paper discusses the limit of detection."}))
        self.assertIsNone(R.limit_text(None))


if __name__ == "__main__":
    unittest.main()
