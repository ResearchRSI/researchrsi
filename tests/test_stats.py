"""Regression tests for `researchrsi stats` (gs/stats.py, the command line), ported with the tool.

Run:  python3 -m unittest tests.test_stats, or python3 tests/test_stats.py [-k <substring of a scenario name>]
Each scenario builds a small experiment folder with synthetic results (the numbers mean nothing) in a temporary
directory. The numerical functions are checked against scipy in tests/test_stats_numeric.py (skipped without scipy).
"""
import csv
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import importlib.util
import unittest
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
GS = [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); from gs.cli import main; "
      "sys.exit(main())", PLUGIN]  # the gs command line, run from this plugin
PASS, FAIL = [], []
ROOT = tempfile.mkdtemp(prefix="stats-tests-")
HAVE_MPL = importlib.util.find_spec("matplotlib") is not None
FIELDS = ["run", "experiments", "phase", "arm", "data", "index", "seed", "metric", "value", "outcome", "attempt",
          "commit", "dirty", "config", "hours", "source", "sha256", "imported", "exploratory"]


def ok(cond, name, detail=""):
    (PASS if cond else FAIL).append(name)
    if not cond:
        print(f"  FAIL {name}" + (f"\n       {str(detail)[-1800:]}" if detail else ""))


def run(w, *args):
    r = subprocess.run(GS + ["stats", args[0], w] + list(args[1:]), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    r.out = r.stdout + r.stderr
    return r


def wcsv(path, fields, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def result_rows(exp, arm, data, values, metric="test/acc", start=0, **kw):
    out = []
    for i, v in enumerate(values, start):
        row = {k: "" for k in FIELDS}
        row.update({"run": f"{exp.split(';')[0]}-{arm}-{data}-s{i}", "experiments": exp, "phase": "final", "arm": arm,
                    "data": data, "index": f"s{i}", "seed": str(i), "metric": metric,
                    "value": "" if v is None else repr(float(v)), "outcome": "done" if v is not None else
                    "failed:method", "attempt": "a1", "commit": "c1", "source": f"runs/x/a1/metrics.json"})
        row.update(kw)
        out.append(row)
    return out


BASE = [88.4, 88.7, 88.0, 88.5, 88.3, 88.6, 88.1, 88.9, 88.2, 88.5]
GOOD = [89.6, 89.9, 89.1, 89.8, 89.4, 89.7, 89.3, 90.0, 89.2, 89.6]


def make(name, results=None, claims=None, frozen=True, exps=None, data=None):
    w = os.path.join(ROOT, name)
    os.makedirs(w)
    open(os.path.join(w, "plan.md"), "w", encoding="utf-8").write(
        "---\ntitle: fx\nmode: original\nalpha: 0.05\npower: 0.8\nstatus: frozen\n---\n\n## Analysis plan\nWelch.\n")
    claims = claims or [
        {"id": "C0", "kind": "reproduction", "claim": "baseline reaches 88.0", "metric": "test/acc",
         "direction": "within", "arm": "A2", "against": "", "data": "D1", "effect": "1.0", "unit": "seeds",
         "rule": "within 1.0 of the reported 88.0 supports; more than 2.0 away counts against", "if_fails": "debug"},
        {"id": "C1", "kind": "main", "claim": "A1 beats A2 by 0.5", "metric": "test/acc", "direction": "higher",
         "arm": "A1", "against": "A2", "data": "D1", "effect": "0.5", "unit": "seeds",
         "rule": "gain >= 0.5 with the 95% interval above 0 supports; interval below 0.5 counts against",
         "if_fails": "negative result"}]
    wcsv(os.path.join(w, "claims.csv"), ["id", "kind", "claim", "metric", "direction", "arm", "against", "data",
                                         "effect", "unit", "noise", "noise_source", "rule", "if_fails"],
         [dict({"noise": "", "noise_source": ""}, **c) for c in claims])
    wcsv(os.path.join(w, "arms.csv"), ["id", "name", "role"], [{"id": "A1", "name": "ours", "role": "proposed"},
                                                               {"id": "A2", "name": "base", "role": "baseline"},
                                                               {"id": "A3", "name": "abl", "role": "ablation"}])
    wcsv(os.path.join(w, "data.csv"), ["id", "name", "test_n"],
         data or [{"id": "D1", "name": "one", "test_n": "10000"}, {"id": "D2", "name": "two", "test_n": "5000"}])
    wcsv(os.path.join(w, "experiments.csv"), ["id", "kind", "claims", "arms", "data", "seeds", "priority", "after"],
         exps or [{"id": "E2", "kind": "reproduction", "claims": "C0", "arms": "A2", "data": "D1", "seeds": "5",
                   "priority": "must", "after": ""},
                  {"id": "E3", "kind": "main", "claims": "C1", "arms": "A1;A2", "data": "D1", "seeds": "10",
                   "priority": "must", "after": "E2"}])
    if frozen:
        open(os.path.join(w, "freeze.json"), "w").write("{}")
    if results is None:
        results = (result_rows("E2;E3", "A2", "D1", BASE[:5]) + result_rows("E3", "A2", "D1", BASE[5:], start=5)
                   + result_rows("E3", "A1", "D1", GOOD))
    wcsv(os.path.join(w, "results.csv"), FIELDS, results)
    return w


def spec(w):
    return json.load(open(os.path.join(w, "analysis", "analysis.json"), encoding="utf-8"))


def set_spec(w, fn):
    s = spec(w)
    fn(s)
    json.dump(s, open(os.path.join(w, "analysis", "analysis.json"), "w", encoding="utf-8"), indent=1)


def fill(s):
    for c in s["claims"]:
        c["metric"] = "test/acc"
        if c["design"] == "one-sample":
            c["reported"], c["reported_runs"], c["against_rule"] = 88.0, 5, "abs(diff) > 2.0"
        else:
            c["supports"], c["against_rule"] = "gain >= 0.5 and lo > 0", "hi < 0.5"


def ready(name, **kw):
    w = make(name, **kw)
    run(w, "init")
    set_spec(w, fill)
    return w


def verdicts(w):
    return json.load(open(os.path.join(w, "analysis", "verdicts.json"), encoding="utf-8"))


# ---------------------------------------------------------------- scenarios

def t_init_lock():
    w = make("init")
    r = run(w, "init")
    s = spec(w)
    ok(r.returncode == 0 and s["family"] == ["C1"] and [c["design"] for c in s["claims"]] == ["one-sample",
                                                                                                "two-sample"]
       and s["claims"][0]["supports"] == "abs(diff) <= 1.0" and s["claims"][1]["experiment"] == "E3"
       and s["claims"][0]["metric"] == "test/acc", "init drafts the spec from the plan", s)
    r = run(w, "lock")
    ok(r.returncode != 0 and "placeholder" in r.out, "a spec with placeholders is not locked", r.out)
    r = run(w, "verdicts")
    ok(r.returncode != 0, "nor are verdicts computed")
    r = run(w, "describe")
    ok("E3     A1" in r.out and "shown once analysis.json is locked" in r.out and "89." not in r.out
       and "E2     A2       D1      test/acc                5      88.38" in r.out,
       "before the lock, describe holds back the comparison but shows the reproduction", r.out)
    set_spec(w, fill)
    r = run(w, "verdicts")
    ok(r.returncode != 0 and "not locked" in r.out, "verdicts need the lock", r.out)
    r = run(w, "lock")
    ok(r.returncode == 0 and "first lock" in r.out, "lock", r.out)
    ok("89.56" in run(w, "describe").out, "after the lock, describe shows everything")
    ok("already locked" in run(w, "lock").out, "locking twice changes nothing")
    set_spec(w, lambda s: s["claims"][1].update(supports="gain >= 0.3 and lo > 0"))
    r = run(w, "verdicts")
    ok(r.returncode != 0 and "changed since it was locked" in r.out, "a changed spec blocks verdicts", r.out)
    r = run(w, "lock")
    ok(r.returncode != 0 and "--amend" in r.out, "relocking needs a reason", r.out)
    r = run(w, "lock", "--amend", "threshold mistyped")
    ok(r.returncode == 0 and "`supports` uses 0.3, which the plan's rule does not mention" in r.out,
       "an amendment is accepted, and a threshold not in the plan is warned", r.out)
    r = run(w, "verdicts")
    ok("The analysis was amended after its lock" in r.out and "threshold mistyped" in r.out
       and "(changed: C1" in r.out and "its analysis was amended after the lock" in r.out
       and "C1: supports (exploratory)" in r.out, "an amended claim becomes exploratory, and the summary says so",
       r.out)
    before = open(os.path.join(w, "analysis", "analysis.json")).read()
    run(w, "init")
    ok(before == open(os.path.join(w, "analysis", "analysis.json")).read(), "init never overwrites")


def t_verdicts():
    w = ready("v1")
    run(w, "lock")
    r = run(w, "verdicts")
    v = verdicts(w)
    c1 = [x for x in v["results"] if x["claim"] == "C1"][0]
    ok(r.returncode == 0 and v["claims"]["C1"] == {"verdict": "supports", "rows": 1, "supports": 1, "against": 0,
                                                   "needed": 1, "status": "confirmatory"}, "C1 supports", v["claims"])
    ok(abs(c1["diff"] - 1.14) < 1e-9 and c1["n"] == 10 and c1["n_against"] == 10 and c1["lo"] < 1.14 < c1["hi"]
       and c1["p"] < 0.001 and c1["in_family"], "the numbers of the comparison", c1)
    ok(v["claims"]["C0"]["verdict"] == "supports" and v["claims"]["C0"]["status"] == "exploratory",
       "the reproduction claim is judged and is not confirmatory", v["claims"])
    ok("Rule in the plan: gain >= 0.5 with the 95% interval above 0 supports" in r.out
       and "Rule as applied: supports when `gain >= 0.5 and lo > 0`" in r.out, "the summary shows both rules", r.out)
    ok("would be detected 80% of the time" in r.out and "the reported number is treated as exact; it is a mean over "
       "5 run(s)" in r.out, "sensitivity and the reported-number caveat", r.out)
    # inconclusive and against
    w = ready("v2", results=result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", [x + 0.45 for x in BASE[::-1]])
              + result_rows("E2", "A2", "D1", [85.2, 85.4, 85.9, 85.5, 85.6]))
    run(w, "lock")
    r = run(w, "verdicts")
    v = verdicts(w)
    ok(v["claims"]["C1"]["verdict"] == "inconclusive" and "inconclusive is not \"no effect\"" in r.out
       and "the plan, if the claim is not supported: negative result" in r.out, "inconclusive", r.out)
    ok(v["claims"]["C0"]["verdict"] == "counts against", "the reproduction counts against beyond 2.0", v["claims"])
    w = ready("v3", results=result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", [x - 0.3 for x in BASE[::-1]]))
    run(w, "lock")
    run(w, "verdicts")
    ok(verdicts(w)["claims"]["C1"]["verdict"] == "counts against", "counts against")
    ok(verdicts(w)["claims"]["C0"]["verdict"] == "undetermined", "a claim with no runs has no verdict")
    # lower is better
    w = ready("v4", results=result_rows("E3", "A2", "D1", [0.52, 0.55, 0.50, 0.53, 0.51], metric="test/loss")
              + result_rows("E3", "A1", "D1", [0.40, 0.42, 0.39, 0.41, 0.43], metric="test/loss"),
              claims=[{"id": "C1", "kind": "main", "claim": "lower loss", "metric": "test/loss",
                       "direction": "lower", "arm": "A1", "against": "A2", "data": "D1", "effect": "0.05",
                       "unit": "seeds", "rule": "gain >= 0.05 and interval above 0 supports; below 0.05 against",
                       "if_fails": ""}],
              exps=[{"id": "E3", "kind": "main", "claims": "C1", "arms": "A1;A2", "data": "D1", "seeds": "5",
                     "priority": "must", "after": ""}])
    set_spec(w, lambda s: s["claims"][0].update(metric="test/loss", supports="gain >= 0.05 and lo > 0",
                                                against_rule="hi < 0.05"))
    run(w, "lock")
    run(w, "verdicts")
    c = verdicts(w)["results"][0]
    ok(c["verdict"] == "supports" and c["gain"] > 0 > c["diff"] and c["lo"] > 0, "direction lower: gain is the "
       "improvement, diff the raw difference", c)


def t_flags():
    rows = result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", GOOD[:7])
    w = ready("f1", results=rows)
    run(w, "lock")
    r = run(w, "verdicts")
    ok("C1: supports (exploratory)" in r.out and "A1 has 7 of 10 planned seeds" in r.out,
       "fewer seeds than planned makes the verdict exploratory", r.out)
    ok("a main claim whose result is exploratory" in run(w, "check").out, "and check says so")
    w = ready("f2", results=result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", GOOD, exploratory="yes"))
    run(w, "lock")
    ok("some runs are exploratory" in run(w, "verdicts").out, "exploratory runs make the verdict exploratory")
    w = ready("f3", frozen=False)
    run(w, "lock")
    ok("the plan was never frozen" in run(w, "verdicts").out, "an unfrozen plan makes every verdict exploratory")
    w = ready("f4", results=result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", GOOD[:8] + [None, None]))
    run(w, "lock")
    r = run(w, "verdicts")
    ok("2 run(s) of A1 failed because of the method; left out" in r.out and "gives no `failures` policy" in r.out,
       "failed runs are counted and need a policy", r.out)
    r = run(w, "check")
    ok(r.returncode == 1 and "decide from the plan how failed runs count" in r.out, "check refuses without one", r.out)
    set_spec(w, lambda s: s["claims"][1].update(failures={"policy": "impute", "value": 10.0}))
    run(w, "lock", "--amend", "the plan counts a diverged run at chance")
    r = run(w, "verdicts")
    c = [x for x in verdicts(w)["results"] if x["claim"] == "C1"][0]
    ok(c["n"] == 10 and c["mean"] < 80 and "counted at 10.0" in r.out, "impute counts failures at the stated value", c)
    os.makedirs(os.path.join(w, "gates"))
    json.dump([{"result": "fail"}, {"result": "override", "detail": "x"}], open(os.path.join(w, "gates", "E2.json"), "w"))
    ok("the gate of E2 was overridden: the baseline of record is the measured one" in run(w, "verdicts").out,
       "an overridden gate upstream is carried into the verdict")
    os.makedirs(os.path.join(w, "selected"))
    json.dump({"cell": "E3-A1-D1", "arm": "A1", "data": "D1", "metric": "select/acc", "mode": "max", "index": "t1",
               "value": 90.0, "config": {"lr": 0.1}, "done": 3, "failed": 0, "run": "E3-A1-D1-t1",
               "trials": [{"value": 90.0}, {"value": 89.2}, {"value": 88.0}]},
              open(os.path.join(w, "selected", "E3-A1-D1.json"), "w"))
    set_spec(w, lambda s: s.update(proportion_scale={"test/acc": 100}))
    run(w, "lock", "--amend", "scale")
    r = run(w, "verdicts")
    ok("the two best of A1's 3 trials differ by 0.80 on select/acc" in r.out and "test examples has a 95% interval "
       "of about +/-" in r.out, "tuning gap and test-set resolution are reported", r.out)
    # close call
    w = ready("f5", results=result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", [x + 0.501 for x in BASE]))
    run(w, "lock")
    ok("close call: gain is 0.501" in run(w, "verdicts").out, "a verdict that turns on a hair is marked")


def t_designs():
    rows = result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", [x + 0.6 + 0.01 * i for i, x in enumerate(BASE)])
    w = ready("d1", results=rows)
    set_spec(w, lambda s: s["claims"][1].update(design="paired", test="sign-flip"))
    run(w, "lock")
    r = run(w, "verdicts")
    c = [x for x in verdicts(w)["results"] if x["claim"] == "C1"][0]
    ok(c["verdict"] == "supports" and c["hi"] - c["lo"] < 0.1 and "sign-flip test, exact" in r.out
       and abs(c["p"] - 2 / 1024) < 1e-12, "paired by seed index, exact sign-flip", c)
    set_spec(w, lambda s: s["claims"][1].update(design="two-sample", test="permutation", interval="bootstrap"))
    run(w, "lock", "--amend", "test")
    r = run(w, "verdicts")
    ok("permutation test, exact" in r.out and "bootstrap interval" in r.out, "permutation and bootstrap", r.out)
    set_spec(w, lambda s: s["claims"][1].update(test="wilcoxon"))
    r = run(w, "lock", "--amend", "x")
    ok(r.returncode != 0 and "does not go with design two-sample" in r.out, "a test must fit the design", r.out)
    # several datasets: per dataset with Holm, aggregate, datasets unit
    cl = [{"id": "C1", "kind": "main", "claim": "A1 beats A2 on both", "metric": "test/acc", "direction": "higher",
           "arm": "A1", "against": "A2", "data": "D1;D2", "effect": "0.5", "unit": "seeds",
           "rule": "gain >= 0.5 with interval above 0 supports; below 0.5 against", "if_fails": ""}]
    ex = [{"id": "E3", "kind": "main", "claims": "C1", "arms": "A1;A2", "data": "D1;D2", "seeds": "5",
           "priority": "must", "after": ""}]
    rows = (result_rows("E3", "A2", "D1", BASE[:5]) + result_rows("E3", "A1", "D1", GOOD[:5])
            + result_rows("E3", "A2", "D2", BASE[:5]) + result_rows("E3", "A1", "D2", [x + 0.2 for x in BASE[4::-1]]))
    w = ready("d2", results=rows, claims=cl, exps=ex)
    run(w, "lock")
    r = run(w, "verdicts")
    v = verdicts(w)
    ok(v["claims"]["C1"]["rows"] == 2 and v["claims"]["C1"]["verdict"] == "inconclusive"
       and "Over 2 datasets: 1 support" in r.out and "Holm-adjusted" in r.out and "2 test(s)" in r.out,
       "one claim over two datasets: both must support, and the family has two tests", r.out)
    p = sorted(x["p"] for x in v["results"])
    pa = sorted(x["p_adj"] for x in v["results"])
    ok(abs(pa[0] - min(1, 2 * p[0])) < 1e-12 and abs(pa[1] - max(min(1, 2 * p[0]), p[1])) < 1e-12, "Holm", (p, pa))
    set_spec(w, lambda s: s["claims"][0].update(combine=1))
    run(w, "lock", "--amend", "x")
    run(w, "verdicts")
    ok(verdicts(w)["claims"]["C1"]["verdict"] == "supports", "`combine` gives the count needed")
    set_spec(w, lambda s: s["claims"][0].update(aggregate="mean", combine=None))
    run(w, "lock", "--amend", "x")
    run(w, "verdicts")
    v = verdicts(w)
    ok(len(v["results"]) == 1 and v["results"][0]["data"] == "D1+D2" and v["results"][0]["n"] == 5
       and abs(v["results"][0]["diff"] - (1.18 + 0.2) / 2) < 1e-9, "aggregate: the per-seed mean over datasets",
       v["results"][0])
    datas = [{"id": f"D{i}", "name": f"d{i}", "test_n": ""} for i in range(1, 9)]
    rows = []
    rng = random.Random(0)
    for i in range(1, 9):
        b = 70 + i
        rows += result_rows("E3", "A2", f"D{i}", [b, b + 0.2, b - 0.2])
        rows += result_rows("E3", "A1", f"D{i}", [b + 1 + 0.1 * i, b + 1.2, b + 0.8])
    cl[0].update(data=";".join(f"D{i}" for i in range(1, 9)), unit="datasets")
    ex[0].update(data=cl[0]["data"], seeds="3")
    w = ready("d3", results=rows, claims=cl, exps=ex, data=datas)
    ok(spec(w)["claims"][0]["design"] == "datasets" and spec(w)["claims"][0]["test"] == "wilcoxon",
       "a datasets claim is drafted with the Wilcoxon test")
    run(w, "lock")
    r = run(w, "verdicts")
    c = verdicts(w)["results"][0]
    ok(c["n"] == 8 and abs(c["p"] - 2 / 256) < 1e-12 and c["wins"] == 8 and "ahead on 8 of 8" in r.out,
       "datasets as the unit: exact Wilcoxon over per-dataset means", c)
    # examples
    w = ready("d4", results=[dict(x, source=f"runs/{x['run']}/a1/metrics.json") for x in
                             result_rows("E3", "A2", "D1", [0.5]) + result_rows("E3", "A1", "D1", [0.6])],
              claims=[dict(cl[0], data="D1", unit="examples", effect="0.05",
                           rule="gain >= 0.05 with interval above 0 supports; below 0.05 against")],
              exps=[dict(ex[0], data="D1", seeds="1")])
    rng = random.Random(3)
    for arm, pr in (("A1", 0.75), ("A2", 0.55)):
        d = os.path.join(w, "runs", f"E3-{arm}-D1-s0", "a1")
        os.makedirs(d)
        wcsv(os.path.join(d, "predictions.csv"), ["id", "correct"],
             [{"id": i, "correct": int(random.Random(f"{arm}{i}").random() < pr)} for i in range(400)])
    set_spec(w, lambda s: s["claims"][0].update(per_example={"file": "predictions.csv", "id": "id",
                                                             "score": "correct"}, interval="bootstrap",
                                                supports="gain >= 0.05 and lo > 0", against_rule="hi < 0.05"))
    ok(spec(w)["claims"][0]["design"] == "examples", "an examples claim is drafted as such")
    run(w, "lock")
    r = run(w, "verdicts")
    c = verdicts(w)["results"][0]
    ok(r.returncode == 0 and c["n"] == 400 and c["verdict"] == "supports" and "McNemar's exact test" in r.out
       and sum(c["discordant"]) > 50, "examples as the unit: McNemar and a bootstrap over examples", r.out)
    # equivalence
    w = make("d5", results=result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", [x + 0.05 for x in BASE[::-1]]),
              claims=[{"id": "C1", "kind": "main", "claim": "no worse", "metric": "test/acc", "direction": "within",
                       "arm": "A1", "against": "A2", "data": "D1", "effect": "0.5", "unit": "seeds",
                       "rule": "90% interval within 0.5 supports; outside counts against", "if_fails": ""}],
              exps=[dict(ex[0], data="D1", seeds="10")])
    run(w, "init")
    s = spec(w)["claims"][0]
    ok(s["level"] == 0.9 and s["supports"] == "lo > -0.5 and hi < 0.5", "an equivalence claim is drafted as two "
       "one-sided tests", s)
    run(w, "lock")
    run(w, "verdicts")
    ok(verdicts(w)["claims"]["C1"]["verdict"] == "supports", "equivalence within the margin")


def t_rules():
    w = ready("r1")
    for bad, msg in (("__import__('os').system('x')", "only abs, min and max"), ("gain.real > 0", "not allowed"), ("gian > 0", "unknown name"),
                     ("gain >", "cannot read"), ("open('x')", "only abs, min and max"), ("gain > 'a'", "only numbers"),
                     ("", "empty")):
        set_spec(w, lambda s: s["claims"][1].update(supports=bad))
        r = run(w, "lock")
        ok(r.returncode != 0 and msg in r.out, f"a rule is refused: {msg}", r.out)
    set_spec(w, lambda s: s["claims"][1].update(supports="gain >= 0.5 and lo > 0", against_rule="gain > 1.0 and hi < 100"))
    run(w, "lock")
    r = run(w, "verdicts")
    ok("both parts of the rule hold at once" in r.out and verdicts(w)["claims"]["C1"]["verdict"] == "undetermined",
       "a contradictory rule gives no verdict", r.out)
    w = ready("r2")
    set_spec(w, lambda s: s.update(family=["C0", "C1"]))
    r = run(w, "lock")
    ok(r.returncode != 0 and "`family` is ['C0', 'C1']" in r.out, "the family is the plan's main claims", r.out)
    set_spec(w, lambda s: (s["claims"][1].update(arm="A2", against="A1", rule_text="other", level=0.6,
                                                 experiment="E2", data=["D1", "D2"], combine=1),
                           s.update(family=["C1"])))
    r = run(w, "lock")
    ok(all(x in r.out for x in ("arm is 'A2', claims.csv says 'A1'", "`rule_text` is not the rule in claims.csv",
                                "level is 0.6; the plan's rule says 95%", "the plan tests this claim in E3",
                                "the plan's claim is about ['D1']", "names no count of datasets")),
       "a spec that departs from the plan is warned", r.out)
    r = run(w, "verdicts")
    ok("analysis.json departs from the plan" in r.out and "(exploratory)" in r.out,
       "and its verdict is exploratory", r.out)
    w = ready("r2b")
    set_spec(w, lambda s: s["claims"][1].update(supports="n >= 0", against_rule="hi < 0.5 and n < 0"))
    r = run(w, "lock")
    ok(r.returncode != 0 and "does not use the estimate" in r.out, "a rule that ignores the result is refused", r.out)
    set_spec(w, lambda s: s["claims"][1].update(supports="gain > 0.5 or gain <= 0.5", against_rule="hi < 0.5"))
    r = run(w, "lock")
    ok(r.returncode != 0 and "holds even for the worst possible result" in r.out, "a rule that is always true", r.out)
    w = ready("r3")
    set_spec(w, lambda s: s["claims"].pop(0))
    r = run(w, "lock")
    ok(r.returncode != 0 and "claim C0 of the plan has no entry" in r.out, "every planned claim needs an entry", r.out)
    w = ready("r4")
    set_spec(w, lambda s: s["claims"][1].update(metric="test/f1"))
    r = run(w, "lock")
    ok(r.returncode != 0 and "metric 'test/f1' is not in results.csv" in r.out, "an unknown metric", r.out)
    open(os.path.join(w, "analysis", "analysis.json"), "w").write("{ no")
    r = run(w, "lock")
    ok(r.returncode != 0 and "not valid JSON" in r.out and "Traceback" not in r.out, "a broken spec file", r.out)


def t_tables_figures_check():
    w = ready("t1")
    run(w, "lock")
    r = run(w, "tables")
    ok("verdicts.json is absent or older" in r.out, "tables before verdicts say what is missing", r.out)
    run(w, "verdicts")
    r = run(w, "tables")
    md = open(os.path.join(w, "analysis", "tables.md"), encoding="utf-8").read()
    ok("| ours (A1) | 89.56 +/- 0.30 (n=10) |" in md and "| C1: A1 over A2 | +1.14 [" in md
       and "Nothing is bold" in md and "| C0: A2 - reported | +0.38 [" in md, "the tables", md)
    txt = open(os.path.join(w, "analysis", "tables.tex"), encoding="utf-8").read()
    ok(r"\toprule" in txt and r"89.56 $\pm$ 0.30 (n=10)" in txt, "LaTeX", txt)
    cells = list(csv.DictReader(open(os.path.join(w, "analysis", "cells.csv"), encoding="utf-8")))
    ok(any(c["row"] == "A1" and c["runs"].count(";") == 9 for c in cells), "cells.csv names the runs of each cell")
    r = subprocess.run(GS + ["stats", "figures", w], capture_output=True, text=True)
    if HAVE_MPL:
        ok(r.returncode == 0 and os.path.exists(os.path.join(w, "analysis", "fig_claims.pdf"))
           and os.path.exists(os.path.join(w, "analysis", "fig_runs_E3_test-acc.png")), "figures", r.stdout + r.stderr)
    else:  # no matplotlib: the figures are skipped, and the command says why
        ok(r.returncode != 0 and "need matplotlib" in r.stdout + r.stderr, "figures without matplotlib",
           r.stdout + r.stderr)
    r = run(w, "check")
    ok(r.returncode == 1 and "report.md is not written" in r.out and "does not mention C1" in r.out,
       "check on an unwritten report", r.out)
    rp = os.path.join(w, "analysis", "report.md")
    open(rp, "w", encoding="utf-8").write(
        "# R\n\n## Verdicts\nC0 supports (exploratory): 88.38 against 88.0, difference +0.38.\n"
        "C1 supports: ours 89.56 against 88.42, a gain of 1.14 points, about 1.3% relative; p = 0.0312.\n"
        "Run `researchrsi stats verdicts` at alpha 0.05, version 2.1 of nothing in `a 9.99 code span`.\n")
    r = run(w, "check")
    ok("do not contain: 1.3, 0.0312, 2.1." in r.out, "typed numbers are found; computed "
       "ones, thresholds and code spans are not", r.out)
    open(rp, "w", encoding="utf-8").write("# R\n\nC0 is exploratory. C1 is inconclusive.\n")
    ok("number(s) that no command" not in run(w, "check").out, "a clean report has no number warning")
    w2 = ready("t2", results=result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", [x + 0.2 for x in BASE[::-1]]))
    run(w2, "lock")
    run(w2, "verdicts")
    open(os.path.join(w2, "analysis", "report.md"), "w", encoding="utf-8").write(
        "# R\n\nC0 has no runs. C1 is supported: mixup is significantly better.\n")
    r = run(w2, "check")
    ok("report.md calls C1 supported; its verdict is counts against" in r.out and "never says \"exploratory\"" in r.out
       and "C0: no verdict could be reached" in r.out, "a report that overstates is flagged", r.out)
    rows = list(csv.DictReader(open(os.path.join(w, "results.csv"), encoding="utf-8")))
    rows[0]["value"] = "80.0"
    wcsv(os.path.join(w, "results.csv"), FIELDS, rows)
    r = run(w, "check")
    ok(r.returncode == 1 and "results.csv changed since the verdicts were computed" in r.out, "stale verdicts", r.out)
    set_spec(w, lambda s: s.update(decimals=3))
    ok("analysis.json changed since it was locked" in run(w, "check").out, "an unlocked change is a problem")


def t_compare_ingest():
    r = subprocess.run(GS + ["stats", "compare", "--a"] + [str(x) for x in GOOD[:5]] + ["--b"]
                       + [str(x) for x in BASE[:5]], capture_output=True, text=True)
    ok(r.returncode == 0 and "difference a - b: +1.18, 95% Welch" in r.stdout and "permutation test (exact) p = 0.0079"
       in r.stdout and "This is a look, not a verdict" in r.stdout, "compare", r.stdout + r.stderr)
    r = subprocess.run(GS + ["stats", "compare", "--a", "1", "2", "3", "--b", "1.5", "2.1", "3.4",
                        "--paired"], capture_output=True, text=True)
    ok("paired difference a - b: -0.33," in r.stdout and "pairing is by position" in r.stdout and "smallest two-sided permutation p value possible is 0.250"
       in r.stdout, "compare --paired, with the small-n warning", r.stdout)
    r = subprocess.run(GS + ["stats", "compare", "--a", "1", "--b", "2"], capture_output=True, text=True)
    ok("an arm with one run gives no interval" in r.stdout, "one run per arm", r.stdout + r.stderr)
    t = os.path.join(ROOT, "table.csv")
    wcsv(t, ["method", "dataset", "seed", "acc"],
         [{"method": m, "dataset": d, "seed": s, "acc": v} for m, base in (("ours", 81), ("base", 80))
          for d in ("x", "y") for s, v in enumerate([base + 0.1, base + 0.5, base - 0.2, "n/a"])])
    w = os.path.join(ROOT, "ing")
    r = subprocess.run(GS + ["stats", "ingest", t, w, "--arm", "method", "--value", "acc", "--data",
                        "dataset", "--seed", "seed", "--metric", "test/acc"], capture_output=True, text=True)
    ok(r.returncode == 0 and "12 value(s); ours 6, base 6; 4 row(s) without a number skipped" in r.stdout
       and "exploratory" in r.stdout, "ingest", r.stdout + r.stderr)
    r = run(w, "init")
    s = spec(w)
    ok(s["claims"][0]["arm"] == "ours" and s["claims"][0]["against"] == "base" and s["claims"][0]["data"] == ["x", "y"],
       "init without a plan drafts one question", s)
    set_spec(w, lambda s: s["claims"][0].update(supports="gain >= 0.5 and lo > 0", against_rule="hi < 0.5",
                                                rule_text="fixed after seeing the numbers"))
    run(w, "lock")
    r = run(w, "verdicts")
    ok(r.returncode == 0 and "there is no plan: the question was not fixed before the runs" in r.out
       and "(exploratory)" in r.out, "without a plan every verdict is exploratory", r.out)
    r = subprocess.run(GS + ["stats", "ingest", t, w, "--arm", "method", "--value", "acc"],
                       capture_output=True, text=True)
    ok(r.returncode != 0 and "exists" in r.stderr, "ingest does not replace a results.csv", r.stderr)
    r = subprocess.run(GS + ["stats", "ingest", t, os.path.join(ROOT, "ing2"), "--arm", "nope",
                        "--value", "acc"], capture_output=True, text=True)
    ok(r.returncode != 0 and "is not a column" in r.stderr, "an unknown column", r.stderr)
    e = os.path.join(ROOT, "nores")
    os.makedirs(e)
    r = run(e, "describe")
    ok(r.returncode != 0 and "results.csv not found" in r.out, "a folder without results", r.out)


def t_review_fixes():
    # more seeds than planned
    w = ready("x1", results=result_rows("E3", "A2", "D1", BASE + [88.3, 88.4]) + result_rows("E3", "A1", "D1", GOOD + [89.5, 89.6]))
    run(w, "lock")
    r = run(w, "verdicts")
    ok("A1 has 12 runs and the plan has 10" in r.out and "C1: supports (exploratory)" in r.out,
       "seeds beyond the plan make the verdict exploratory", r.out)
    # no spread
    w = ready("x2", results=result_rows("E3", "A2", "D1", [88.0] * 10) + result_rows("E3", "A1", "D1", [88.5] * 10))
    run(w, "lock")
    r = run(w, "verdicts")
    ok(verdicts(w)["claims"]["C1"]["verdict"] == "undetermined" and "no spread" in r.out,
       "identical runs give no interval and no verdict", r.out)
    # verdicts.json edited by hand
    w = ready("x3", results=result_rows("E3", "A2", "D1", BASE) + result_rows("E3", "A1", "D1", [x + 0.2 for x in BASE[::-1]])
              + result_rows("E2", "A2", "D1", BASE[:5]))
    run(w, "lock")
    run(w, "verdicts")
    v = verdicts(w)
    v["claims"]["C1"]["verdict"] = "supports"
    json.dump(v, open(os.path.join(w, "analysis", "verdicts.json"), "w"))
    open(os.path.join(w, "analysis", "report.md"), "w").write("# R\nC0 and C1 are fine, exploratory.\n")
    r = run(w, "check")
    ok(r.returncode == 1 and "verdicts.json says C1 is supports" in r.out, "an edited verdicts.json is caught", r.out)
    # results.csv against the run records
    w = ready("x4")
    rows = list(csv.DictReader(open(os.path.join(w, "results.csv"), encoding="utf-8")))
    for x in rows:
        d = os.path.join(w, "runs", x["run"], "a1")
        os.makedirs(d, exist_ok=True)
        json.dump({"state": "done", "metrics": {"test/acc": {"value": float(x["value"])}}},
                  open(os.path.join(d, "run.json"), "w"))
    run(w, "lock")
    run(w, "verdicts")
    open(os.path.join(w, "analysis", "report.md"), "w").write("# R\nC0 and C1, exploratory.\n")
    ok("results.csv says" not in run(w, "check").out, "results that match the records pass")
    rows[-1]["value"] = "95.0"
    wcsv(os.path.join(w, "results.csv"), FIELDS, rows)
    r = run(w, "check")
    ok(r.returncode == 1 and "results.csv says E3-A1-D1-s9 test/acc = 95.0; the run record says 89.6" in r.out,
       "a value edited in results.csv is caught", r.out)
    wcsv(os.path.join(w, "results.csv"), FIELDS, rows[:-1])
    r = run(w, "check")
    ok(r.returncode == 1 and "finished with metrics and is not in results.csv" in r.out,
       "a run dropped from results.csv is caught", r.out)
    # family of two tests: adjusted intervals, and a rule that ignores the correction
    cl = [{"id": "C1", "kind": "main", "claim": "both", "metric": "test/acc", "direction": "higher", "arm": "A1",
           "against": "A2", "data": "D1;D2", "effect": "0.5", "unit": "seeds",
           "rule": "gain >= 0.5 with the 95% interval above 0 supports; below 0.5 against", "if_fails": ""}]
    ex = [{"id": "E3", "kind": "main", "claims": "C1", "arms": "A1;A2", "data": "D1;D2", "seeds": "5",
           "priority": "must", "after": ""}]
    rows = []
    for d in ("D1", "D2"):
        rows += result_rows("E3", "A2", d, BASE[:5]) + result_rows("E3", "A1", d, GOOD[:5])
    w = ready("x5", results=rows, claims=cl, exps=ex)
    r = run(w, "lock")
    ok("the family has 2 tests and this rule uses none of p_adj, lo_adj, hi_adj" in r.out,
       "a family rule on an uncorrected interval is warned", r.out)
    set_spec(w, lambda s: s["claims"][0].update(supports="gain >= 0.5 and lo_adj > 0"))
    run(w, "lock", "--amend", "x")
    r = run(w, "verdicts")
    c = verdicts(w)["results"][0]
    ok(c["lo_adj"] < c["lo"] and c["hi_adj"] > c["hi"] and "adjusted for the family's 2 tests" in r.out,
       "the adjusted interval is wider and printed", c)
    # paired with imputation: a failed run is paired by its own seed index
    rows = result_rows("E3", "A2", "D1", BASE[:4] + [None]) + result_rows("E3", "A1", "D1", [None] + GOOD[1:5])
    w = ready("x6", results=rows, exps=[dict(ex[0], data="D1")], claims=[dict(cl[0], data="D1")])
    set_spec(w, lambda s: s["claims"][0].update(design="paired", test="paired-t",
                                                failures={"policy": "impute", "value": 10.0}))
    run(w, "lock")
    r = run(w, "verdicts")
    c = verdicts(w)["results"][0]
    ok(c["n"] == 5 and "a value plan.md does not contain" in r.out, "imputed failures keep their seed index", c)
    # no dataset ids
    w = make("x7", results=result_rows("E3", "A2", "", BASE) + result_rows("E3", "A1", "", GOOD),
             claims=[dict(cl[0], data="")], exps=[dict(ex[0], data="", seeds="10")])
    run(w, "init")
    ok(spec(w)["claims"][0]["data"] == [""], "results without dataset ids draft data [\"\"]", spec(w)["claims"][0])
    wcsv(os.path.join(w, "results.csv"), ["run", "value"], [{"run": "a", "value": "1"}])
    r = run(w, "describe")
    ok(r.returncode != 0 and "has no column arm, metric" in r.out and "Traceback" not in r.out,
       "a results file without the needed columns", r.out)


SCENARIOS = [t_init_lock, t_verdicts, t_flags, t_designs, t_rules, t_tables_figures_check, t_compare_ingest, t_review_fixes]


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
            except Exception as e:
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


# ---------------------------------------------------------------- compare.json (the evidence `gs promote` reads)

sys.path.insert(0, PLUGIN)
from gs import state as gs_state  # noqa: E402


class CompareRuns(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gs-compare-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_dir(self, name, metrics, attempt=None, record=None):
        d = os.path.join(self.tmp, "runs", name, *([attempt] if attempt else []))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "metrics.json"), "w") as f:
            json.dump(metrics, f)
        if record is not None:
            with open(os.path.join(d, "run.json"), "w") as f:
                json.dump(record, f)
        return os.path.relpath(os.path.join(self.tmp, "runs", name), self.tmp)

    def gs(self, *args):
        r = subprocess.run(GS + ["stats", "compare"] + list(args), cwd=self.tmp, capture_output=True, text=True)
        r.out = r.stdout + r.stderr
        return r

    def load(self, name="cmp.json"):
        with open(os.path.join(self.tmp, name)) as f:
            return json.load(f)

    def test_groups_of_runs(self):
        base = [self.run_dir(f"b{i}", {"test/acc": v}) for i, v in enumerate(BASE[:4])]
        cand = [self.run_dir(f"c{i}", {"test/acc": v}) for i, v in enumerate(GOOD[:4])]
        r = self.gs("--baseline", *base, "--candidate", *cand, "--metric", "test/acc", "--out", "cmp.json",
                    "--root", self.tmp)
        self.assertEqual(r.returncode, 0, r.out)
        c = self.load()
        self.assertEqual(set(c) >= {"metric", "baseline_runs", "candidate_runs", "gain", "ci", "higher_is_better"},
                         True)
        self.assertAlmostEqual(c["gain"], sum(GOOD[:4]) / 4 - sum(BASE[:4]) / 4)
        self.assertTrue(c["ci"][0] <= c["gain"] <= c["ci"][1])
        self.assertTrue(c["higher_is_better"] and c["strictly_superior"])
        self.assertEqual(c["baseline_runs"], base)
        # promote's own reader accepts it and recomputes the same gain from the runs' metrics.json
        cfg = {"root": self.tmp}
        self.assertEqual(gs_state.read_compare(cfg, "cmp.json")["gain"], c["gain"])
        c["gain"] += 0.5
        with open(os.path.join(self.tmp, "cmp.json"), "w") as f:
            json.dump(c, f)
        with self.assertRaises(gs_state.StateError):
            gs_state.read_compare(cfg, "cmp.json")

    def test_two_runs_and_attempt_folders(self):
        b = self.run_dir("E1-A2-D1-s0", {"test/err": 0.30}, "a1", {"state": "done"})
        self.run_dir("E1-A2-D1-s0", {"test/err": 0.10}, "a2", {"state": "done", "void": True})
        c = self.run_dir("E1-A1-D1-s0", {"metrics": {"test/err": 0.20}}, "a1", {"state": "done"})
        r = self.gs("--runs", b, c, "--metric", "test/err", "--lower-is-better", "--out", "cmp.json", "--root",
                    self.tmp)
        self.assertEqual(r.returncode, 0, r.out)
        x = self.load()
        self.assertAlmostEqual(x["gain"], 0.10)              # lower is better: 0.30 -> 0.20 is a gain of 0.10
        self.assertEqual(x["ci"], [x["gain"], x["gain"]])    # one run a side: no interval, and it says so
        self.assertIn("none", x["ci_method"])
        self.assertFalse(x["higher_is_better"])
        self.assertEqual(x["baseline_runs"], ["runs/E1-A2-D1-s0/a1"])   # the void attempt a2 is skipped
        self.assertEqual(gs_state.read_compare({"root": self.tmp}, "cmp.json")["gain"], x["gain"])

    def test_refusals(self):
        b = self.run_dir("b", {"test": {"acc": 1.0}})
        c = self.run_dir("c", {"test/acc": 2.0})
        r = self.gs("--runs", b, c, "--metric", "test/acc", "--out", "cmp.json")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("nested", r.out)
        r = self.gs("--runs", c, c, "--metric", "test/acc", "--out", "cmp.json")
        self.assertIn("both sides", r.out)
        r = self.gs("--runs", b, c, "--out", "cmp.json")
        self.assertIn("--metric and --out", r.out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "cmp.json")))


if __name__ == "__main__":
    main()
