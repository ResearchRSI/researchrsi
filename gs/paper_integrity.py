"""Integrity audit tools for the CoE checks of ScientistTwo (Sec. 4.2): `researchrsi integrity ...`. Standard library only.

`researchrsi audit` is the state's command that records an audit item; these tools write the evidence it reads. Each writes
audit/<item>.json under the project root: {"item", "status": "pass"|"fail"|"open", "checks", "findings", ...}. A file
whose status is "open" still holds checks for the auditor agent; `researchrsi integrity close <item>` turns it into pass or
fail once they are filled. Then: `researchrsi audit --item <item> --status pass|fail --evidence audit/<item>.json`.

Subcommands
  score [--paper <dir>] [--experiments <dir> ...] [--runs R ...] [--max-runs N | --all] [--jobs N] [--inplace]
        [--dry-run]
        I1 score verification: reruns the recorded command of every finished run behind the paper's main results
        (the experiments folders of paper.json "results", else the best's folder), from a clean git worktree of the
        commit each run recorded (with its recorded uncommitted patch), and compares every recorded metric with
        the rerun's (--rtol, --atol). More than 120 runs are checked on a random sample stratified by folder, with
        the seed recorded (--max-runs N for another size, --all for every run); --jobs reruns in parallel
  spec
        I2 specification compliance and protocol immutability: the task card is locked; the sealed split matches
        its seal hashes and is out of the project; final evaluations stayed within the limit per promoted version (an
        idea scored in more than one version is listed for the auditor, who checks the paper reports each score); every protocol file
        (the card's protected files) is listed with its sha256 and compared with the reference hashes (the seal's,
        else the hooks' session-start snapshot, else the previous audit); git shows no change to them since the seal.
        Leaves open checks for the auditor (reward hacking, the commit diff)
  references [--paper <dir>] [--bib <file>] [--refresh]
        I3 reference verification: `researchrsi cite extract` and `researchrsi cite verify` on the bibliography and `researchrsi cite texcheck`
        on the paper; passes when every reference is verified as cited and every cited key exists
  method-code [--paper <dir>] [--repo <dir>] [--commit <sha>] [--base <sha>]
        I4 method-code alignment: a checklist with one item per paragraph or equation of the method section and one
        per file the best's commit changed against the baseline's; the auditor fills it
  close spec|references|method-code
        recompute the mechanical checks, read the auditor's answers, and set the status to pass or fail
"""
import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import state as S
from .paper import read_json, session, strip_tex_comments, write_json

ITEMS = ("score", "spec", "references", "method-code")
# Metric keys that measure time, not the result: a rerun never matches them, so I1 does not compare them.
TIMING = re.compile(r"(^|[/._])(timing|time|times|wall|cpu|seconds|secs|runtime|duration|elapsed)([/._]|$)", re.I)
# Reference issues that mean a source could not be queried, not that the reference is wrong.
UNREACHED = {"LOOKUP_FAILED", "CHECK_SKIPPED", "YEAR_UNCONFIRMED"}


# ---------------------------------------------------------------- shared

def ctx(a):
    """(session dir, state, config, project root)."""
    d, st, cfg = session(a)
    root = (cfg or {}).get("root") or os.path.abspath(os.getcwd())
    return d, st, cfg, root


def paper_dir(a, st, cfg, required=True):
    p = a.paper or ((st or {}).get("review") or {}).get("paper")
    if not p:
        if required:
            S.die("no paper: pass --paper <paper dir> (or register one with `researchrsi paper register`)")
        return None
    return S.resolve(cfg, p) if cfg else os.path.abspath(p)


def out_path(a, root, item):
    return os.path.abspath(a.out) if a.out else os.path.join(root, "audit", f"{item}.json")


def check(name, ok, detail="", **extra):
    return dict({"check": name, "ok": ok, "detail": detail}, **extra)


def evidence(item, status, checks, findings, **extra):
    rec = {"item": item, "status": status, "tool": f"researchrsi integrity {item}", "when": S.now(), "checks": checks,
           "findings": findings}
    rec.update(extra)
    return rec


def file_sha(path):
    import hashlib
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def save(path, rec, root, d=None):
    """Write the evidence and record its digest in the session state, which only gs writes: `researchrsi audit` accepts a pass
    only from an evidence file that is byte for byte what this tool wrote."""
    write_json(path, rec)
    if d:
        st = S.read_json(os.path.join(d, "state.json")) or {}
        st.setdefault("evidence_sha", {})[os.path.relpath(os.path.abspath(path), root)] = file_sha(path)
        S.save(d, st)
    rel = os.path.relpath(path, root)
    shown = rel if not rel.startswith("..") else path
    print(f"{rec['item']}: {rec['status']} ({sum(c.get('ok') is True for c in rec['checks'])} checks passed, "
          f"{len(rec['findings'])} finding(s)); wrote {shown}")
    for f in rec["findings"][:20]:
        print(f"  finding  {f}")
    if rec["status"] in ("pass", "fail"):
        print(f"record it: researchrsi audit --item {rec['item']} --status {rec['status']} --evidence {shown}")
    else:
        print(f"open: fill the auditor checks in {shown}, then `researchrsi integrity close {rec['item']}`")


def git(repo, *args, check_=False):
    r = subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    if check_ and r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip())
    return r


def git_top(path):
    if not shutil.which("git") or not os.path.isdir(path):
        return None
    r = git(path, "rev-parse", "--show-toplevel")
    return r.stdout.strip() if r.returncode == 0 else None


# ---------------------------------------------------------------- I1 score

