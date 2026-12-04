"""Regression tests for `researchrsi exp` (gs/exp.py), ported with the tool.

Run:  python3 -m unittest tests.test_exp, or python3 tests/test_exp.py [-k <substring of a scenario name>]
Each scenario works in a temporary copy of tests/fixtures (a small frozen plan and toy.py, a stand-in trainer whose
numbers are synthetic). Needs git on PATH.
"""
import csv
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
GS = [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); from gs.cli import main; "
      "sys.exit(main())", PLUGIN]  # the gs command line, run from this plugin
FIX = os.path.join(HERE, "fixtures")
PASS, FAIL = [], []
ROOT = tempfile.mkdtemp(prefix="exp-tests-")
_cache = {}


def ok(cond, name, detail=""):
    (PASS if cond else FAIL).append(name)
    if not cond:
        print(f"  FAIL {name}" + (f"\n       {str(detail)[-1500:]}" if detail else ""))


def sh(args, cwd=None, env=None, check=False):
    e = dict(os.environ)
    e.pop("TOY_MODE", None)
    e.pop("TOY_SLEEP", None)
    e.update(env or {})
    r = subprocess.run(args, cwd=cwd, env=e, capture_output=True, text=True, encoding="utf-8", errors="replace")
    r.out = r.stdout + r.stderr
    if check and r.returncode != 0:
        raise RuntimeError(f"{args}\n{r.out}")
    return r


def exp(w, *args, env=None):
    return sh(GS + ["exp", args[0], os.path.join(w, "plan")] + list(args[1:]), cwd=w, env=env)


def git(w, *args):
    return sh(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false"] + list(args),
              cwd=w, check=True)


def fresh(name, frozen=True, launch=True, repo=True):
    w = os.path.join(ROOT, name)
    os.makedirs(w)
    shutil.copytree(os.path.join(FIX, "plan"), os.path.join(w, "plan"))
    shutil.copy(os.path.join(FIX, "toy.py"), w)
    if launch:
        shutil.copy(os.path.join(FIX, "launch.json"), os.path.join(w, "plan", "launch.json"))
    if repo:
        git(w, "init", "-q", ".")
        git(w, "add", "toy.py")
        git(w, "commit", "-qm", "init")
    if frozen:
        sh(GS + ["design", "freeze", os.path.join(w, "plan")], check=True)
    return w


def clone(src, name):
    w = os.path.join(ROOT, name)
    shutil.copytree(src, w)
    return w


def launch(w):
    with open(os.path.join(w, "plan", "launch.json"), encoding="utf-8") as f:
        return json.load(f)


def set_launch(w, **kw):
    L = launch(w)
    for k, v in kw.items():
        if v is None:
            L.pop(k, None)
        else:
            L[k] = v
    with open(os.path.join(w, "plan", "launch.json"), "w", encoding="utf-8") as f:
        json.dump(L, f, indent=1)


def record(w, run, attempt="a1"):
    with open(os.path.join(w, "plan", "runs", run, attempt, "run.json"), encoding="utf-8") as f:
        return json.load(f)


def patch_record(w, run, attempt="a1", **kw):
    p = os.path.join(w, "plan", "runs", run, attempt, "run.json")
    rec = record(w, run, attempt)
    rec.update(kw)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(rec, f)


