"""The session folder after the rename: new sessions in .labcrew/, sessions made before it in .gs/ keep working.

Run:  python3 -m unittest tests.test_sessiondir
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN)

from gs import sessiondir as SD  # noqa: E402
from gs import state as S  # noqa: E402
from gs.hooks import activity as A  # noqa: E402
from gs.hooks import dispatch as H  # noqa: E402


def cli(cwd, *args, launcher="labcrew"):
    env = dict(os.environ, PYTHONPATH=PLUGIN, GS_MODE="off")
    return subprocess.run([os.path.join(PLUGIN, "bin", launcher), *args], cwd=cwd, env=env, capture_output=True,
                          text=True, timeout=120)


class Helper(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def mk(self, name, marker="state.json"):
        os.makedirs(os.path.join(self.root, name), exist_ok=True)
        if marker:
            with open(os.path.join(self.root, name, marker), "w") as f:
                f.write("{}")

    def test_new_project_uses_labcrew(self):
        self.assertEqual(SD.at(self.root), ".labcrew")
        self.assertEqual(SD.path(self.root, "state.json"), os.path.join(self.root, ".labcrew", "state.json"))

    def test_legacy_session_keeps_gs(self):
        self.mk(".gs")
        self.assertEqual(SD.at(self.root), ".gs")

    def test_session_wins_over_bare_folder(self):
        self.mk(".gs")                      # an old session ...
        self.mk(".labcrew", marker=None)    # ... and a runs/ folder a new runner made next to it
        self.assertEqual(SD.at(self.root), ".gs")

    def test_bare_folder_before_init(self):
        self.mk(".labcrew", marker=None)
        self.assertEqual(SD.at(self.root), ".labcrew")

    def test_holding_walks_up_both_names(self):
        self.mk(".gs")
        sub = os.path.join(self.root, "a", "b")
        os.makedirs(sub)
        root, d = SD.holding(sub, "state.json")
        self.assertEqual((root, d), (self.root, os.path.join(self.root, ".gs")))
        self.assertEqual(S.find_session(None, sub), os.path.join(self.root, ".gs"))

    def test_under(self):
        self.assertTrue(SD.under(".labcrew/state.json") and SD.under(".gs") and SD.under(".gs/x"))
        self.assertFalse(SD.under(".gsx/state.json") or SD.under("data/.gs"))

    def test_protected_state_files_cover_both(self):
        for n in SD.NAMES:
            self.assertIn(f"{n}/state.json", H.GS_STATE_FILES)


class Sessions(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def init(self):
        r = cli(self.root, "init", "--problem", "toy")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_init_writes_labcrew(self):
        self.init()
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".labcrew", "state.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".labcrew", "task_card.json")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".gs")))
        r = cli(self.root, "next")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("labcrew ", r.stdout)
        self.assertNotIn("--session", r.stdout)      # the default folder needs no --session

    def test_legacy_gs_session_still_works(self):
        self.init()
        os.rename(os.path.join(self.root, ".labcrew"), os.path.join(self.root, ".gs"))
        for launcher in ("labcrew", "gs"):
            r = cli(self.root, "status", launcher=launcher)
            self.assertEqual(r.returncode, 0, r.stderr)
        r = cli(self.root, "next")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--session", r.stdout)
        r = cli(self.root, "log", "still here")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.root, ".gs", "log.md")) as f:
            self.assertIn("still here", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.root, ".labcrew")))
        # the hooks find the legacy card and log agents there
        self.assertEqual(H.find_root(self.root), Path(self.root).resolve())
        self.assertEqual(A.find_root(self.root), self.root)
        rec = A.handle(json.dumps({"hook_event_name": "SubagentStop", "cwd": self.root, "agent_id": "a1",
                                   "agent_type": "labcrew:analyst"}))
        self.assertIsNotNone(rec)
        with open(os.path.join(self.root, ".gs", "activity.jsonl")) as f:
            self.assertEqual(json.loads(f.readline())["agent"], "analyst")


if __name__ == "__main__":
    unittest.main()