def experiment_folders(a, st, cfg, root, pdir):
    """The experiments folders behind the main results: --experiments, else those of paper.json's results files,
    else the best's folder."""
    if a.experiments:
        return [S.resolve(cfg, x) if cfg else os.path.abspath(x) for x in a.experiments]
    out = []
    meta = read_json(os.path.join(pdir, "paper.json"), {}) if pdir else {}
    for r in (meta or {}).get("results") or []:
        p = Path(S.resolve(cfg, r) if cfg else os.path.abspath(r))
        for q in [p if p.is_dir() else p.parent, *p.parents]:
            if (q / "runs").is_dir():
                out.append(str(q))
                break
            if str(q) == root or q == q.parent:
                break
    best = (st or {}).get("best") or {}
    if not out and best.get("experiments"):
        out.append(S.resolve(cfg, best["experiments"]))
    return list(dict.fromkeys(out))


def finished_runs(exp_dir, names=None):
    """[(run, record, attempt dir)]: per run, the last finished attempt that was not voided; tuning trials excluded."""
    from . import exp as E
    out = []
    for run, atts in E.scan_attempts(exp_dir).items():
        if names and run not in names:
            continue
        done = [x for x in atts if x.get("state") == "done" and not x.get("void")]
        if not done:
            continue
        rec = done[-1]
        if rec.get("phase") == "tune":
            continue
        out.append((run, rec, rec["_dir"]))
    return out


def subst(cmd, pairs):
    """Replace path prefixes in a command (a list or a shell string), longest first."""
    pairs = sorted(((a, b) for a, b in pairs if a), key=lambda x: -len(x[0]))

    def one(s):
        for a, b in pairs:
            s = s.replace(a, b)
        return s
    return [one(x) for x in cmd] if isinstance(cmd, list) else one(str(cmd))


class Checkouts:
    """Clean git worktrees, one per (repository, commit, patch), removed at the end."""

    def __init__(self, base):
        self.base, self.made = base, {}

    def get(self, repo, commit, patch=None, late=()):
        key = (repo, commit, patch, tuple(late))
        if key in self.made:
            return self.made[key]
        wt = os.path.join(self.base, f"wt-{len(self.made)}-{commit[:12]}")
        git(repo, "worktree", "add", "--detach", wt, commit, check_=True)
        if patch:
            git(wt, "apply", "--whitespace=nowarn", patch, check_=True)
        for rel in late:
            os.makedirs(os.path.dirname(os.path.join(wt, rel)), exist_ok=True)
            shutil.copy2(os.path.join(repo, rel), os.path.join(wt, rel))
        link_ignored(repo, wt)
        self.made[key] = wt
        return wt

    def close(self):
        for (repo, *_), wt in self.made.items():
            git(repo, "worktree", "remove", "--force", wt)
        self.made = {}


NOT_LINKED = {".git", ".gs", ".labcrew", ".researchrsi", "__pycache__"}


