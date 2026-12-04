"""The session folder after the renames: new sessions in .researchrsi/, sessions made under the earlier names (in
.labcrew/ or .gs/) keep working.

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


def cli(cwd, *args, launcher="researchrsi"):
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

    def test_root_of_a_copied_project_is_the_copy(self):
        orig, copy = os.path.join(self.root, "orig"), os.path.join(self.root, "copy")
        self.assertEqual(SD.root_of(os.path.join(orig, ".labcrew"), orig), orig)
        self.assertEqual(SD.root_of(os.path.join(copy, ".labcrew"), orig), copy)
        self.assertEqual(SD.root_of(os.path.join(orig, "sub", ".researchrsi"), orig), orig,
                         "a session folder inside its root keeps the recorded root")
        self.assertEqual(SD.root_of(os.path.join(copy, "my-session"), orig), orig,
                         "a session folder of another name keeps the recorded root")

    def test_new_project_uses_researchrsi(self):
        self.assertEqual(SD.at(self.root), ".researchrsi")
        self.assertEqual(SD.path(self.root, "state.json"), os.path.join(self.root, ".researchrsi", "state.json"))

    def test_legacy_session_keeps_its_folder(self):
        for n in (".labcrew", ".gs"):
            with self.subTest(n):
                shutil.rmtree(self.root, ignore_errors=True)
                os.makedirs(self.root)
                self.mk(n)
                self.assertEqual(SD.at(self.root), n)

    def test_session_wins_over_bare_folder(self):
        self.mk(".gs")                      # an old session ...
        self.mk(".researchrsi", marker=None)    # ... and a runs/ folder a new runner made next to it
        self.assertEqual(SD.at(self.root), ".gs")

    def test_bare_folder_before_init(self):
        self.mk(".researchrsi", marker=None)
        self.assertEqual(SD.at(self.root), ".researchrsi")

    def test_holding_walks_up_both_names(self):
        self.mk(".gs")
        sub = os.path.join(self.root, "a", "b")
        os.makedirs(sub)
        root, d = SD.holding(sub, "state.json")
        self.assertEqual((root, d), (self.root, os.path.join(self.root, ".gs")))
        self.assertEqual(S.find_session(None, sub), os.path.join(self.root, ".gs"))

    def test_under(self):
        self.assertTrue(SD.under(".researchrsi/state.json") and SD.under(".gs") and SD.under(".gs/x")
                        and SD.under(".labcrew/state.json"))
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

    def test_init_writes_researchrsi(self):
        self.init()
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".researchrsi", "state.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".researchrsi", "task_card.json")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".gs")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".labcrew")))
        r = cli(self.root, "next")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("researchrsi ", r.stdout)
        self.assertNotIn("--session", r.stdout)      # the default folder needs no --session

    def test_legacy_sessions_still_work(self):
        for name in (".labcrew", ".gs"):
            with self.subTest(name):
                shutil.rmtree(self.root, ignore_errors=True)
                os.makedirs(self.root)
                self.legacy_session_works(name)

    def legacy_session_works(self, name):
        self.init()
        os.rename(os.path.join(self.root, ".researchrsi"), os.path.join(self.root, name))
        for launcher in ("researchrsi", "rsi", "labcrew", "gs"):
            r = cli(self.root, "status", launcher=launcher)
            self.assertEqual(r.returncode, 0, r.stderr)
        r = cli(self.root, "next")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--session", r.stdout)
        r = cli(self.root, "log", "still here")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.root, name, "log.md")) as f:
            self.assertIn("still here", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.root, ".researchrsi")))
        # the hooks find the legacy card and log agents there
        self.assertEqual(H.find_root(self.root), Path(self.root).resolve())
        self.assertEqual(A.find_root(self.root), self.root)
        rec = A.handle(json.dumps({"hook_event_name": "SubagentStop", "cwd": self.root, "agent_id": "a1",
                                   "agent_type": "researchrsi:analyst"}))
        self.assertIsNotNone(rec)
        with open(os.path.join(self.root, name, "activity.jsonl")) as f:
            self.assertEqual(json.loads(f.readline())["agent"], "analyst")


if __name__ == "__main__":
    unittest.main()