def rows(w, name):
    with open(os.path.join(w, "plan", name), encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def attempts(w, run):
    d = os.path.join(w, "plan", "runs", run)
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def gated(w, upto="E2"):
    """Run the queue to the end of E1 and E2 with their gates, on a frozen fixture."""
    exp(w, "trials")
    exp(w, "run", "--next")
    exp(w, "gate", "E1", "--pass", "--evidence", "loss 0.01, runs/E1-A2-D1-s0/a1/metrics.json")
    if upto == "E1":
        return
    exp(w, "run", "--next")
    exp(w, "gate", "E2", "--reported", "80.0")


def complete():
    """A fully run, clean copy of the fixture (made once, then copied)."""
    if "complete" not in _cache:
        w = fresh("_complete")
        gated(w)
        r = exp(w, "run", "--next")
        assert r.returncode == 0, r.out
        _cache["complete"] = w
    return _cache["complete"]


def after_gates():
    if "gates" not in _cache:
        w = fresh("_gates")
        gated(w)
        _cache["gates"] = w
    return _cache["gates"]


# ---------------------------------------------------------------- scenarios

def t_init():
    w = fresh("init", frozen=False, launch=False, repo=False)
    r = exp(w, "init", "--repo", "..")
    L = launch(w)
    ok(r.returncode == 0 and os.path.exists(os.path.join(w, "plan", "execution.md")), "init creates the templates")
    ok(L["seeds"] == [0, 1, 2] and set(L["spaces"]) == {"A1", "A2"} and len(L["commands"]) == 4
       and set(L["data"]) == {"D1", "D2"}, "init fills launch.json from the plan", L)
    r = exp(w, "check")
    ok(r.returncode == 1 and "still holds a <placeholder>" in r.out and "select_metric" in r.out,
       "check refuses a template launch.json", r.out)
    ok("execution.md: sections still hold the template text: Environment, Code, Data" in r.out,
       "check sees multi-line template text in execution.md", r.out)
    r = exp(w, "trials")
    ok(r.returncode != 0 and "placeholder" in r.out, "trials refuses a template space", r.out)
    r = exp(w, "run", "E1-A2-D1-s0", "--dry")
    ok(r.returncode != 0 and "placeholder" in r.out, "run refuses a template command", r.out)
    before = open(os.path.join(w, "plan", "launch.json"), encoding="utf-8").read()
    exp(w, "init")
    ok(before == open(os.path.join(w, "plan", "launch.json"), encoding="utf-8").read(), "init never overwrites")
    e = os.path.join(ROOT, "empty")
    os.makedirs(os.path.join(e, "plan"))
    r = exp(e, "init")
    ok("every run is ad hoc" in r.out and "commands" in launch(e), "init in a folder without a plan", r.out)
    r = sh(GS + ["exp", "status", os.path.join(e, "nope")])
    ok(r.returncode != 0 and "not a folder" in r.out, "a missing folder is refused", r.out)


def t_draft():
    w = fresh("draft", frozen=False)
    exp(w, "trials")
    r = exp(w, "next")
    ok("ready    E1-A2-D1-s0" in r.out and "34 run(s): the plan is not frozen" in r.out,
       "on a draft plan only the sanity experiment is ready", r.out)
    exp(w, "run", "--next")
    exp(w, "gate", "E1", "--pass", "--evidence", "ran; runs/E1-A2-D1-s0/a1/stdout.log:2")
    r = exp(w, "run", "E2-A2-D1-t00")
    ok(r.returncode != 0 and "not frozen" in r.out, "a confirmatory run is refused on a draft", r.out)
    r = exp(w, "run", "E2-A2-D1-t00", "--unfrozen")
    ok(r.returncode == 0 and "exploratory" in r.out, "--unfrozen runs it and says exploratory", r.out)
    ok(record(w, "E2-A2-D1-t00")["plan"]["status"] == "draft", "the attempt records the draft plan")
    exp(w, "collect")
    res = {r["run"]: r for r in rows(w, "results.csv")}
    ok(res["E2-A2-D1-t00"]["exploratory"] == "yes" and res["E1-A2-D1-s0"]["exploratory"] == "",
       "results.csv marks draft-plan runs exploratory, not the sanity run", res)
    r = exp(w, "check")
    ok("made while the plan was a draft" in r.out and "the plan is not frozen" in r.out, "check warns", r.out)


def t_trials():
    w = fresh("trials")
    r = exp(w, "trials")
    t = rows(w, "trials.csv")
    cfg = {(x["arm"], x["data"], x["index"]): x["config"] for x in t}
    ok(len(t) == 16 and "same trials for each" in r.out, "16 trials, shared space reported", r.out)
    ok(all(cfg[("A1", d, i)] == cfg[("A2", "D1", i)] for d in ("D1", "D2") for i in ("t00", "t01", "t02", "t03")),
       "arms that share a space get the same trials on every dataset")
    ok(len(set(cfg[("A1", "D1", i)] for i in ("t00", "t01", "t02", "t03"))) == 4, "trials differ from each other")
    first = open(os.path.join(w, "plan", "trials.csv"), encoding="utf-8").read()
    exp(w, "trials")
    ok(first == open(os.path.join(w, "plan", "trials.csv"), encoding="utf-8").read(), "trials are deterministic")
    lr = [json.loads(x["config"])["lr"] for x in t]
    ok(all(1e-5 <= v <= 1e-1 for v in lr), "log-uniform draws stay in range", lr)
    set_launch(w, include={"A2": [{"lr": 0.001, "wd": 0}]})
    exp(w, "trials")
    cfg = {(x["arm"], x["data"], x["index"]): json.loads(x["config"]) for x in rows(w, "trials.csv")}
    ok(cfg[("A2", "D1", "t00")] == {"lr": 0.001, "wd": 0} and cfg[("A1", "D1", "t00")] != {"lr": 0.001, "wd": 0},
       "`include` puts a published configuration first for that arm", cfg)
    set_launch(w, include=None, search="grid", spaces={"A1": {"lr": ["choice", 0.1, 0.01], "wd": ["choice", 0, 0.1]},
                                                         "A2": "A1"})
    exp(w, "trials")
    g = [x["config"] for x in rows(w, "trials.csv") if x["arm"] == "A1" and x["data"] == "D1"]
    ok(len(set(g)) == 4, "grid search covers the grid without repeats", g)
    set_launch(w, spaces={"A1": {"lr": ["choice", 0.1, 0.01]}, "A2": "A1"})
    r = exp(w, "trials")
    ok(r.returncode != 0 and "the grid has 2" in r.out, "a grid smaller than the trial count is refused", r.out)
    set_launch(w, search="random", spaces={"A1": {"lr": ["log", 1e-5, 1e-1]}})
    r = exp(w, "trials")
    ok(r.returncode != 0 and "no search space for A2" in r.out, "an arm without a space is refused", r.out)
    set_launch(w, spaces={"A1": {"lr": ["normal", 0, 1]}, "A2": "A1"})
    r = exp(w, "trials")
    ok(r.returncode != 0 and "unknown search dimension" in r.out, "an unknown dimension kind is refused", r.out)
    w = clone(after_gates(), "trials-late")
    set_launch(w, spaces={"A1": {"lr": ["log", 1e-4, 1e-2], "wd": ["choice", 0]}, "A2": "A1"})
    r = exp(w, "trials")
    ok(r.returncode != 0 and "changed after these trials ran" in r.out,
       "a search space cannot change after its trials ran", r.out)


def t_flow():
    w = fresh("flow")
    r = exp(w, "run", "--next")
    ok("trial configuration" in exp(w, "next").out or "trials.csv is missing" in exp(w, "check").out,
       "tuning waits for `trials`")
    exp(w, "trials")
    r = exp(w, "next")
    ok("E1 (sanity) is complete: judge it" in r.out and "the gate of E1 is not recorded" in r.out,
       "E2 waits for the sanity gate", r.out)
    r = exp(w, "run", "E2-A2-D1-t00")
    ok(r.returncode != 0 and "gate of E1" in r.out, "a blocked run is refused by id", r.out)
    r = exp(w, "gate", "E1", "--pass")
    ok(r.returncode != 0 and "--evidence is required" in r.out, "a sanity gate needs evidence", r.out)
    exp(w, "gate", "E1", "--pass", "--evidence", "loss 0.01; runs/E1-A2-D1-s0/a1/metrics.json")
    r = exp(w, "gate", "E2", "--reported", "80")
    ok(r.returncode != 0 and "not complete" in r.out, "a gate is refused before its runs finish", r.out)
    r = exp(w, "run", "--next", "2")
    ok(r.out.count("start ") == 2, "--next N runs N", r.out)
    r = exp(w, "run", "--next")
    ok("selected E2-A2-D1: t03" in r.out and "selected E2-A2-D1 t03" in r.out,
       "selection is made when the trials finish and the final runs use it", r.out)
    sel = json.load(open(os.path.join(w, "plan", "selected", "E2-A2-D1.json"), encoding="utf-8"))
    vals = [t["value"] for t in sel["trials"]]
    ok(sel["value"] == max(vals) and sel["metric"] == "select/acc" and sel["done"] == 4, "it is the best trial", sel)
    ok(record(w, "E2-A2-D1-s1")["config"] == sel["config"] and record(w, "E2-A2-D1-s1")["seed"] == 22,
       "final runs carry the selected configuration and the seed of their index")
    ok(record(w, "E2-A2-D1-t02")["seed"] == 1000, "trials run with tune_seed")
    ok("test/acc" not in record(w, "E2-A2-D1-t02")["metrics"], "trials did not evaluate the test split")
    r = exp(w, "next")
    ok("the gate of E2 is not recorded" in r.out, "E3 waits for the reproduction gate", r.out)
    r = exp(w, "measure", "E2")
    ok("0.183 to 2.21" in r.out or "to 2.2" in r.out, "measure prints the std with its interval", r.out)
    r = exp(w, "gate", "E2", "--reported", "80.0")
    ok(r.returncode == 0 and "within" in r.out and "tolerance 2" in r.out,
       "the reproduction gate takes its tolerance from the claim", r.out)
    r = exp(w, "run", "--next")
    ok(r.returncode == 0 and "0 ready, 0 blocked" in r.out, "the queue runs to the end", r.out)
    ok(attempts(w, "E3-A2-D1-s0") == [] and attempts(w, "E4-A1-D1-t00") == [], "reused rows are not run again")
    a1 = json.load(open(os.path.join(w, "plan", "selected", "E3-A1-D1.json"), encoding="utf-8"))
    ok(record(w, "E4-A5-D1-s0")["config"] == a1["config"], "config_from: the ablation runs A1's selected config")
    up = record(w, "E4-A7-D1-s2")
    ok(up["upstream"] == {"run": "E3-A1-D1-s2", "attempt": "a1"} and abs(
        up["metrics"]["test/acc"]["value"] - (record(w, "E3-A1-D1-s2")["metrics"]["test/acc"]["value"] - 10)) < 1e-9,
       "an arm with `needs` gets the folder of its upstream run (through the reused row)", up["upstream"])
    r = exp(w, "run", "E3-A2-D1-s0")
    ok("stands for E2-A2-D1-s0" in r.out, "running a reused row says which run it stands for", r.out)
    r = exp(w, "check")
    ok(r.returncode == 0 and "35 of 35 planned run(s) done" in r.out, "check passes on the finished plan", r.out)
    r = exp(w, "collect")
    res = rows(w, "results.csv")
    ok(r.returncode == 0 and len({x["run"] for x in res}) == 35 and len(rows(w, "ledger.csv")) == 35,
       "collect writes every run and attempt", r.out)
    one = [x for x in res if x["run"] == "E2-A2-D1-s0" and x["metric"] == "test/acc"][0]
    ok(one["experiments"] == "E2;E3" and one["seed"] == "11" and one["source"] ==
       "runs/E2-A2-D1-s0/a1/metrics.json" and len(one["sha256"]) == 64 and len(one["commit"]) == 40
       and one["dirty"] == "no" and one["exploratory"] == "",
       "a result row names its experiments, seed, source file, hash and commit", one)
    ok(float(one["value"]) == record(w, "E2-A2-D1-s0")["metrics"]["test/acc"]["value"], "values are exact")
    r = exp(w, "status")
    ok("gate pass" in r.out and "E4      ablation" in r.out and "budget 2" in r.out, "status prints the table", r.out)
    r = exp(w, "next")
    ok("every planned run is finished" in r.out, "next says when nothing is left", r.out)
    r = exp(w, "show", "E4-A1-D1-s0", "--log", "3")
    ok("stands for E3-A1-D1-s0" in r.out and "Test Acc" in r.out, "show follows a reused row and prints the log",
       r.out)


def t_gate():
    w = clone(after_gates(), "gate")
    r = exp(w, "gate", "E2", "--reported", "90")
    ok(r.returncode == 1 and "OUTSIDE" in r.out and "gate fail" in r.out, "a reproduction outside tolerance fails",
       r.out)
    r = exp(w, "next")
    ok("the gate of E2 failed" in r.out and "0 ready" in r.out, "what comes after a failed gate is blocked", r.out)
    r = exp(w, "gate", "E2", "--override", "user accepts the gap: our preprocessing differs, see execution.md")
    ok(r.returncode == 0, "override is recorded", r.out)
    ok("ready    E3-A1-D1-t00" in exp(w, "next").out, "an override unblocks")
    ok("E2: gate overridden" in exp(w, "check").out, "check keeps reporting the override")
    hist = json.load(open(os.path.join(w, "plan", "gates", "E2.json"), encoding="utf-8"))
    ok([h["result"] for h in hist] == ["pass", "fail", "override"], "the gate history is kept", hist)
    r = exp(w, "gate", "E2", "--reported", "D1=79.5", "--tolerance", "0.1")
    ok(r.returncode == 1 and "tolerance 0.1" in r.out, "--tolerance and a per-dataset table", r.out)
    r = exp(w, "gate", "E2", "--reported", "79.5", "--tolerance-std", "3")
    ok(r.returncode == 0 and "within" in r.out, "--tolerance-std uses the measured spread", r.out)
    r = exp(w, "gate", "E2", "--reported", "D9=80")
    ok(r.returncode != 0 and "matches no arm or dataset" in r.out, "a table that matches nothing is refused", r.out)
    r = exp(w, "gate", "E2", "--pass", "--fail", "--evidence", "x")
    ok(r.returncode != 0, "--pass and --fail together are refused")
    r = exp(w, "gate", "E2")
    ok("E2: pass" in r.out, "gate without options prints the gate in force", r.out)
    r = exp(w, "gate", "E9", "--pass", "--evidence", "x")
    ok(r.returncode != 0 and "not an experiment" in r.out, "an unknown experiment is refused", r.out)


def t_failures():
    w = clone(after_gates(), "failures")
    r = exp(w, "run", "--next", env={"TOY_MODE": "crash"})
    ok(r.returncode == 1 and r.out.count("start ") == 1 and "stopped after a failure" in r.out,
       "the queue stops at the first failure", r.out)
    r = exp(w, "run", "--next", "1")
    ok("start E3-A1-D1-t01" in r.out and "start E3-A1-D1-t00" not in r.out,
       "an unexplained failure is not retried by the queue", r.out)
    r = exp(w, "run", "E3-A1-D1-t00")
    ok(r.returncode != 0 and "nobody said why" in r.out, "nor by id", r.out)
    ok("no cause on record" in exp(w, "check").out and exp(w, "check").returncode == 1,
       "check refuses an unexplained failure")
    r = exp(w, "note", "E3-A1-D1-t00", "--cause", "infra", "--why", " ")
    ok(r.returncode != 0, "note needs a reason")
    r = exp(w, "note", "E3-A1-D1-t00", "--cause", "infra", "--why", "OOM: another job on the GPU; stdout.log:1")
    ok(r.returncode == 0 and "can be started again" in r.out, "an infra failure can be retried", r.out)
    r = exp(w, "run", "E3-A1-D1-t00")
    ok(r.returncode == 0 and attempts(w, "E3-A1-D1-t00") == ["a1", "a2"], "the retry is a second attempt", r.out)
    r = exp(w, "note", "E3-A1-D1-t01", "--cause", "infra", "--why", "x")
    ok(r.returncode != 0 and "done" in r.out, "a finished run takes no failure cause", r.out)
    # a method failure in a trial: counted, left out of the selection
    exp(w, "run", "E3-A1-D1-t02", "E3-A1-D1-t03")
    sel = json.load(open(os.path.join(w, "plan", "selected", "E3-A1-D1.json"), encoding="utf-8"))
    ok(sel["done"] == 4, "selection after the retry uses all four trials", sel)
    r = exp(w, "run", "--next", "--keep-going", "--experiment", "E3", env={"TOY_MODE": "nan:A2"})
    ok("non-finite metric: select/acc" in r.out and r.out.count("start E3-A2-D2-t") == 4,
       "--keep-going runs past failures; NaN is a failure", r.out)
    for i in range(4):
        exp(w, "note", f"E3-A2-D2-t0{i}", "--cause", "method", "--why", "loss diverged to NaN at step 1")
    r = exp(w, "next")
    ok("every trial of E3-A2-D2 failed" in r.out, "a cell whose trials all failed cannot be selected", r.out)
    exp(w, "invalidate", "--run", "E3-A2-D2-t00", "E3-A2-D2-t01", "E3-A2-D2-t02", "--why", "test: rerun three")
    exp(w, "run", "E3-A2-D2-t00", "E3-A2-D2-t01", "E3-A2-D2-t02")
    sel = json.load(open(os.path.join(w, "plan", "selected", "E3-A2-D2.json"), encoding="utf-8"))
    ok(sel["failed"] == 1 and sel["done"] == 3 and sel["index"] != "t03", "a failed trial is left out and counted",
       sel)
    # a method failure in a final run is a result
    exp(w, "run", "--next", "--experiment", "E3")
    r = exp(w, "run", "--next", "--keep-going", env={"TOY_MODE": "nan:A5"})
    exp(w, "note", "E4-A5-D1-s0", "--cause", "method", "--why", "NaN loss from step 3 (stdout.log:1)")
    exp(w, "note", "E4-A5-D1-s1", "--cause", "bug", "--why", "wrong flag passed; fixed in launch.json")
    exp(w, "note", "E4-A5-D1-s2", "--cause", "infra", "--why", "node rebooted")
    r = exp(w, "run", "E4-A5-D1-s0")
    ok(r.returncode != 0 and "that is its result" in r.out, "a method failure is not rerun", r.out)
    exp(w, "run", "E4-A5-D1-s1", "E4-A5-D1-s2")
    r = exp(w, "check")
    ok(r.returncode == 0 and "2 run(s) failed because of the method and count as results" in r.out
       and "E4-A5-D1-s0 (NaN loss" in r.out and "1 of 4 trial(s) failed" in r.out
       and "3 attempt(s) that had a result" in r.out, "check passes and reports the method failures", r.out)
    exp(w, "collect")
    bad = [x for x in rows(w, "results.csv") if x["outcome"] == "failed:method"]
    ok({x["run"] for x in bad} == {"E4-A5-D1-s0", "E3-A2-D2-t03"} and all(x["value"] == "" for x in bad)
       and {x["metric"] for x in bad} == {"test/acc", "select/acc"},
       "results.csv keeps the failed runs with empty values", bad)
    led = rows(w, "ledger.csv")
    ok(sum(1 for x in led if x["cause"] == "infra") == 2 and sum(1 for x in led if x["void"]) == 3,
       "ledger.csv keeps every attempt with its cause", len(led))
    r = exp(w, "run", "--next", env={"TOY_MODE": "nometric"})
    w2 = clone(after_gates(), "failures-nometric")
    r = exp(w2, "run", "E3-A1-D1-t00", env={"TOY_MODE": "x"})
    exp(w2, "run", "E3-A1-D1-t01", "E3-A1-D1-t02", "E3-A1-D1-t03")
    r = exp(w2, "run", "E3-A1-D1-s0", env={"TOY_MODE": "nometric"})
    ok(r.returncode == 1 and "metric missing: test/acc" in r.out, "exit 0 without the required metric is a failure",
       r.out)
    set_launch(w2, commands=[{"arm": "*", "command": ["no-such-program-xyz", "{seed}"]}])
    exp(w2, "note", "E3-A1-D1-s0", "--cause", "bug", "--why", "x")
    r = exp(w2, "run", "E3-A1-D1-s0")
    ok(r.returncode == 1 and "exit code 127" in r.out, "a command that cannot start is a failed attempt", r.out)


def t_redo_invalidate():
    w = clone(complete(), "redo")
    r = exp(w, "run", "E3-A1-D1-s0")
    ok(r.returncode != 0 and "--redo" in r.out, "a finished run is not rerun silently", r.out)
    r = exp(w, "run", "E3-A1-D1-s0", "--redo", "the node was shared during this run; timing was the target")
    ok(r.returncode == 0 and attempts(w, "E3-A1-D1-s0") == ["a1", "a2"]
       and record(w, "E3-A1-D1-s0")["void"].startswith("redone:"), "--redo keeps the old attempt, void", r.out)
    r = exp(w, "check")
    ok("1 attempt(s) that had a result" in r.out, "check reports the redone run", r.out)
    r = exp(w, "invalidate", "--arm", "A7", "--why", "probe bug", "--dry")
    ok(r.out.count("would void") == 3 and "void" not in record(w, "E4-A7-D1-s0"), "invalidate --dry changes nothing",
       r.out)
    r = exp(w, "invalidate", "--why", "x")
    ok(r.returncode != 0, "invalidate needs a target")
    commit = record(w, "E3-A1-D1-t00")["code"]["commit"]
    r = exp(w, "invalidate", "--commit", commit[:8], "--arm", "A1", "--phase", "tune", "--why", "bug in the gate init")
    ok(r.out.count("void  E3-A1-D") == 8 and "the selection E3-A1-D1 was made over trials that are now void" in r.out,
       "invalidate by commit, arm and phase; stale selections named", r.out)
    r = exp(w, "check")
    ok(r.returncode == 1 and "selection E3-A1-D1: its trials no longer support a selection" in r.out,
       "check refuses a selection whose trials are void", r.out)
    exp(w, "run", "--next")
    r = exp(w, "select")
    ok("E3-A1-D1: t03 (unchanged)" in r.out and r.returncode == 0, "rerun trials that select the same keep it", r.out)
    # a selection that would move
    p = os.path.join(w, "plan", "runs", "E3-A1-D1-t01", "a2", "run.json")
    rec = json.load(open(p, encoding="utf-8"))
    rec["metrics"]["select/acc"]["value"] = 99.0
    json.dump(rec, open(p, "w", encoding="utf-8"))
    r = exp(w, "select")
    ok(r.returncode == 1 and "Selections do not move by themselves" in r.out, "a moved selection is refused", r.out)
    ok("the trials now give t01" in exp(w, "check").out, "and check reports it")
    r = exp(w, "select", "--arm", "A1", "--data", "D1", "--redo", "trials rerun after the bug fix")
    ok(r.returncode == 1 and "final run(s) used the old configuration" in r.out,
       "--redo needs the final runs invalidated first", r.out)
    exp(w, "invalidate", "--arm", "A1", "--phase", "final", "--why", "selection changes after the bug fix")
    exp(w, "invalidate", "--arm", "A5", "--why", "selection changes after the bug fix")
    exp(w, "invalidate", "--arm", "A7", "--why", "upstream reruns")
    r = exp(w, "select", "--arm", "A1", "--data", "D1", "--redo", "trials rerun after the bug fix")
    ok(r.returncode == 0 and "selected t01" in r.out and os.path.exists(
        os.path.join(w, "plan", "selected", "E3-A1-D1.old1.json")), "--redo moves it and keeps the old file", r.out)
    r = exp(w, "run", "--next")
    ok(record(w, "E3-A1-D1-s1", "a2")["config_source"] == "selected E3-A1-D1 t01", "reruns use the new selection")
    ok("selection E3-A1-D1 was redone" in exp(w, "check").out, "check reports the redone selection")


def t_tamper():
    w = clone(complete(), "tamper")
    p = os.path.join(w, "plan", "runs", "E3-A1-D1-s0", "a1", "metrics.json")
    m = json.load(open(p, encoding="utf-8"))
    m["test/acc"] += 1
    json.dump(m, open(p, "w", encoding="utf-8"))
    os.remove(os.path.join(w, "plan", "runs", "E3-A1-D1-s1", "a1", "stdout.log"))
    r = exp(w, "check")
    ok(r.returncode == 1 and "E3-A1-D1-s0 a1: metrics.json changed after the run finished" in r.out
       and "E3-A1-D1-s1 a1: stdout.log is gone" in r.out, "edited or missing run files are problems", r.out)
    ok(exp(w, "collect").returncode == 1, "collect exits 1 while check has problems")
    w = clone(complete(), "tamper2")
    open(os.path.join(w, "plan", "runs", "E3-A1-D1-s0", "a1", "run.json"), "w").write("{ broken")
    r = exp(w, "check")
    ok(r.returncode == 1 and "run.json cannot be read" in r.out, "a corrupt record is a problem", r.out)
    w = clone(complete(), "tamper3")
    patch_record(w, "E4-A5-D1-s0", config={"lr": 0.5, "wd": 0})
    r = exp(w, "check")
    ok(r.returncode == 1 and "E4-A5-D1-s0: ran with" in r.out, "a final run off the selected config is a problem",
       r.out)
    w = clone(complete(), "tamper4")
    claims = open(os.path.join(w, "plan", "claims.csv"), encoding="utf-8").read().replace(",3.0,seeds", ",1.0,seeds")
    open(os.path.join(w, "plan", "claims.csv"), "w", encoding="utf-8").write(claims)
    r = exp(w, "check")
    ok(r.returncode == 1 and "the plan itself fails `researchrsi design check`" in r.out,
       "a plan changed after its freeze is a problem", r.out)


def t_seed_and_arm_checks():
    w = clone(after_gates(), "noseed")
    exp(w, "run", "--next", "--experiment", "E3", env={"TOY_MODE": "noseed"})
    r = exp(w, "check")
    ok("E3 A1 on D1: test/acc is identical" in r.out and "across 3 seeds" in r.out,
       "identical metrics across seeds are flagged", r.out)
    w = clone(after_gates(), "noarm")
    exp(w, "invalidate", "--experiment", "E2", "--why", "test")
    exp(w, "run", "--next", "--unfrozen", env={"TOY_MODE": "noarm"})
    exp(w, "gate", "E2", "--override", "test")
    exp(w, "run", "--next", "--experiment", "E3", env={"TOY_MODE": "noarm"})
    r = exp(w, "check")
    ok("arms A1 and A2 report identical metrics on a seed" in r.out, "identical arms are flagged", r.out)
    w = clone(after_gates(), "peek")
    exp(w, "run", "--next", "8", env={"TOY_MODE": "peek"})
    r = exp(w, "check")
    ok("tuning trial(s) recorded test/ metrics" in r.out, "test metrics in tuning trials are flagged", r.out)
    w = clone(complete(), "times")
    for i, secs in enumerate((100.0, 110.0, 12.0)):
        patch_record(w, f"E3-A1-D2-s{i}", seconds=secs)
    r = exp(w, "check")
    ok("E3 A1 on D2: run time far from the median 100 s: E3-A1-D2-s2 (12 s)" in r.out, "a run cut short is flagged",
       r.out)
    w = clone(after_gates(), "template")
    exp(w, "run", "--next", "5")
    L = launch(w)
    L["commands"][0]["command"] += ["--wd", "0"]
    set_launch(w, commands=L["commands"])
    exp(w, "run", "--next", "--experiment", "E3")
    r = exp(w, "check")
    ok("E3 A1 on D1: its runs were launched with 2 different command templates" in r.out,
       "a launch.json change between seeds is flagged", r.out)


def t_code_state():
    w = clone(after_gates(), "code")
    exp(w, "run", "--next", "7")  # A1 on D1: trials and finals at the first commit
    open(os.path.join(w, "toy.py"), "a", encoding="utf-8").write("\n# changed\n")
    open(os.path.join(w, "helper.py"), "w", encoding="utf-8").write("x = 1\n")
    open(os.path.join(w, "notes.txt"), "w", encoding="utf-8").write("not code\n")
    r = exp(w, "env")
    ok("uncommitted changes, saved as env/" in r.out and "helper.py" in r.out and "notes.txt" not in r.out,
       "env reports uncommitted changes and untracked code files only", r.out)
    exp(w, "run", "--next", "1")
    rec = record(w, "E3-A1-D2-t00")
    ok(rec["code"]["dirty"] is True and os.path.exists(os.path.join(w, "plan", rec["code"]["patch"]))
       and rec["code"]["untracked"] == ["helper.py"], "a dirty run keeps its diff", rec["code"])
    ok(b"# changed" in open(os.path.join(w, "plan", rec["code"]["patch"]), "rb").read(), "the diff holds the change")
    r = exp(w, "check")
    ok("ran with uncommitted changes" in r.out and "code files git does not track" in r.out, "check warns", r.out)
    git(w, "add", "toy.py", "helper.py")
    git(w, "commit", "-qm", "change")
    exp(w, "invalidate", "--run", "E3-A1-D2-t00", "--why", "ran on a dirty tree")
    exp(w, "run", "--next")
    r = exp(w, "check")
    ok("claim C2: the runs it compares, or the trials that chose their configurations, were made at 2 code states" in r.out and "claim C1: the runs" not in r.out,
       "two commits inside one comparison are flagged", r.out)
    new = record(w, "E4-A5-D1-s0")["code"]["commit"]
    ok(record(w, "E4-A5-D1-s0")["code"]["dirty"] is False, "the plan folder inside the repository is not a change")
    ex = os.path.join(w, "plan", "execution.md")
    open(ex, "w", encoding="utf-8").write(f"# Notebook\n\n## Code changes\n2026-01-02 {new[:8]}: comment added to "
                                          "toy.py; no behaviour change, earlier runs kept.\n\n## Open points\nnone\n")
    ok("made at 2 code states" not in exp(w, "check").out, "naming the commit under 'Code changes' answers it")
    w = fresh("nogit", repo=False)
    gated(w, upto="E1")
    r = exp(w, "check")
    ok("code not under version control" in r.out and record(w, "E1-A2-D1-s0")["code"]["commit"] is None,
       "runs outside a repository are flagged", r.out)
    set_launch(w, probe=None)
    ok("no `probe` command" in exp(w, "check").out, "a missing probe is flagged")
    ok(record(w, "E1-A2-D1-s0")["env"]["probe"].startswith("env/") and "toy==1.0" in open(
        os.path.join(w, "plan", record(w, "E1-A2-D1-s0")["env"]["probe"])).read(), "the probe output is saved")


def t_parse():
    w = fresh("parse")
    L = launch(w)
    for c in L["commands"]:
        c["command"].append("--no-json")
    set_launch(w, commands=L["commands"], parse=[
        {"metric": "test/acc", "regex": r"Test Acc: ([0-9.]+)"},
        {"metric": "select/acc", "regex": r"Val Acc: ([0-9.]+)", "pick": "max"},
        {"metric": "select/first", "regex": r"Val Acc: ([0-9.]+)", "pick": "first"}])
    exp(w, "trials")
    r = exp(w, "run", "--next")
    m = record(w, "E1-A2-D1-s0")["metrics"]
    ok(r.returncode == 0 and m["test/acc"]["source"] == "stdout.log:3" and m["select/acc"]["source"] == "stdout.log:2"
       and m["select/first"]["source"] == "stdout.log:1" and m["select/acc"]["matches"] == 2
       and m["select/acc"]["value"] - m["select/first"]["value"] > 4.9, "metrics are read from the log with the line",
       m)
    exp(w, "collect")
    one = [x for x in rows(w, "results.csv") if x["metric"] == "test/acc"][0]
    ok(one["source"] == "runs/E1-A2-D1-s0/a1/stdout.log:3" and len(one["sha256"]) == 64,
       "results.csv points at the log line", one)
    set_launch(w, parse=[{"metric": "test/acc", "regex": r"Final: ([0-9.]+)"}])
    r = exp(w, "run", "E1-A2-D1-s0", "--redo", "test")
    ok(r.returncode == 1 and "metric missing: test/acc" in r.out, "a rule that matches nothing leaves the metric out",
       r.out)


def t_placeholders():
    w = fresh("ph")
    exp(w, "trials")
    base = ["{python}", "toy.py", "--arm", "{arm}", "--data", "{data}", "--seed", "{seed}", "--out", "{run_dir}"]
    set_launch(w, commands=[{"arm": "*", "command": base + ["--x", "{sed}"]}])
    r = exp(w, "run", "E1-A2-D1-s0", "--dry")
    ok(r.returncode != 0 and "unknown placeholder {sed}" in r.out, "an unknown placeholder is an error", r.out)
    set_launch(w, commands=[{"arm": "*", "command": base + ["--lr", "{cfg.lr}"]}])
    r = exp(w, "run", "E1-A2-D1-s0", "--dry")
    ok(r.returncode != 0 and "{cfg.lr} has no value in the run's configuration" in r.out,
       "a configuration value the run does not have is an error", r.out)
    set_launch(w, configs={"A2": {"lr": 0.01}, "A2@D1": {"lr": 0.02}},
               commands=[{"arm": "*", "command": base + ["--lr", "{cfg.lr}", "--tag", "{{x}}-{experiment}-{index}"]}])
    r = exp(w, "run", "E1-A2-D1-s0", "--dry")
    ok("'0.02'" in r.out and "'{x}-E1-s0'" in r.out and "seed 11" in r.out,
       "`configs` (most specific wins), literal braces and run fields", r.out)
    ok(attempts(w, "E1-A2-D1-s0") == [], "--dry leaves no attempt behind")
    set_launch(w, commands=[{"arm": "*", "command": "\"{python}\" toy.py --arm {arm} --data {data} --seed {seed} "
                                                    "--out \"{run_dir}\" && echo Test Acc: 1.5"}],
               parse=[{"metric": "extra", "regex": r"Test Acc: ([0-9.]+)$", "pick": "last"}],
               env={"TOY_SLEEP": "0", "TAG": "{run}"})
    r = exp(w, "run", "E1-A2-D1-s0")
    rec = record(w, "E1-A2-D1-s0")
    ok(r.returncode == 0 and rec["metrics"]["extra"]["value"] == 1.5 and rec["env_set"]["TAG"] == "E1-A2-D1-s0",
       "a string command runs through the shell; `env` values are filled", r.out)
    set_launch(w, cwd="nowhere")
    r = exp(w, "run", "E1-A2-D1-s0", "--redo", "x")
    ok(r.returncode != 0 and "is not a folder" in r.out, "a cwd that does not exist is an error", r.out)
    set_launch(w, cwd="..", seeds=[5, 5, 6])
    ok("`seeds` repeats a value" in exp(w, "check").out, "duplicate seeds are a problem")
    set_launch(w, seeds=[5])
    r = exp(w, "check")
    ok("`seeds` has 1 value(s), the plan needs 3" in r.out, "a short seed list is a problem", r.out)
    set_launch(w, seeds=[1, 2, 3], select_metric="test/acc")
    ok("`select_metric` is a test/ metric" in exp(w, "check").out, "selecting on the test split is a problem")
    set_launch(w, select_metric="select/acc", tune_seed=2, require={"final": []})
    r = exp(w, "check")
    ok("`tune_seed` is also one of `seeds`" in r.out and "`require.final` names no metric" in r.out,
       "tune seed among the seeds and no required metric are warned", r.out)
    open(os.path.join(w, "plan", "launch.json"), "w").write("{ not json")
    r = exp(w, "next")
    ok(r.returncode != 0 and "not valid JSON" in r.out, "a broken launch.json is reported", r.out)


def t_adhoc_import():
    w = clone(after_gates(), "adhoc")
    r = exp(w, "run", "--adhoc", "probe1", "--arm", "A1", "--data", "D1", "--seed", "7", "--config", '{"lr": 0.01}',
            "--", sys.executable, "toy.py", "--arm", "A1", "--data", "D1", "--seed", "{seed}", "--lr", "{cfg.lr}",
            "--out", "{run_dir}")
    ok(r.returncode == 0 and "ad hoc: exploratory" in r.out and record(w, "adhoc.probe1")["seed"] == 7,
       "an ad hoc run is recorded", r.out)
    r = exp(w, "run", "--adhoc", "probe1", "--", sys.executable, "-c", "print(1)")
    ok(r.returncode != 0 and "choose another name" in r.out, "an ad hoc name is used once", r.out)
    r = exp(w, "run", "E3-A1-D1-t00", "--", "echo", "x")
    ok(r.returncode != 0 and "goes with --adhoc" in r.out, "a command after -- needs --adhoc", r.out)
    r = exp(w, "check")
    ok("1 run(s) outside the plan (adhoc.probe1)" in r.out, "check lists runs outside the plan", r.out)
    exp(w, "collect")
    a = [x for x in rows(w, "results.csv") if x["run"] == "adhoc.probe1"]
    ok(a and a[0]["experiments"] == "adhoc" and a[0]["exploratory"] == "yes" and a[0]["arm"] == "A1",
       "ad hoc results are exploratory", a[:1])
    src = os.path.join(w, "old-metrics.json")
    json.dump({"select": {"acc": 81.5}}, open(src, "w"))
    r = exp(w, "import", "E3-A1-D1-t00", "--metrics", src, "--why", "run last week on the cluster", "--commit",
            "abc123", "--hours", "2", "--config", '{"lr": 0.000226639, "wd": 0}')
    rec = record(w, "E3-A1-D1-t00")
    ok(r.returncode == 0 and rec["imported"] and rec["metrics"]["select/acc"]["value"] == 81.5
       and rec["seconds"] == 7200 and rec["seed"] == 1000, "a run made elsewhere is imported (nested metrics read)",
       r.out)
    r = exp(w, "import", "E3-A1-D1-t00", "--metrics", src, "--why", "again")
    ok(r.returncode != 0 and "is done" in r.out, "a done run is not imported over", r.out)
    r = exp(w, "import", "E3-A1-D1-t01", "--metrics", os.path.join(w, "missing.json"), "--why", "x")
    ok(r.returncode != 0, "a missing file is refused")
    r = exp(w, "import", "whatever", "--metrics", src, "--why", "x")
    ok(r.returncode != 0 and "adhoc.<name>" in r.out, "an unplanned import must be named adhoc.*", r.out)
    r = exp(w, "import", "E3-A1-D1-s0", "--metrics", src, "--why", "x")
    ok(r.returncode == 1 and "metric missing: test/acc" in r.out, "an import without the required metric fails",
       r.out)
    ok("were imported, with no environment or command on record: E3-A1-D1-t00" in exp(w, "check").out,
       "check lists imported runs")
    e = os.path.join(ROOT, "noplan")
    os.makedirs(os.path.join(e, "plan"))
    exp(e, "init", "--repo", ".")
    r = exp(e, "run", "--adhoc", "hello", "--", sys.executable, "-c",
            "import json,os;json.dump({'test/acc':0.5},open(os.path.join(os.environ['EXP_RUN_DIR'],'metrics.json'),'w'))")
    ok(r.returncode == 0 and "test/acc=0.5" in r.out, "a folder without a plan runs ad hoc commands", r.out)
    ok("no plan here: 1 ad hoc attempt" in exp(e, "status").out, "status without a plan")
    r = exp(e, "run", "--next")
    ok(r.returncode != 0 and "no runs.csv" in r.out, "planned runs need a plan", r.out)
    exp(e, "collect")
    ok(rows(e, "results.csv")[0]["exploratory"] == "yes", "collect without a plan")


def t_lost_and_timeout():
    w = clone(after_gates(), "lost")
    d = os.path.join(w, "plan", "runs", "E3-A1-D1-t00", "a1")
    os.makedirs(d)
    import socket
    json.dump({"run": "E3-A1-D1-t00", "attempt": "a1", "state": "running", "host": socket.gethostname(),
               "pid": 999999, "phase": "tune", "arm": "A1", "data": "D1", "index": "t00", "experiment": "E3"},
              open(os.path.join(d, "run.json"), "w"))
    open(os.path.join(d, "heartbeat"), "w").write("x")
    r = exp(w, "next")
    ok("E3-A1-D1-t00 a1 lost" in r.out and "ready    E3-A1-D1-t00" not in r.out,
       "a running record whose process is gone is lost", r.out)
    exp(w, "note", "E3-A1-D1-t00", "--cause", "infra", "--why", "machine rebooted")
    ok(record(w, "E3-A1-D1-t00")["state"] == "failed" and "ready    E3-A1-D1-t00" in exp(w, "next").out,
       "after the note it can run again")
    d = os.path.join(w, "plan", "runs", "E3-A1-D1-t01", "a1")
    os.makedirs(d)
    json.dump({"run": "E3-A1-D1-t01", "attempt": "a1", "state": "running", "host": "another-host", "pid": 1},
              open(os.path.join(d, "run.json"), "w"))
    open(os.path.join(d, "heartbeat"), "w").write("x")
    r = exp(w, "next")
    ok("running  E3-A1-D1-t01 a1 on another-host" in r.out, "a fresh heartbeat from another host is running", r.out)
    r = exp(w, "run", "E3-A1-D1-t01")
    ok(r.returncode != 0 and "is running" in r.out, "a running run is not started twice", r.out)
    old = time.time() - 3600
    os.utime(os.path.join(d, "heartbeat"), (old, old))
    ok("E3-A1-D1-t01 a1 lost" in exp(w, "next").out, "a stale heartbeat is lost")
    t0 = time.time()
    r = exp(w, "run", "E3-A1-D1-t02", "--timeout", "0.0005", env={"TOY_SLEEP": "60"})
    ok(r.returncode == 1 and "killed (timeout after 0.0005 h)" in r.out and time.time() - t0 < 30,
       "a run over its time limit is killed", r.out)
    ok(record(w, "E3-A1-D1-t02")["state"] == "killed", "and recorded as killed")


def t_parallel():
    w = clone(after_gates(), "parallel")
    cmd = GS + ["exp", "run", os.path.join(w, "plan"), "--next", "--experiment", "E3"]
    env = dict(os.environ, TOY_SLEEP="0.3")
    ps = [subprocess.Popen(cmd, cwd=w, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
          for _ in range(3)]
    outs = [p.communicate()[0] for p in ps]
    runs = [r["run"] for r in rows(w, "runs.csv") if r["experiment"] == "E3" and not r["reuses"]]
    counts = {r: attempts(w, r) for r in runs}
    ok(all(v == ["a1"] for v in counts.values()), "three workers on one queue run each run exactly once",
       {k: v for k, v in counts.items() if v != ["a1"]} or outs)
    ok(all(o.count("start ") >= 2 for o in outs), "each worker did some of the work", [o.count("start ") for o in outs])
    r = exp(w, "check")
    ok("21 of 35" not in r.out and r.returncode == 0, "the result is consistent", r.out)


def t_data_and_budget():
    w = clone(after_gates(), "data")
    os.makedirs(os.path.join(w, "ds"))
    open(os.path.join(w, "ds", "train.csv"), "w").write("a,b\n1,2\n")
    open(os.path.join(w, "ds", "test.csv"), "w").write("a,b\n3,4\n")
    set_launch(w, data={"D1": {"path": "../ds", "name": "toy-a"}, "D2": {"path": "../ds"}})
    r = exp(w, "data")
    ok("D1: 2 file(s)" in r.out and "names and sizes" in r.out, "data fingerprints a folder", r.out)
    ok("unchanged" in exp(w, "data", "D1").out, "an unchanged dataset is recognised")
    exp(w, "run", "--next", "7")
    fp = record(w, "E3-A1-D1-s0")["data_fingerprint"]
    ok(fp and len(fp) == 16, "runs record the fingerprint of their dataset", fp)
    open(os.path.join(w, "ds", "train.csv"), "a").write("5,6\n")
    r = exp(w, "data")
    ok("D1: CHANGED" in r.out, "a changed dataset is reported", r.out)
    exp(w, "invalidate", "--run", "E3-A1-D1-s2", "--why", "test")
    exp(w, "run", "E3-A1-D1-s2")
    ok("claim C1: D1 had 2 different fingerprints" in exp(w, "check").out, "and flagged inside a comparison")
    r1 = exp(w, "data", "--content").out
    open(os.path.join(w, "ds", "test.csv"), "w").write("a,b\n3,5\n")  # same size, other bytes
    r2 = exp(w, "data", "--content").out
    ok("CHANGED" in r2 and "contents" in r1, "--content sees a change that keeps the size", r2)
    w = clone(complete(), "budget")
    plan = os.path.join(w, "plan", "plan.md")
    text = open(plan, encoding="utf-8").read().replace("budget_gpu_hours: 2", "budget_gpu_hours: 0.000001")
    open(plan, "w", encoding="utf-8").write(text)
    ok("the budget is" in exp(w, "check").out and "spent" in exp(w, "check").out, "spending over the budget is warned")
    w = clone(after_gates(), "budget2")
    for i in range(4):
        patch_record(w, f"E2-A2-D1-t0{i}", seconds=3600.0)
    r = exp(w, "status")
    ok("OVER BUDGET" in r.out, "status projects the remaining cost from measured runs", r.out)
    plan = os.path.join(w, "plan", "plan.md")
    text = open(plan, encoding="utf-8").read().replace("budget_gpu_hours: 2", "budget_gpu_hours: 2\nbudget_unit: USD")
    open(plan, "w", encoding="utf-8").write(text)
    set_launch(w, cost_metric="train/loss")
    r = exp(w, "status")
    ok("cost in USD" in r.out and "spent 0.08 USD" in r.out, "another budget unit reads the cost metric", r.out)


def t_record_integrity():
    w = clone(complete(), "rec1")
    rec = record(w, "E3-A1-D1-s0")
    rec["metrics"]["test/acc"]["value"] = 95.0
    patch_record(w, "E3-A1-D1-s0", metrics=rec["metrics"])
    r = exp(w, "check")
    ok(r.returncode == 1 and "the record says test/acc = 95.0 from metrics.json; the file says" in r.out,
       "a record that disagrees with its metrics file is a problem", r.out)
    w = clone(after_gates(), "rec2")
    exp(w, "run", "--next", "1", env={"TOY_MODE": "crash"})
    patch_record(w, "E3-A1-D1-t00", state="done", metrics={"select/acc": {"value": 99, "source": "metrics.json"}})
    r = exp(w, "check")
    ok(r.returncode == 1 and "recorded as done with exit code 3" in r.out and "left no such file" in r.out,
       "a failed attempt relabelled done is a problem", r.out)
    w = clone(after_gates(), "rec3")
    exp(w, "run", "--next", "7")
    set_launch(w, seeds=[11, 22, 99], tune_seed=7)
    exp(w, "run", "--next", "--experiment", "E3")
    r = exp(w, "check")
    ok(r.returncode == 1 and "E3-A1-D1-s2 a1: ran with seed 33; launch.json now gives seed index s2 = 99" in r.out
       and "E3-A1-D1-t00 a1: ran with seed 1000; launch.json now gives tune_seed = 7" in r.out,
       "a seed list or tune seed changed after runs is a problem", r.out)
    w = clone(complete(), "rec4")
    exp(w, "invalidate", "--arm", "A5", "--why", "test")
    L = launch(w)
    L["config_from"].pop("A5")
    set_launch(w, config_from=L["config_from"], configs={"A5": {"lr": 0.001, "wd": 0}})
    exp(w, "run", "E4-A5-D1-s0")
    set_launch(w, configs={"A5": {"lr": 0.1, "wd": 0.1}})
    exp(w, "run", "E4-A5-D1-s1", "E4-A5-D1-s2")
    r = exp(w, "check")
    ok(r.returncode == 1 and "E4-A5-D1-s0: ran with" in r.out and "`configs` now gives" in r.out,
       "a fixed arm whose seeds ran different configurations is a problem", r.out)
    w = clone(after_gates(), "rec5")
    exp(w, "run", "--next", "1")
    p = os.path.join(w, "plan", "trials.csv")
    text = open(p, encoding="utf-8").read()
    t = rows(w, "trials.csv")[0]["config"]
    first = [x for x in rows(w, "trials.csv") if x["arm"] == "A1" and x["data"] == "D1" and x["index"] == "t00"][0]
    open(p, "w", encoding="utf-8", newline="").write(text.replace(
        'A1,D1,t00,A1,"' + first["config"].replace('"', '""') + '"', 'A1,D1,t00,A1,"{""lr"": 0.5, ""wd"": 0}"'))
    r = exp(w, "check")
    ok(r.returncode == 1 and "E3-A1-D1-t00 a1: ran with" in r.out and "trials.csv gives" in r.out,
       "a trial whose trials.csv row was edited is a problem", r.out)
    open(p, "w", encoding="utf-8", newline="").write(text.replace(
        'A1,D1,t00,A1,"' + first["config"].replace('"', '""') + '"', 'A1,D1,t00,A1,'))
    r = exp(w, "next")
    ok(r.returncode == 0 and "Traceback" not in r.out, "an empty config cell does not crash", r.out)
    w = clone(after_gates(), "rec6")
    r = exp(w, "gate", "E2", "--reported", "90", "--tolerance", "50")
    ok("tolerance given on the command line (50.0), the plan's is 2" in exp(w, "check").out,
       "a gate passed with another tolerance than the plan's is warned", exp(w, "check").out)
    r = exp(w, "gate", "E2", "--reported", "79.9", "--metric", "select/acc")
    ok(r.returncode != 0 and "not a test/ metric" in r.out, "a reproduction gate on a select/ metric is refused", r.out)
    exp(w, "gate", "E2", "--reported", "95")
    exp(w, "gate", "E2", "--reported", "80")
    ok("went from fail to pass with no run made in between" in exp(w, "check").out, "fail then pass with no new run")
    r = exp(w, "gate", "E3", "--override", "x")
    ok(r.returncode != 0 and "only sanity and reproduction" in r.out, "only gated experiments take a gate", r.out)
    r = exp(w, "run", "--next", "5")
    ok("test/acc recorded" in r.out and "test/acc=" not in r.out, "test numbers of a running comparison are hidden",
       r.out)
    ok("recorded (shown when" in exp(w, "show", "E3-A1-D1-s0").out, "also in show")
    r = exp(w, "measure", "E3")
    ok(r.returncode != 0 and "not looked at" in r.out, "measure refuses test numbers mid-comparison", r.out)
    ok("test/acc = 7" in exp(w, "show", "E2-A2-D1-s0").out, "a reproduction's test numbers are shown")
    exp(w, "run", "--next", "1", env={"TOY_MODE": "nan"})
    exp(w, "note", "E3-A1-D1-s1", "--cause", "infra", "--why", "cosmic ray")
    r = exp(w, "check")
    ok("ended without a usable metric and were labelled infra" in r.out
       and "attempts set aside and run again, per arm: A1 1, A2 0" in r.out, "NaN labelled infra and uneven retries",
       r.out)
    set_launch(w, parse=[{"metric": "test/acc", "regex": "Test Acc: ([0-9.]+)", "pick": "max"}])
    ok("choosing the best test score" in exp(w, "check").out, "pick max on a test metric is a problem")
    w = clone(after_gates(), "rec7")
    exp(w, "run", "--next", "4")
    open(os.path.join(w, "toy.py"), "a", encoding="utf-8").write("\n# c\n")
    git(w, "commit", "-qam", "c")
    exp(w, "run", "--next")
    r = exp(w, "check")
    ok("claim C1: the runs it compares, or the trials that chose their configurations, were made at 2" in r.out,
       "a commit between an arm's trials and its finals is flagged", r.out)
    w = fresh("rec8")
    plan = os.path.join(w, "plan", "plan.md")
    text = open(plan, encoding="utf-8").read().replace("budget_gpu_hours: 2", "budget_gpu_hours: 2\nbudget_unit: CPU hours")
    open(plan, "w", encoding="utf-8").write(text)
    set_launch(w, devices=0)
    exp(w, "trials")
    exp(w, "run", "--next", "--unfrozen")
    ok(record(w, "E1-A2-D1-s0")["cost"] > 0, "CPU hours cost wall-clock time even with devices 0")


def t_misc():
    w = clone(after_gates(), "misc")
    r = exp(w, "run", "--adhoc", "smoke-A1", "--", sys.executable, "-c", "print(1)")
    ok(r.returncode == 0, "an ad hoc name may hold a hyphen", r.out)
    set_launch(w, require={"final": ["test/acc"], "tune": [], "E4": ["select/acc"], "main": ["nope"]})
    exp(w, "run", "--next", "4")
    r = exp(w, "run", "E3-A1-D1-s0")
    ok(r.returncode == 1 and "metric missing: nope" in r.out, "`require` by experiment kind", r.out)
    open(os.path.join(w, "plan", "execution.md"), "w", encoding="utf-8").write(
        "# N\n\n## Open points\nto go on: gate E2 --override \"<why, with your agreement>\"\n")
    ok("still hold the template text" not in exp(w, "check").out, "angle brackets of your own are not template text")
    p = subprocess.Popen(GS + ["exp", "run", os.path.join(w, "plan"), "E3-A1-D2-t00"], cwd=w,
                         env=dict(os.environ, TOY_SLEEP="60"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for _ in range(60):
        time.sleep(0.5)
        if os.path.exists(os.path.join(w, "plan", "runs", "E3-A1-D2-t00", "a1", "run.json")):
            break
    time.sleep(1)
    r = exp(w, "stop", "E3-A1-D2-t00")
    p.wait(timeout=60)
    ok(record(w, "E3-A1-D2-t00")["state"] == "killed" and "needs a cause" in r.out, "stop ends a running attempt",
       r.out)
    r = exp(w, "stop", "E3-A1-D2-t00")
    ok(r.returncode != 0 and "no running attempt" in r.out, "stop with nothing running", r.out)
    w2 = fresh("noplantune")
    r = exp(w2, "trials")
    ok(r.returncode == 0, "trials on the fixture still works")


SCENARIOS = [t_init, t_draft, t_trials, t_flow, t_gate, t_failures, t_redo_invalidate, t_tamper,
             t_seed_and_arm_checks, t_code_state, t_parse, t_placeholders, t_adhoc_import, t_lost_and_timeout,
             t_parallel, t_data_and_budget, t_record_integrity, t_misc]


def main():
    pick = sys.argv[sys.argv.index("-k") + 1] if "-k" in sys.argv else ""
    t0 = time.time()
    try:
        for fn in SCENARIOS:
            if pick and pick not in fn.__name__:
                continue
            n = len(PASS) + len(FAIL)
            t = time.time()
            try:
                fn()
            except Exception as e:  # a scenario that cannot finish is a failure, not a crash of the suite
                ok(False, f"{fn.__name__} raised {type(e).__name__}", e)
            print(f"{fn.__name__:<26}{len(PASS) + len(FAIL) - n:>4} checks  {time.time() - t:5.1f} s")
    finally:
        shutil.rmtree(ROOT, ignore_errors=True)
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed in {time.time() - t0:.0f} s")
    sys.exit(1 if FAIL else 0)


class Scenarios(unittest.TestCase):
    """Each scenario of SCENARIOS is one test; it fails when any of its checks fails."""

    def setUp(self):
        warnings.simplefilter("ignore", ResourceWarning)  # the scenarios open files briefly, as the originals did

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(ROOT, ignore_errors=True)


def _scenario_test(fn):
    def test(self):
        n = len(FAIL)
        fn()
        self.assertEqual(FAIL[n:], [], f"{fn.__name__}: failed checks")
    return test


for _fn in SCENARIOS:
    setattr(Scenarios, "test_" + _fn.__name__, _scenario_test(_fn))


# ---------------------------------------------------------------- the sealed evaluator and the JSON card (gs only)

DISPATCH = os.path.join(PLUGIN, "gs", "hooks", "dispatch.py")
FILLED_CARD = """# Task card: toy

## Problem (required)
Classify toy points; better means higher accuracy on the sealed test split.

## Data and splits (required)
- Datasets and versions: synthetic toy points, generated by make_data.py
- Train and validation: data/train.csv and data/val.csv, split by row with seed 0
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
json.dump({"test/acc": len(rows) / 10, "n": len(rows)}, open(os.path.join(out, "metrics.json"), "w"))
print("scored", len(rows), "rows")
"""


class SealedEvaluator(unittest.TestCase):
    """`researchrsi init` writes the hooks' card; `researchrsi exp seal` moves the test split out and locks it; `researchrsi exp final` scores
    the promoted method once; the hooks read the card that these commands write."""

    def setUp(self):
        warnings.simplefilter("ignore", ResourceWarning)
        self.tmp = tempfile.mkdtemp(prefix="gs-seal-")
        self.root = os.path.realpath(os.path.join(self.tmp, "proj"))
        self.state = os.path.join(self.tmp, "hookstate")
        os.makedirs(os.path.join(self.root, "data"))
        os.makedirs(os.path.join(self.root, "research", "experiments", "e1"))
        for name, text in (("train.csv", "1\n2\n"), ("val.csv", "3\n"), ("test.csv", "7\n8\n9\n")):
            with open(os.path.join(self.root, "data", name), "w") as f:
                f.write(text)
        with open(os.path.join(self.root, "eval.py"), "w") as f:
            f.write(EVAL)
        self.env = dict(os.environ, GS_STATE=self.state, GS_MODE="gate")
        r = self.gs("init", "--problem", "toy", "--final-cmd", '["{python}", "eval.py", "{test}", "{out}"]')
        self.assertEqual(r.returncode, 0, r.out)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def gs(self, *args):
        r = subprocess.run(GS + list(args), cwd=self.root, env=self.env, capture_output=True, text=True)
        r.out = r.stdout + r.stderr
        return r

    def card(self):
        with open(os.path.join(self.root, ".researchrsi", "task_card.json")) as f:
            return json.load(f)

    def fill_card(self):
        with open(os.path.join(self.root, ".researchrsi", "task_card.md"), "w") as f:
            f.write(FILLED_CARD)

    def set_state(self, **kw):
        p = os.path.join(self.root, ".researchrsi", "state.json")
        with open(p) as f:
            s = json.load(f)
        s.update(kw)
        with open(p, "w") as f:
            json.dump(s, f)

    def hook(self, event, tool, inp):
        ev = {"cwd": self.root, "tool_name": tool, "tool_input": inp}
        p = subprocess.run([sys.executable, DISPATCH, event], input=json.dumps(ev), capture_output=True, text=True,
                           env=self.env, cwd=self.root)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if p.stdout.strip() else None

    def denied(self, tool, inp):
        out = self.hook("pre", tool, inp)
        return bool(out) and out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

    def test_init_writes_the_open_card(self):
        c = self.card()
        for k in ("sealed", "protected", "script_written", "eval_cmd", "test_eval_limit", "report", "registry",
                  "registry_keys", "final_cmd"):
            self.assertIn(k, c)
        self.assertFalse(c["locked"])
        self.assertEqual(c["sealed"], [])
        self.assertEqual(c["eval_cmd"], "researchrsi exp final")
        self.assertEqual(c["test_eval_limit"], 1)
        for p in (".researchrsi/config.json", ".researchrsi/state.json", "research/experiments/*/runs/**",
                  "research/experiments/*/results.csv", "research/experiments/*/ledger.csv",
                  "research/experiments/*/analysis/verdicts.json"):
            self.assertIn(p, c["protected"])
        self.assertIn(".researchrsi/state.json", c["script_written"])
        self.assertNotIn(".researchrsi/task_card.md", c["protected"])     # the scientist still fills the card
        self.assertNotIn(".researchrsi/config.json", c["script_written"])
        self.assertFalse(self.denied("Edit", {"file_path": os.path.join(self.root, ".researchrsi", "task_card.md")}))

    def test_seal_needs_a_filled_card(self):
        r = self.gs("exp", "seal")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("fill the task card", r.out)
        self.assertTrue(os.path.exists(os.path.join(self.root, "data", "test.csv")))

    def test_seal_moves_the_split_and_locks_the_card(self):
        self.fill_card()
        r = self.gs("exp", "seal", "--test", "data/val.csv")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not on the task card", r.out)
        want = hashlib.sha256(b"7\n8\n9\n").hexdigest()
        r = self.gs("exp", "seal")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "data", "test.csv")))
        vault = os.path.join(self.state, "sealed")
        moved = os.path.join(vault, "data", "test.csv")
        self.assertTrue(os.path.isfile(moved))
        self.assertEqual(stat.S_IMODE(os.stat(vault).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(moved).st_mode), 0o600)
        with open(os.path.join(vault, "manifest.json")) as f:
            self.assertEqual(json.load(f)["data/test.csv"]["sha256"], want)
        c = self.card()
        self.assertTrue(c["locked"])
        self.assertEqual(c["sealed"], ["data/test.csv"])
        self.assertEqual(c["sealed_sha256"]["data/test.csv"], want)
        for p in (".researchrsi/task_card.md", "eval.py"):    # I2: the card and the evaluation script are now protected
            self.assertIn(p, c["protected"])
        r = self.gs("exp", "seal")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("already sealed", r.out)
        r = self.gs("exp", "card", "--final-cmd", "cat {test}")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("locked", r.out)

    def test_seal_hashes_the_protocol_files(self):
        self.fill_card()
        r = self.gs("exp", "seal", "--protect", "metrics/*.py")      # a glob that matches nothing is skipped
        self.assertEqual(r.returncode, 0, r.out)
        c = self.card()
        ref = c["protected_sha256"]
        self.assertEqual(ref["eval.py"], hashlib.sha256(EVAL.encode()).hexdigest())
        self.assertEqual(ref[".researchrsi/task_card.md"], hashlib.sha256(FILLED_CARD.encode()).hexdigest())
        self.assertIn(".researchrsi/config.json", ref)
        self.assertIn("metrics/*.py", c["protected"])
        self.assertFalse([k for k in ref if k.startswith("metrics")], ref)
        self.assertFalse([k for k in ref if k in c["script_written"] or "/runs/" in k], ref)
        self.assertNotIn("data/test.csv", ref)
        self.assertEqual(self.gs("exp", "card").returncode, 0)
        self.assertEqual(self.card()["protected_sha256"], ref, "a later `researchrsi exp card` keeps the seal's hashes")

    def test_hooks_read_the_card(self):
        self.fill_card()
        self.assertEqual(self.gs("exp", "seal").returncode, 0)
        self.hook("start", "", {})
        edit = lambda rel: self.denied("Edit", {"file_path": os.path.join(self.root, rel), "old_string": "a",  # noqa: E731
                                                "new_string": "b"})
        for rel in (".researchrsi/task_card.md", ".researchrsi/state.json", ".researchrsi/config.json", ".researchrsi/task_card.json", "eval.py",
                    "research/experiments/e1/results.csv", "research/experiments/e1/runs/r/a1/metrics.json",
                    "research/experiments/e1/analysis/verdicts.json"):
            self.assertTrue(edit(rel), rel)
        self.assertFalse(edit("method.py"))
        self.assertFalse(edit("research/experiments/e1/analysis/report.md"))   # written by the analyst
        self.assertTrue(self.denied("Read", {"file_path": "data/test.csv"}))
        self.assertTrue(self.denied("Bash", {"command": "head data/test.csv"}))
        self.assertFalse(self.denied("Bash", {"command": "researchrsi exp final i1"}))
        # a gs command rewrites state.json through the shell: kept; a shell edit of eval.py: restored in gate mode
        self.set_state(round=1)
        with open(os.path.join(self.root, "eval.py"), "a") as f:
            f.write("# changed\n")
        self.hook("post", "Bash", {"command": "echo"})
        with open(os.path.join(self.root, ".researchrsi", "state.json")) as f:
            self.assertEqual(json.load(f)["round"], 1)
        with open(os.path.join(self.root, "eval.py")) as f:
            self.assertEqual(f.read(), EVAL)

    def test_final_scores_the_promoted_method_once(self):
        self.fill_card()
        self.assertEqual(self.gs("exp", "seal").returncode, 0)
        r = self.gs("exp", "final", "i1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no promoted method", r.out)
        self.set_state(best={"idea": "i1", "experiments": "research/experiments/e1", "commit": "abc"})
        r = self.gs("exp", "final", "i2")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not the promoted method", r.out)
        r = self.gs("exp", "final", "i1")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("test/acc = 0.3", r.out)
        out = os.path.join(self.root, "research", "experiments", "e1", "final", "i1")
        with open(os.path.join(out, "run.json")) as f:
            rec = json.load(f)
        self.assertEqual((rec["status"], rec["split"], rec["metrics"]["test/acc"]), ("ok", "test", 0.3))
        with open(os.path.join(self.root, ".researchrsi", "final.jsonl")) as f:
            self.assertEqual([json.loads(x)["idea"] for x in f], ["i1"])
        with open(os.path.join(self.state, "sealed", "access.jsonl")) as f:
            self.assertEqual(len([x for x in f if '"closes"' not in x]), 1)
        r = self.gs("exp", "final", "i1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("already scored", r.out)
        # a meta-review refinement kept as a new version of i1 in its own folder is scored once more
        os.makedirs(os.path.join(self.root, "research", "experiments", "e2"), exist_ok=True)
        self.set_state(best={"idea": "i1", "experiments": "research/experiments/e2", "commit": "abd", "version": 1})
        r = self.gs("exp", "final", "i1")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("already scored", self.gs("exp", "final", "i1").out)
        r = self.gs("exp", "final", "baseline")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no baseline recorded", r.out)

    def test_final_refuses_a_changed_split(self):
        self.fill_card()
        self.assertEqual(self.gs("exp", "seal").returncode, 0)
        self.set_state(baseline={"experiments": "research/experiments/e1", "card": None, "reproduced": True,
                                 "gates": []})
        with open(os.path.join(self.state, "sealed", "data", "test.csv"), "a") as f:
            f.write("10\n")
        r = self.gs("exp", "final", "baseline")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("does not match its recorded hash", r.out)


if __name__ == "__main__":
    main()


class SealGitHistory(SealedEvaluator):
    """A sealed split that git tracked: seal untracks and ignores it, and a run's patch never carries its rows."""

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root, *args], capture_output=True, text=True)

    def test_tracked_split_is_untracked_and_kept_out_of_patches(self):
        self.git("init", "-q")
        self.git("config", "user.email", "t@localhost")
        self.git("config", "user.name", "t")
        self.git("add", "-A")
        self.git("commit", "-qm", "data")
        self.fill_card()
        r = self.gs("exp", "seal", "--test", "data/test.csv")
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("untracked and ignored", r.out)
        self.assertEqual(self.git("ls-files", "data/test.csv").stdout.strip(), "")
        with open(os.path.join(self.root, ".gitignore")) as f:
            self.assertIn("/data/test.csv", f.read().splitlines())
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from gs import exp as gexp
        d = os.path.join(self.root, "research", "experiments", "e1")
        with open(os.path.join(self.root, "eval.py"), "a") as f:
            f.write("\n# local change\n")
        out = gexp.code_state(d, self.root)
        self.assertTrue(out["dirty"])
        with open(os.path.join(d, out["patch"]), encoding="utf-8") as f:
            patch = f.read()
        self.assertIn("local change", patch)
        self.assertNotIn("diff --git a/data/test.csv", patch)
        self.assertNotRegex(patch, r"(?m)^-[789]$")