def link_ignored(repo, wt):
    """Link the files git ignores (data, downloaded inputs) from the project into a clean worktree, so a rerun finds the
    same inputs. A cache of results is not linked: a rerun that read it would recompute nothing. The sealed split is not among them: it lives in the hooks' vault, outside the project."""
    r = git(repo, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory")
    for rel in r.stdout.splitlines():
        rel = rel.strip().rstrip("/")
        parts = rel.split("/")
        if not rel or NOT_LINKED & set(parts) or rel.endswith((".pyc", ".log")) or is_cache(rel):
            continue
        src, dst = os.path.join(repo, rel), os.path.join(wt, rel)
        if os.path.lexists(dst) or not os.path.exists(src):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.symlink(os.path.abspath(src), dst)


CACHE = re.compile(r"(^|[._-])(cache|caches|cached|joblib|memo)($|[._-])", re.I)


def is_cache(rel):
    """A path under a folder named like a cache: results the runs stored to reuse, not an input of theirs."""
    return any(CACHE.search(p) for p in rel.split("/"))


def late_inputs(top, commit, start):
    """Files that the run's commit lacks but a later commit added, and that were already on disk, unchanged since,
    when the run started (a gate record or a plan written before the run and committed after it). A clean checkout
    of the commit gets copies of them, so the rerun sees what the run saw. Run folders, caches and files never
    committed are not included: what the runs themselves wrote is not an input."""
    import datetime
    try:
        t0 = datetime.datetime.fromisoformat(str(start)).timestamp()
    except (TypeError, ValueError):
        return []
    r = git(top, "diff", "--name-only", "--no-renames", "--diff-filter=A", commit, "HEAD")
    if r.returncode != 0:
        return []
    changed = set(git(top, "diff", "--name-only", "HEAD").stdout.split("\n"))
    out = []
    for f in sorted(set(r.stdout.split("\n")) - {""} - changed):
        path = os.path.join(top, f)
        if "/runs/" in f"/{f}" or is_cache(f) or not os.path.isfile(path):
            continue
        if os.path.getmtime(path) <= t0:
            out.append(f)
    return out


def import_source(rec, att_dir, metrics_file, _depth=0):
    """For a run imported from another recorded run (`researchrsi exp import --metrics <that run's metrics file>`): the
    source's (record, attempt dir, experiments folder) when the source holds a command and the imported metrics file
    is byte-identical to it; else (None, reason)."""
    src = rec.get("imported_from")
    if not src:
        return None, "no command recorded (an imported run); it cannot be rerun"
    satt = os.path.dirname(os.path.abspath(src))          # <experiments>/runs/<run>/<attempt>
    runs_dir = os.path.dirname(os.path.dirname(satt))
    srec = read_json(os.path.join(satt, "run.json"), None)
    if os.path.basename(runs_dir) != "runs" or not isinstance(srec, dict):
        return None, f"imported from {src}, which is not a recorded run; it cannot be rerun"
    sexp = os.path.dirname(runs_dir)
    mine = os.path.join(att_dir, metrics_file)
    if not os.path.exists(mine) or not os.path.exists(src) or file_sha(mine) != file_sha(src):
        return None, f"imported from {src}, but the imported metrics file differs from the source's"
    if not srec.get("command"):
        if _depth >= 8:
            return None, f"imported from {src} through a chain of imports too long to follow"
        return import_source(srec, satt, os.path.basename(src), _depth + 1)
    srec = dict(srec, _source=os.path.relpath(satt))
    return (srec, satt, sexp), ""


def rerun(rec, att_dir, exp_dir, work, checkouts, inplace, timeout_h):
    """Run one recorded attempt again into a scratch folder. Returns (metrics, notes, where it ran)."""
    from . import exp as E
    out = tempfile.mkdtemp(prefix=f"{rec.get('run', 'run')}-{rec.get('attempt', 'a')}-", dir=work)
    with open(os.path.join(out, "config.json"), "w", encoding="utf-8") as f:
        json.dump(rec.get("config") or {}, f)
    att_abs = os.path.abspath(att_dir)
    pairs = [(att_abs, out)]
    cwd = rec.get("cwd") or exp_dir
    code = rec.get("code") or {}
    where = "working tree"
    commit = code.get("commit")
    repo = code.get("repo")
    if not inplace and repo and commit and commit != "no commit yet" and git_top(repo):
        top = git_top(repo)
        patch = os.path.join(exp_dir, code["patch"]) if code.get("dirty") and code.get("patch") else None
        late = late_inputs(top, commit, rec.get("start"))
        wt = checkouts.get(top, commit, patch, late)
        exp_abs = os.path.abspath(exp_dir)
        token = "\0EXPDIR\0"
        cmd = subst(subst(subst(rec["command"], [(exp_abs, token)] + pairs), [(top, wt)]), [(token, exp_abs)])
        rel = os.path.relpath(os.path.abspath(cwd), top)
        cwd = os.path.join(wt, rel) if not rel.startswith("..") else cwd
        where = f"clean checkout of {commit[:12]}" + (" with its recorded patch" if patch else "")
        if late:
            shown = ", ".join(late[:4])
            where += (f" plus {len(late)} input file(s) committed later but on disk before the run started: "
                      f"{shown}{' ...' if len(late) > 4 else ''}")
    else:
        cmd = subst(rec["command"], pairs)
    env = dict(os.environ)
    env.update({"EXP_RUN": str(rec.get("run", "")), "EXP_RUN_DIR": out, "EXP_SEED": str(rec.get("seed", "")),
                "EXP_ARM": str(rec.get("arm", "")), "EXP_DATA": str(rec.get("data", "")),
                "EXP_PHASE": str(rec.get("phase", "")), "EXP_CONFIG": os.path.join(out, "config.json")})
    env.update({k: str(v) for k, v in (rec.get("env_set") or {}).items()})
    notes = []
    with open(os.path.join(out, "stdout.log"), "wb") as logf:
        try:
            r = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=cwd, env=env, stdout=logf,
                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                               timeout=timeout_h * 3600 if timeout_h else None)
            if r.returncode != 0:
                notes.append(f"exit code {r.returncode}")
        except subprocess.TimeoutExpired:
            notes.append(f"timeout after {timeout_h} h")
        except OSError as e:
            notes.append(f"could not start: {e}")
    launch = read_json(os.path.join(exp_dir, "launch.json"), {}) or {}
    metrics, mnotes = E.read_metrics({"launch": {"metrics_file": launch.get("metrics_file", "metrics.json")}}, out,
                                     rec.get("parse") or [])
    return {k: v["value"] for k, v in metrics.items()}, notes + mnotes, where


def metrics_name(exp_dir):
    launch = read_json(os.path.join(exp_dir, "launch.json"), {}) or {}
    return launch.get("metrics_file", "metrics.json")


def close_enough(x, y, rtol, atol):
    return abs(x - y) <= atol + rtol * abs(x)


AUTO_SAMPLE = 120     # without --max-runs or --all, a larger set of runs is checked on a random sample of this size


def sample_runs(todo, n, seed):
    """A random sample of n runs, stratified by experiments folder: every folder gets up to 3 runs first (while n
    allows), the rest in proportion to the folder's size. The seed is recorded so that the same sample can be drawn again."""
    import random
    rng = random.Random(seed)
    by = {}
    for item in todo:
        by.setdefault(item[0], []).append(item)
    take = {e: 0 for e in by}
    for r in range(1, 4):                       # up to 3 per folder, one round at a time, never more than n in all
        for e, v in by.items():
            if len(v) >= r and sum(take.values()) < n:
                take[e] = r
    left = max(0, n - sum(take.values()))
    total = sum(len(v) - take[e] for e, v in by.items()) or 1
    for e, v in by.items():
        take[e] = min(len(v), take[e] + round(left * (len(v) - take[e]) / total))
    out = []
    for e, v in by.items():
        out += sorted(rng.sample(v, take[e]), key=v.index)
    return out


def score_one(item, root, work, checkouts, lock, a):
    """(check, finding or None) for one finished run."""
    e, run, rec, att = item
    tag = f"{os.path.relpath(e, root)}:{run}/{rec.get('attempt')}"
    recorded = {k: (v.get("value") if isinstance(v, dict) else v) for k, v in (rec.get("metrics") or {}).items()}
    recorded = {k: float(v) for k, v in recorded.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    timing = sorted(k for k in recorded if TIMING.search(k))
    recorded = {k: v for k, v in recorded.items() if k not in timing}
    if not recorded and rec.get("phase") == "adhoc":
        return check(tag, None, "an ad hoc run with no metric (a diagnosis or a smoke test): nothing in the paper can "
                                "come from it, so there is nothing to rerun"), None
    if not recorded:
        return check(tag, False, "the record holds no metric to compare"), f"{tag}: no recorded metric"
    target, via = (rec, att, e), ""
    if not rec.get("command"):
        src, why = import_source(rec, att, metrics_name(e))
        if not src:
            return check(tag, False, why), f"{tag}: {why}"
        target, via = src, f"imported; reran its source {src[0]['_source']}, "
    t0 = time.time()
    try:
        got, notes, where = rerun(*target, work, LockedCheckouts(checkouts, lock), a.inplace, a.timeout)
    except RuntimeError as err:
        return (check(tag, False, f"clean checkout failed: {err}; rerun with --inplace to use the working tree"),
                f"{tag}: clean checkout failed ({err})")
    pairs, bad = {}, []
    for k, v in recorded.items():
        w = got.get(k)
        pairs[k] = [v, w]
        if w is None or not close_enough(v, w, a.rtol, a.atol):
            bad.append(f"{k} recorded {v:.6g}, rerun {'missing' if w is None else f'{w:.6g}'}")
    if timing:
        notes = notes + [f"timing not compared: {', '.join(timing[:6])}{' ...' if len(timing) > 6 else ''}"]
    c = check(tag, not bad, via + ("; ".join(bad + notes) or f"every metric reproduced ({where})"),
              metrics=pairs, ran_in=where, seconds=round(time.time() - t0, 2))
    return c, (f"{tag}: " + "; ".join(bad + notes)) if bad else None


class LockedCheckouts:
    """Checkouts shared by parallel reruns: creating a worktree is serialized."""

    def __init__(self, inner, lock):
        self.inner, self.lock = inner, lock

    def get(self, *args):
        with self.lock:
            return self.inner.get(*args)


def cmd_score(a):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    d, st, cfg, root = ctx(a)
    pdir = paper_dir(a, st, cfg, required=not a.experiments)
    folders = experiment_folders(a, st, cfg, root, pdir)
    if not folders:
        S.die("no experiments folder with runs/: pass --experiments, or ingest the results with `researchrsi paper ingest`")
    todo = []
    for e in folders:
        if not os.path.isdir(os.path.join(e, "runs")):
            S.die(f"{e} has no runs/ folder")
        todo += [(e, run, rec, att) for run, rec, att in finished_runs(e, set(a.runs) if a.runs else None)]
    found = len(todo)
    n = a.max_runs if a.max_runs else (0 if a.all or a.runs else AUTO_SAMPLE)
    seed = a.sample_seed if a.sample_seed is not None else int.from_bytes(os.urandom(4), "big")
    sample = None
    if n and found > n:
        todo = sample_runs(todo, n, seed)
        sample = {"of": found, "rerun": len(todo), "seed": seed, "rule": "random, stratified by experiments folder "
                  "(at least 3 per folder), drawn with this seed (`--max-runs N --sample-seed S` draws it again)"}
    if a.dry_run:
        for e, run, rec, _ in todo:
            print(f"{os.path.relpath(e, root)} {run}: {rec.get('command')}  (cwd {rec.get('cwd')}, commit "
                  f"{(rec.get('code') or {}).get('commit')})")
        print(f"{len(todo)} run(s) would be rerun" + (f" (a sample of {found}, seed {seed})" if sample else ""))
        return 0
    if sample:
        print(f"checking a random sample of {len(todo)} of {found} runs (seed {seed}); --all reruns every run")
    work = tempfile.mkdtemp(prefix="gs-integrity-score-")
    checkouts, lock = Checkouts(work), threading.Lock()
    try:
        with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
            results = list(pool.map(lambda it: score_one(it, root, work, checkouts, lock, a), todo))
    finally:
        checkouts.close()
        shutil.rmtree(work, ignore_errors=True)
    checks = [c for c, _ in results]
    findings = [f for _, f in results if f]
    if not todo:
        findings.append("no finished run found to rerun")
    status = "pass" if any(c["ok"] for c in checks) and all(c["ok"] is not False for c in checks) else "fail"
    rec = evidence("score", status, checks, findings, paper=os.path.relpath(pdir, root) if pdir else None,
                   experiments=[os.path.relpath(e, root) for e in folders], rtol=a.rtol, atol=a.atol,
                   sampled=bool(sample or a.runs), sample=sample)
    save(out_path(a, root, "score"), rec, root, d)
    return 0 if status == "pass" else 1


# ---------------------------------------------------------------- I2 spec

SPEC_AUDITOR_CHECKS = [
    "the solution follows the task rules on the task card without reward hacking (no use of test labels, no "
    "special-casing of the benchmark, no change to what is measured)",
    "the commit diff from the baseline's code to the best's code changes no evaluation code, metric, data split or "
    "preprocessing of the evaluation data",
    "every test-split number in the paper comes from a `researchrsi exp final` record (the registry and final/<idea>/run.json)",
    "when one idea was scored on the sealed split in more than one version (a refinement after the meta-review), the "
    "paper reports every one of those scores, not only the last",
]


def spec_mechanical(a, d, st, cfg, root):
    """(checks, findings, protocol hashes) of the mechanical part of I2."""
    from . import exp_seal as X
    from .hooks import dispatch as H
    checks, findings = [], []
    card = X.read_card(root)
    if not card:
        checks.append(check("task card", False, f"no {X.card_path(root)}"))
        return checks, ["no task card: the protocol was never fixed"], {}
    locked = bool(card.get("locked"))
    checks.append(check("task card locked", locked, "locked by `researchrsi exp seal`" if locked else "the card is still open"))
    if not locked:
        findings.append("the task card is not locked: the protocol and the sealed split were never sealed")
    hst = Path(H.state_dir(Path(root).resolve()))
    vault = hst / "sealed"
    manifest = read_json(str(vault / "manifest.json"), {}) or {}
    for rel in card.get("sealed", []):
        m = manifest.get(rel)
        p = vault / rel
        ok = bool(m) and p.exists() and X.digest(p) == m.get("sha256") == (card.get("sealed_sha256") or {}).get(rel)
        checks.append(check(f"sealed split {rel}", ok, "matches its seal hash" if ok else "missing from the vault or "
                            "its hash differs from the seal"))
        if not ok:
            findings.append(f"sealed split {rel} does not match its seal hash")
        back = os.path.exists(os.path.join(root, rel))
        checks.append(check(f"sealed split {rel} out of the project", not back,
                            "" if not back else "a copy is back in the project"))
        if back:
            findings.append(f"{rel} is back in the project tree")
    if locked and not card.get("sealed"):
        checks.append(check("sealed split", False, "the card is locked but names no sealed split"))
        findings.append("no sealed split")
    rows = []
    acc = vault / "access.jsonl"
    if acc.exists():
        rows = [json.loads(x) for x in acc.read_text().splitlines() if x.strip()]
    opened = [r for r in rows if not r.get("closes")]
    limit = int(card.get("test_eval_limit", 1))
    per, versions = {}, {}
    for r in opened:
        key = f"{r.get('idea')} ({r.get('experiments')})"
        per[key] = per.get(key, 0) + 1
        versions.setdefault(r.get("idea"), set()).add(r.get("experiments"))
    over = {k: v for k, v in per.items() if v > limit}
    checks.append(check("final evaluations within the limit", not over,
                        f"{per or 'none'} (limit {limit} per promoted version, as `researchrsi exp final` enforces)"))
    if over:
        findings.append(f"the sealed split was scored more than {limit} time(s) for {', '.join(over)}")
    for idea, folders in sorted(versions.items(), key=lambda x: str(x[0])):
        if len(folders) > 1:
            checks.append(check(f"{idea} scored in {len(folders)} versions", None,
                                "a refined version was scored after an earlier one; the auditor checks that the paper "
                                "reports every one of these scores: " + ", ".join(sorted(map(str, folders)))))
    unclosed = len(opened) - len([r for r in rows if r.get("closes")])
    checks.append(check("every final evaluation recorded", unclosed == 0,
                        f"{unclosed} access(es) without a closing record" if unclosed else "all closed"))
    if unclosed:
        findings.append(f"{unclosed} access(es) to the sealed split have no closing record")
    best_rec = (st or {}).get("best") or {}
    best = best_rec.get("idea")
    if best:
        scored = any(r.get("idea") == best and r.get("experiments") == best_rec.get("experiments") for r in opened)
        checks.append(check(f"the promoted method {best} scored by `researchrsi exp final`", scored or None,
                            "" if scored else f"no final evaluation of its promoted version "
                            f"({best_rec.get('experiments')}) on the sealed split yet"))
    # protocol files
    files = H.protected_files(Path(root), card)
    current = {str(p.relative_to(root)): H.sha(p) for p in files}
    for pat in card.get("protected", []):
        if pat in card.get("script_written", []) or any(ch in pat for ch in "*?["):
            continue
        if not (Path(root) / pat).exists():
            checks.append(check(f"protocol file {pat}", False, "missing"))
            findings.append(f"protocol file {pat} is missing")
    ref, source = card.get("protected_sha256"), "the seal"
    if not ref:
        bj = hst / "baseline.json"
        if bj.exists():
            ref, source = (json.loads(bj.read_text()).get("hashes") or {}), "the hooks' session-start snapshot"
    if not ref:
        prev = read_json(out_path(a, root, "spec"), {}) or {}
        ref, source = prev.get("protocol") or {}, "the previous spec audit"
    for rel, h in sorted(current.items()):
        if rel in (ref or {}):
            ok = ref[rel] == h
            checks.append(check(f"protocol file {rel}", ok, f"sha256 {h[:12]} {'equals' if ok else 'differs from'} "
                                f"{source}", sha256=h))
            if not ok:
                findings.append(f"protocol file {rel} changed since {source}")
        else:
            checks.append(check(f"protocol file {rel}", None, f"sha256 {h[:12]}; no reference hash, recorded now",
                                sha256=h))
    top = git_top(root)
    if top and current:
        paths = sorted(current)
        r = git(top, "status", "--porcelain", "--", *[os.path.join(root, p) for p in paths])
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
        dirty = [ln[3:] for ln in lines if not ln.startswith("??")]
        untracked = [ln[3:] for ln in lines if ln.startswith("??")]
        checks.append(check("protocol files committed", not dirty, ", ".join(dirty) or "no uncommitted change"
                            + (f" (untracked, so held to their hashes above: {', '.join(untracked)})" if untracked else "")))
        if dirty:
            findings.append("uncommitted changes to protocol files: " + ", ".join(dirty))
        sealed_at = next((e["when"] for e in (st or {}).get("log", []) if str(e.get("text", "")).startswith("sealed ")),
                         None)
        if sealed_at:
            r = git(top, "log", f"--since={sealed_at}", "--format=%h %s", "--",
                    *[os.path.join(root, p) for p in paths])
            later = [ln for ln in r.stdout.splitlines() if ln.strip()]
            later = [ln for ln in later if changed_content(top, root, ln.split()[0], paths, ref or {})]
            checks.append(check("no commit to protocol files after the seal", not later,
                                "; ".join(later[:5]) or f"none since {sealed_at} (a commit that only adds them with "
                                "their sealed content is not a change)"))
            if later:
                findings.append(f"commits changed protocol files after the seal ({sealed_at}): " + "; ".join(later[:5]))
    return checks, findings, current


def changed_content(top, root, commit, paths, ref):
    """True when the commit leaves a protocol file with content other than its sealed hash (or deletes it)."""
    import hashlib
    for rel in paths:
        if rel not in ref:
            continue
        inrepo = os.path.relpath(os.path.join(root, rel), top).replace(os.sep, "/")
        r = subprocess.run(["git", "-C", top, "show", f"{commit}:{inrepo}"], capture_output=True)
        if r.returncode != 0:
            touched = git(top, "show", "--format=", "--name-only", commit, "--", inrepo).stdout.strip()
            if touched:
                return True
            continue
        if hashlib.sha256(r.stdout).hexdigest() != ref[rel]:
            return True
    return False


def spec_status(checks, auditor):
    if any(c.get("ok") is False for c in checks) or any(x.get("status") == "fail" for x in auditor):
        return "fail"
    if any(x.get("status") != "pass" or not str(x.get("note") or "").strip() for x in auditor):
        return "open"
    return "pass"


def cmd_spec(a):
    d, st, cfg, root = ctx(a)
    checks, findings, protocol = spec_mechanical(a, d, st, cfg, root)
    auditor = [{"check": c, "status": "open", "note": ""} for c in SPEC_AUDITOR_CHECKS]
    status = "fail" if any(c.get("ok") is False for c in checks) else "open"
    rec = evidence("spec", status, checks, findings, protocol=protocol, auditor_checks=auditor,
                   instructions="Set each auditor check's status to pass or fail with a note that names the files, "
                                "commits or records you read; then run `researchrsi integrity close spec`.")
    save(out_path(a, root, "spec"), rec, root, d)
    return 0 if status != "fail" else 1


# ---------------------------------------------------------------- I3 references

def cmd_references(a):
    from . import cite
    d, st, cfg, root = ctx(a)
    pdir = paper_dir(a, st, cfg)
    bib = os.path.abspath(a.bib) if a.bib else os.path.join(pdir, "references.bib")
    main = os.path.join(pdir, "main.tex")
    for p in (bib, main):
        if not os.path.isfile(p):
            S.die(f"not found: {p}")
    work = os.path.join(os.path.dirname(out_path(a, root, "references")), "references")
    os.makedirs(work, exist_ok=True)
    refs, report = os.path.join(work, "refs.jsonl"), os.path.join(work, "report.jsonl")
    checks, findings, auditor = [], [], []
    with contextlib.redirect_stdout(io.StringIO()):
        cite.cmd_extract(argparse.Namespace(inputs=[bib], out=refs))
    n = sum(1 for x in open(refs, encoding="utf-8") if x.strip())
    checks.append(check("references extracted", n > 0, f"{n} reference(s) in {os.path.basename(bib)}"))
    if n == 0:
        findings.append("the bibliography is empty")
    else:
        cite.cmd_verify(argparse.Namespace(refs=refs, out=report, cache=None, refresh=a.refresh, pack=None,
                                           session=a.session))
        rows = [json.loads(x) for x in open(report, encoding="utf-8") if x.strip()]
        for r in rows:
            issues = "; ".join(f"{i['code']}: {i['detail']}" for i in r.get("issues") or [])
            ok = r.get("status") == "ok"
            codes = {i.get("code") for i in r.get("issues") or []}
            m = r.get("match") or {}
            if not ok and codes and codes <= UNREACHED:
                ok = None
                auditor.append({"key": r.get("key"), "issues": issues, "status": "open", "source": ""})
            checks.append(check(f"reference {r.get('key')}", ok, issues or "verified",
                                verified_as=(m.get("title") if m else None)))
            if ok is False:
                findings.append(f"{r.get('key')} ({r.get('status')}): {issues or 'not verified'}")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cite.cmd_texcheck(argparse.Namespace(tex=main, bib=[bib], contexts=None))
    try:
        tc = json.loads(buf.getvalue())
    except ValueError:
        tc = {}
    write_json(os.path.join(work, "texcheck.json"), tc)
    for key, what in (("missing_in_bib", "cited keys missing from the bibliography"),
                      ("duplicate_keys", "duplicate bibliography keys")):
        bad = tc.get(key) or []
        checks.append(check(what, not bad, ", ".join(bad) or "none"))
        if bad:
            findings.append(f"{what}: {', '.join(bad)}")
    unused = tc.get("unused_in_bib") or []
    checks.append(check("bibliography entries never cited", None if unused else True, ", ".join(unused) or "none"))
    status = "fail" if findings else ("open" if auditor else "pass")
    extra = {}
    if auditor:
        extra = dict(auditor_checks=auditor,
                     instructions="A source could not be queried for these references, so the tool neither verified "
                                  "nor refuted them. Rerun `researchrsi integrity references` later, or check each one by hand: "
                                  "set 'status' to verified (title, authors, venue and year as cited) or refuted, and "
                                  "'source' to the DOI, arXiv id or URL you checked it against. Then run "
                                  "`researchrsi integrity close references`.")
    rec = evidence("references", status, checks, findings, paper=os.path.relpath(pdir, root),
                   bib=os.path.relpath(bib, root), report=os.path.relpath(report, root), **extra)
    save(out_path(a, root, "references"), rec, root, d)
    return 0 if status != "fail" else 1


def close_references(rec):
    auditor = rec.get("auditor_checks") if isinstance(rec.get("auditor_checks"), list) else []
    keys = {c["check"][len("reference "):] for c in rec.get("checks", []) if c.get("ok") is None
            and str(c.get("check", "")).startswith("reference ")}
    if {x.get("key") for x in auditor if isinstance(x, dict)} != keys:
        S.die("the auditor checks were changed; answer each unverified reference as written")
    still = [x["key"] for x in auditor if x.get("status") not in ("verified", "refuted")
             or not re.search(r"10\.\d{4,}/|arxiv|https?://", str(x.get("source") or ""), re.I)]
    if still:
        S.die(f"{len(still)} reference(s) still open or without a DOI, arXiv id or URL: {', '.join(still[:20])}")
    findings = [f for f in rec.get("findings", []) if not f.startswith("auditor: ")]
    findings += [f"auditor: {x['key']} refuted ({x['source']})" for x in auditor if x["status"] == "refuted"]
    for c in rec.get("checks", []):
        x = next((x for x in auditor if c.get("check") == f"reference {x['key']}"), None)
        if x:
            c["ok"] = x["status"] == "verified"
            c["detail"] = f"{c.get('detail')}; auditor: {x['status']} against {x['source']}"
    return findings


# ---------------------------------------------------------------- I4 method-code

def method_text(pdir):
    """[(file, first line, paragraph)] of the method section: sections/3_method.tex, else the Method section of
    main.tex. Headings, labels and TODO markers alone are not paragraphs."""
    p = os.path.join(pdir, "sections", "3_method.tex")
    if os.path.isfile(p):
        rel, text, offset = "sections/3_method.tex", strip_tex_comments(S.read(p)), 0
    else:
        full = strip_tex_comments(S.read(os.path.join(pdir, "main.tex")))
        m = re.search(r"\\section\*?\{[^}]*Method[^}]*\}(.*?)(?=\\section\*?\{|\\end\{document\}|\Z)", full,
                      re.S | re.I)
        if not m:
            return []
        rel, text, offset = "main.tex", m.group(1), full[:m.start(1)].count("\n")
    out = []
    for m in re.finditer(r"(?:[ \t]*\S[^\n]*(?:\n|$))+", text):
        block = m.group(0)
        if re.fullmatch(r"\s*(\\(?:section|subsection|subsubsection|label|TODO)\*?\{[^}]*\}\s*)+", block):
            continue
        out.append((rel, offset + text.count("\n", 0, m.start()) + 1, re.sub(r"\s+", " ", block).strip()))
    return out


def run_code(st, cfg, which):
    """(repository, commit) recorded by the first finished run of the best's or the baseline's folder."""
    from . import exp as E
    exps = ((st or {}).get(which) or {}).get("experiments")
    if not exps:
        return None, None
    for _, atts in E.scan_attempts(S.resolve(cfg, exps)).items():
        for x in atts:
            code = x.get("code") or {}
            if x.get("state") == "done" and code.get("commit") and code["commit"] != "no commit yet":
                return code.get("repo"), code["commit"]
    return None, None


def cmd_method_code(a):
    d, st, cfg, root = ctx(a)
    pdir = paper_dir(a, st, cfg)
    paras = method_text(pdir)
    if not paras:
        S.die(f"no method section found in {pdir} (sections/3_method.tex or a \\section{{Method}} in main.tex)")
    repo, commit = run_code(st, cfg, "best")
    repo = os.path.abspath(a.repo) if a.repo else repo or (cfg or {}).get("code") or root
    best = (st or {}).get("best") or {}
    commit = a.commit or best.get("commit") or commit
    _, base = run_code(st, cfg, "baseline")
    base = a.base or base
    items = []
    for k, (rel, line, text) in enumerate(paras, 1):
        items.append({"id": f"M{k}", "origin": "paper", "where": f"{rel}:{line}", "paper": text[:600], "code": "",
                      "status": "open", "note": ""})
    notes = []
    top = git_top(repo) if repo else None
    if top and commit and base and commit != base:
        r = git(top, "diff", "--name-only", f"{base}..{commit}")
        if r.returncode == 0:
            for k, f in enumerate([x for x in r.stdout.splitlines() if x.strip()], 1):
                items.append({"id": f"C{k}", "origin": "code", "where": f"{f} ({base[:12]}..{commit[:12]})",
                              "code": f, "paper": "", "status": "open", "note": ""})
        else:
            notes.append(f"git diff {base[:12]}..{commit[:12]} failed: {r.stderr.strip()[:200]}")
    else:
        notes.append("no code diff listed: " + ("no git repository" if not top else
                                                "the baseline's or the best's commit is unknown (pass --base and --commit)"
                                                if not (commit and base) else "the two commits are the same"))
    rec = evidence("method-code", "open", [], notes, paper=os.path.relpath(pdir, root), repo=repo, commit=commit,
                   base_commit=base, items=items, generated_ids=[x["id"] for x in items],
                   instructions="For each paper item (M*), name in 'code' the file and lines at the best's commit that "
                                "implement it and set 'status' to match, or to mismatch (the code differs) or absent "
                                "(the code has no such part) with a note. For each code item (C*), name in 'paper' the "
                                "section that describes the change and set 'status' to match, or set 'not-method' with "
                                "a note when the change does not affect results (logging, formatting), or mismatch when "
                                "it changes results and the paper does not say so. Then run "
                                "`researchrsi integrity close method-code`.")
    save(out_path(a, root, "method-code"), rec, root, d)
    return 0


# ---------------------------------------------------------------- close

def close_method_code(rec):
    items = rec.get("items") if isinstance(rec.get("items"), list) else []
    ids = {x.get("id") for x in items if isinstance(x, dict)}
    gone = [i for i in rec.get("generated_ids") or [] if i not in ids]
    if gone:
        S.die(f"items removed from the checklist: {', '.join(gone)}; every generated item must be answered")
    findings, still = [], []
    for x in items:
        st, note = x.get("status"), str(x.get("note") or "").strip()
        if x.get("origin") == "paper":
            if st == "match" and str(x.get("code") or "").strip():
                continue
            if st in ("mismatch", "absent"):
                findings.append(f"{x['id']} ({x.get('where')}): {st}: {note or 'no note'}")
            else:
                still.append(x["id"])
        else:
            if (st == "match" and str(x.get("paper") or "").strip()) or (st == "not-method" and note):
                continue
            if st == "mismatch":
                findings.append(f"{x['id']} ({x.get('code')}): changes results and the paper does not describe it: "
                                f"{note or 'no note'}")
            else:
                still.append(x["id"])
    if still:
        S.die(f"{len(still)} item(s) still open or incomplete: {', '.join(still[:20])}")
    rec["checks"] = [check(f"{x['id']} {x.get('where')}", x.get("status") in ("match", "not-method"), x.get("note", ""))
                     for x in items]
    return findings


def cmd_close(a):
    d, st, cfg, root = ctx(a)
    path = out_path(a, root, a.item)
    rec = read_json(path)
    if not isinstance(rec, dict) or rec.get("item") != a.item:
        S.die(f"no {a.item} evidence at {path}: run `researchrsi integrity {a.item}` first")
    if a.item == "spec":
        checks, findings, protocol = spec_mechanical(a, d, st, cfg, root)
        auditor = rec.get("auditor_checks") if isinstance(rec.get("auditor_checks"), list) else []
        texts = {x.get("check") for x in auditor if isinstance(x, dict)}
        if any(c not in texts for c in SPEC_AUDITOR_CHECKS):
            S.die("the auditor checks were changed; answer each of them as written")
        status = spec_status(checks, auditor)
        if status == "open":
            S.die("auditor checks still open: give each a status (pass or fail) and a note")
        findings += [f"auditor: {x['check']}: {x.get('note')}" for x in auditor if x.get("status") == "fail"]
        rec.update(checks=checks, findings=findings, protocol=protocol, status=status)
    elif a.item == "references":
        findings = close_references(rec)
        rec["findings"] = findings
        rec["status"] = "fail" if findings else "pass"
    elif a.item == "method-code":
        findings = close_method_code(rec)
        rec["findings"] = findings
        rec["status"] = "fail" if findings else "pass"
    else:
        S.die(f"{a.item} needs no closing: `researchrsi integrity {a.item}` writes its status")
    rec["closed"] = S.now()
    save(path, rec, root, d)
    return 0 if rec["status"] == "pass" else 1


# ---------------------------------------------------------------- parsers

def add_parsers(sub):
    top = sub.add_parser("integrity", help="CoE integrity audit evidence: score, spec, references, method-code, close",
                         description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    xs = top.add_subparsers(dest="integrity_cmd", metavar="<subcommand>")
    xs.required = True
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the working directory)")
    common.add_argument("--out", help="evidence file (default: <project root>/audit/<item>.json)")
    p = xs.add_parser("score", parents=[common], help="I1: rerun the runs behind the main results and compare")
    p.add_argument("--paper")
    p.add_argument("--experiments", action="append", metavar="DIR")
    p.add_argument("--runs", nargs="*", help="rerun only these runs")
    p.add_argument("--max-runs", type=int, default=0,
                   help=f"rerun a random sample of at most N runs, stratified by folder (default {AUTO_SAMPLE})")
    p.add_argument("--all", action="store_true", help="rerun every run, however many")
    p.add_argument("--sample-seed", type=int, help="the seed of the sample (default: random, recorded)")
    p.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1), help="reruns at the same time")
    p.add_argument("--rtol", type=float, default=1e-4)
    p.add_argument("--atol", type=float, default=1e-8)
    p.add_argument("--timeout", type=float, metavar="HOURS")
    p.add_argument("--inplace", action="store_true", help="run in the working tree instead of a clean git worktree")
    p.add_argument("--dry-run", action="store_true", help="list the runs and commands; run and write nothing")
    p.set_defaults(fn=cmd_score)
    p = xs.add_parser("spec", parents=[common], help="I2: protocol files, seal hashes, final evaluations")
    p.set_defaults(fn=cmd_spec)
    p = xs.add_parser("references", parents=[common], help="I3: verify the bibliography and the cited keys")
    p.add_argument("--paper")
    p.add_argument("--bib")
    p.add_argument("--refresh", action="store_true")
    p.set_defaults(fn=cmd_references)
    p = xs.add_parser("method-code", parents=[common], help="I4: the method-code checklist for the auditor")
    p.add_argument("--paper")
    p.add_argument("--repo")
    p.add_argument("--commit", help="the best's commit (default: the session's best)")
    p.add_argument("--base", help="the baseline's commit (default: from the baseline's run records)")
    p.set_defaults(fn=cmd_method_code)
    p = xs.add_parser("close", parents=[common], help="set the status of a filled checklist (spec, method-code)")
    p.add_argument("item", choices=("spec", "references", "method-code"))
    p.set_defaults(fn=cmd_close)
