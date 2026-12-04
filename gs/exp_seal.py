"""The sealed evaluator and the hooks' JSON task card.

ScientistTwo scores the final method on the benchmark's test split and audits afterwards that the evaluation
protocol and the metric were not changed (its I2 check). Here the protocol is fixed in a JSON card that the hooks
read, and the test split leaves the repository:

  .researchrsi/task_card.json   written by `researchrsi init` (open) and by `researchrsi exp seal` (locked). The hooks in gs/hooks/dispatch.py
                       read `sealed`, `protected`, `script_written`, `eval_cmd`, `test_eval_limit`, `report`,
                       `registry` and `registry_keys` from it.
  researchrsi exp seal          moves the sealed test split (and an optional check split) out of the project into the hooks'
                       state folder (mode 700), records its hashes, and locks the card: from then on the task card,
                       the configuration, the evaluation scripts and the metric files are protected, and their
                       sha256 is written to the card's `protected_sha256`, the reference of the I2 audit.
  researchrsi exp final <idea>  scores the promoted method (or `baseline`) on the sealed split with the card's `final_cmd`,
                       at most `test_eval_limit` times per idea, and logs every access.

`script_written` names the files that only researchrsi commands write (state, run records, generated analysis files): the
hooks refuse edits to them but do not restore them after shell commands, because the researchrsi commands write them there.
"""
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import sessiondir as SD
from . import state as S
from .hooks import dispatch as H

CARD_JSON = "task_card.json"
FINAL_LOG = "final.jsonl"
EVAL_CMD = "researchrsi exp final"
REGISTRY_KEYS = ["idea", "time", "experiments", "commit", "split", "status", "exit_code", "metrics", "out"]
EXP_GENERATED = ["runs/**", "results.csv", "ledger.csv", "trials.csv", "selected/**", "gates/**", "env/**",
                 "data.json", "final/**", "freeze.json", "runs.csv", "matrix.md"]
ANALYSIS_GENERATED = ["lock.json", "verdicts.json", "summary.md", "tables.md", "tables.tex", "cells.csv",
                      "numbers.json", "fig_*"]
PROTECT_LINE = re.compile(r"^\s*[-*]\s*(?:Evaluation|Metric)[^:\n]*?(?:script|code|file|protocol)[^:\n]*:[ \t]*(\S[^\n]*)$",
                          re.M | re.I)
PH = re.compile(r"\{\{|\}\}|\{([a-z_]+)\}")
FINAL_PLACEHOLDERS = ("test", "check", "experiments", "out", "idea", "commit", "root", "python")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def digest(p):
    """sha256 of a file, or of a folder's files (relative path and hash of each, in order)."""
    p = Path(p)
    if p.is_file():
        return sha_file(p)
    h = hashlib.sha256()
    for q in sorted(x for x in p.rglob("*") if x.is_file()):
        h.update(f"{q.relative_to(p).as_posix()}\0{sha_file(q)}\n".encode())
    return h.hexdigest()


def rel_to_root(root, p):
    p = os.path.abspath(p)
    rel = os.path.relpath(p, root)
    if rel == ".." or rel.startswith(".." + os.sep) or os.path.isabs(rel):
        return None
    return rel.replace(os.sep, "/")


def project(session=None):
    """(session folder, state, config, project root, root-relative session folder)."""
    d, st, cfg = S.load(session)
    root = os.path.abspath(cfg.get("root") or os.path.dirname(d))
    srel = rel_to_root(root, d) or SD.at(root)
    return d, st, cfg, root, srel


def card_path(root):
    """The hooks look for <root>/.researchrsi/task_card.json (or an older <root>/.labcrew/ or <root>/.gs/), whatever
    folder the session lives in."""
    return SD.path(root, CARD_JSON)


def read_card(root):
    p = card_path(root)
    if not os.path.isfile(p):
        return None
    try:
        return S.read_json(p)
    except ValueError as e:
        S.die(f"{p} is not JSON ({e}); recreate it with `researchrsi exp card`")


def hook_state_dir(root):
    """The hooks' state folder for this project (gs/hooks/dispatch.py state_dir), private to the user."""
    st = H.state_dir(Path(root).resolve())
    os.chmod(st, 0o700)
    return st


def card_protect_paths(d, cfg):
    """Evaluation scripts and metric files named on the task card ('- Evaluation script: `eval.py`')."""
    p = os.path.join(d, cfg.get("task_card", {}).get("file", S.CARD))
    if not os.path.exists(p):
        return []
    out = []
    for m in PROTECT_LINE.finditer(S.read(p)):
        if S.PLACEHOLDER.search(m.group(1)):
            continue
        ticks = re.findall(r"`([^`]+)`", m.group(1))
        out += ticks or [x.strip() for x in re.split(r"[;,]", m.group(1)) if x.strip()]
    return out


def lists(cfg, root, srel, protect, locked):
    """(protected, script_written) for the card. Script-written entries are also protected against edits."""
    written = [f"{srel}/state.json", f"{srel}/log.md", f"{SD.at(root)}/{CARD_JSON}", f"{srel}/{FINAL_LOG}"]
    erel = cfg.get("paths", {}).get("experiments_root") or "research/experiments"
    erel = rel_to_root(root, S.resolve(cfg, erel))
    for base in ([f"{erel}/*"] if erel else []) + [""]:
        pre = base + "/" if base else ""
        written += [pre + x for x in EXP_GENERATED] + [f"{pre}analysis/{x}" for x in ANALYSIS_GENERATED]
    fixed = [f"{srel}/config.json"] + ([f"{srel}/{S.CARD}"] if locked else [])
    for x in protect:
        rel = rel_to_root(root, S.resolve(cfg, x))
        if rel is None:
            S.die(f"protected path {x} is outside the project")
        fixed.append(rel)
    dedup = lambda xs: list(dict.fromkeys(xs))  # noqa: E731
    return dedup(fixed + written), dedup(written)


def write_card(d, cfg, root, srel, **kw):
    """Write (or update) the JSON card. Keyword values replace the stored ones; lists are recomputed."""
    old = read_card(root) or {}
    c = {"schema": 1, "session": srel, "locked": False, "sealed": [], "sealed_kinds": {}, "sealed_sha256": {},
         "protected_sha256": {}, "user_protect": [], "eval_cmd": EVAL_CMD, "final_cmd": None, "test_eval_limit": 1,
         "report": "report.md", "registry": f"{srel}/{FINAL_LOG}", "registry_keys": REGISTRY_KEYS}
    c.update({k: v for k, v in old.items() if k in c})
    c.update({k: v for k, v in kw.items() if v is not None})
    c["user_protect"] = list(dict.fromkeys(c["user_protect"]))
    protect = list(dict.fromkeys(c["user_protect"] + card_protect_paths(d, cfg)))
    c["protected"], c["script_written"] = lists(cfg, root, srel, protect, c["locked"])
    c["updated"] = now()
    S.write_json(card_path(root), c)
    return c


def parse_cmd(text):
    """A final command template: a JSON list (run without a shell) or a string (run by the shell)."""
    if text is None:
        return None
    t = text.strip()
    if t.startswith("["):
        try:
            v = json.loads(t)
        except ValueError as e:
            S.die(f"--final-cmd looks like a JSON list but is not valid JSON ({e})")
        if not (isinstance(v, list) and v and all(isinstance(x, str) for x in v)):
            S.die("--final-cmd as JSON must be a non-empty list of strings")
        return v
    if not t:
        S.die("--final-cmd is empty")
    for m in PH.finditer(t):
        if m.group(1) and m.group(1) not in FINAL_PLACEHOLDERS:
            S.die(f"--final-cmd: unknown placeholder {{{m.group(1)}}}; known: "
                  + ", ".join("{" + x + "}" for x in FINAL_PLACEHOLDERS))
    return t


# ---------------------------------------------------------------- init and card

def after_init(a):
    """Called by `researchrsi init` after the session exists: the open JSON card, which turns the hooks on."""
    d, st, cfg, root, srel = project(a.session if a.session else SD.path(os.getcwd()))
    c = write_card(d, cfg, root, srel, user_protect=list(a.protect or []), final_cmd=parse_cmd(a.final_cmd),
                   test_eval_limit=a.test_eval_limit, report=a.report)
    print(f"  wrote {os.path.relpath(card_path(root), root)}: the integrity hooks are on; the task card stays "
          f"editable until `researchrsi exp seal` locks it ({len(c['protected'])} protected paths)")


def cmd_card(a):
    """Rewrite the JSON card from the session (after a change of the task card's evaluation lines, or to repair it)."""
    d, st, cfg, root, srel = project(a.session)
    old = read_card(root) or {}
    if old.get("locked") and (a.final_cmd or a.test_eval_limit is not None or a.report):
        S.die("the card is locked (the test split is sealed): the evaluation command, the test limit and the report "
              "path are part of the protocol and no longer change")
    c = write_card(d, cfg, root, srel, user_protect=(old.get("user_protect", []) + list(a.protect or [])) or None,
                   final_cmd=parse_cmd(a.final_cmd), test_eval_limit=a.test_eval_limit, report=a.report)
    print(json.dumps(c, indent=2) if a.json else
          f"wrote {os.path.relpath(card_path(root), root)}: locked {c['locked']}, {len(c['sealed'])} sealed, "
          f"{len(c['protected'])} protected, final_cmd {'set' if c['final_cmd'] else 'not set'}")
    return 0


# ---------------------------------------------------------------- seal

def protocol_hashes(root, c):
    """{root-relative path: sha256} of every protected protocol file of a locked card: the evaluation scripts and
    metric files named on the task card (and --protect), the task card and the configuration. Paths are keyed as the
    I2 check (`researchrsi integrity spec`) keys them; script-written files and globs that match nothing are skipped."""
    rootp = Path(root)
    return {str(p.relative_to(rootp)): H.sha(p) for p in H.protected_files(rootp, c)}


def untrack_from_git(root, rel):
    """If git tracks a sealed path, stop tracking it and ignore it, so commits and diffs no longer carry it. Its
    earlier commits still hold the files: say so, because the hooks cannot hide git history."""
    def git(*args):
        try:
            return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return None
    r = git("ls-files", "--", rel)
    if r is None or r.returncode != 0 or not r.stdout.strip():
        return None
    git("rm", "-r", "-q", "--cached", "--", rel)
    gi = os.path.join(root, ".gitignore")
    lines = open(gi, encoding="utf-8").read().splitlines() if os.path.exists(gi) else []
    if f"/{rel}" not in lines and rel not in lines:
        with open(gi, "a", encoding="utf-8") as f:
            f.write(("" if not lines or lines[-1] == "" else "\n") + f"/{rel}\n")
    return (f"git tracked {rel}: it is now untracked and ignored (commit this change). Earlier commits still hold "
            f"it; never check them out or show them, and rewrite the history before publishing the repository.")


def cmd_seal(a):
    d, st, cfg, root, srel = project(a.session)
    probs = S.card_problems(d, cfg)
    if probs:
        S.die("fill the task card before sealing: " + "; ".join(x["text"] for x in probs[:4]))
    old = read_card(root) or {}
    on_card = [rel_to_root(root, S.resolve(cfg, x)) for x in S.sealed_test_paths(d)]
    tests = [rel_to_root(root, os.path.abspath(x)) for x in (a.test or [])] or on_card
    if None in tests or None in on_card:
        S.die("sealed paths must lie inside the project")
    if not tests:
        S.die("no test split to seal: name it on the task card's 'Sealed test' line or pass --test <path>")
    if a.test:
        extra = [x for x in tests if x not in on_card]
        missing = [x for x in on_card if x not in tests]
        if extra:
            S.die(f"{', '.join(extra)} is not on the task card's 'Sealed test' line ({', '.join(on_card) or 'empty'}); "
                  "the card and the seal must name the same split")
        if missing:
            S.die(f"the task card also names {', '.join(missing)} as sealed: seal every path it names")
    checks = [rel_to_root(root, os.path.abspath(x)) for x in (a.check or [])]
    if None in checks:
        S.die("sealed paths must lie inside the project")
    final_cmd = parse_cmd(a.final_cmd) or old.get("final_cmd")
    if not final_cmd:
        S.die("no evaluation command: pass --final-cmd '<template>' (placeholders "
              + ", ".join("{" + x + "}" for x in FINAL_PLACEHOLDERS) + "); it is fixed once the split is sealed")
    done = set(old.get("sealed", []))
    todo = [(x, "test") for x in tests] + [(x, "check") for x in checks]
    again = [x for x, _ in todo if x in done]
    if again:
        S.die(f"already sealed: {', '.join(again)}; the seal is made once")
    for rel, _ in todo:
        if not os.path.exists(os.path.join(root, rel)):
            S.die(f"{rel} does not exist")
        if rel == srel or rel.startswith(srel + "/") or SD.under(rel):
            S.die(f"{rel} is inside the session folder")
    hst = hook_state_dir(root)
    vault = Path(hst) / "sealed"
    vault.mkdir(mode=0o700, exist_ok=True)
    os.chmod(vault, 0o700)
    man_p = vault / "manifest.json"
    manifest = json.loads(man_p.read_text()) if man_p.exists() else {}
    kinds, hashes = dict(old.get("sealed_kinds", {})), dict(old.get("sealed_sha256", {}))
    notes = []
    for rel, kind in todo:
        src = os.path.join(root, rel)
        h = digest(src)
        untracked_note = untrack_from_git(root, rel)
        if untracked_note:
            notes.append(untracked_note)
        dst = vault / rel
        dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if dst.exists():
            S.die(f"the vault already holds {rel}; it was sealed before under another card")
        shutil.move(src, dst)
        for q in [dst, *(dst.rglob("*") if dst.is_dir() else [])]:
            os.chmod(q, 0o700 if q.is_dir() else 0o600)
        q = dst.parent
        while q != vault:
            os.chmod(q, 0o700)
            q = q.parent
        manifest[rel] = {"kind": kind, "sha256": h, "dir": dst.is_dir(), "sealed": now()}
        kinds[rel], hashes[rel] = kind, h
    man_p.write_text(json.dumps(manifest, indent=1))
    os.chmod(man_p, 0o600)
    c = write_card(d, cfg, root, srel, locked=True, sealed=list(dict.fromkeys(list(done) + [x for x, _ in todo])),
                   sealed_kinds=kinds, sealed_sha256=hashes, final_cmd=final_cmd,
                   user_protect=(old.get("user_protect", []) + list(a.protect or [])) or None)
    c = write_card(d, cfg, root, srel, protected_sha256=protocol_hashes(root, c))
    S.log(d, st, f"sealed {', '.join(f'{x} ({k})' for x, k in todo)}; task card locked; "
                 f"{len(c['protected_sha256'])} protocol file(s) hashed")
    S.save(d, st)
    for rel, kind in todo:
        print(f"sealed {rel} ({kind}, sha256 {hashes[rel][:12]}): moved out of the project")
    for n in notes:
        print(n)
        S.log(d, st, n)
    if notes:
        S.save(d, st)
    print(f"card locked: {len(c['protected'])} protected paths; the split is scored only by `{EVAL_CMD} <idea>`, "
          f"at most {c['test_eval_limit']} time(s) per idea")
    return 0


# ---------------------------------------------------------------- final

def accesses(vault):
    p = vault / "access.jsonl"
    if not p.exists():
        return []
    rows = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    return [r for r in rows if not r.get("closes")]


def append(path, rec, private=False):
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if private:
        os.chmod(path, 0o600)


def fill(tpl, ctx):
    """Fill the placeholders: list items verbatim, a shell string with each value quoted."""
    def one(text, quote):
        def rep(m):
            if m.group(0) in ("{{", "}}"):
                return m.group(0)[0]
            k = m.group(1)
            if k not in ctx:
                S.die(f"final_cmd: unknown placeholder {{{k}}}")
            if ctx[k] is None:
                S.die(f"final_cmd: {{{k}}} has no value here (no {k} split was sealed)")
            return shlex.quote(str(ctx[k])) if quote else str(ctx[k])
        return PH.sub(rep, text)
    return [one(x, False) for x in tpl] if isinstance(tpl, list) else one(tpl, True)


def flat(obj, prefix=""):
    out = {}
    for k, v in obj.items():
        if isinstance(v, dict):
            out.update(flat(v, f"{prefix}{k}/"))
        else:
            out[f"{prefix}{k}"] = v
    return out


def cmd_final(a):
    d, st, cfg, root, srel = project(a.session)
    c = read_card(root)
    if not c or not c.get("locked") or not c.get("sealed"):
        S.die("nothing is sealed: `researchrsi exp seal` first")
    if not c.get("final_cmd"):
        S.die("the card has no final_cmd")
    if a.idea == "baseline":
        bl = st["baseline"]
        if not bl.get("experiments"):
            S.die("no baseline recorded (`researchrsi baseline --experiments <dir>`)")
        if not bl.get("reproduced"):
            S.die("the baseline's gates are not all passed or overridden: it is not scored on the test split")
        exps, commit = bl["experiments"], None
    else:
        best = st.get("best")
        if not best:
            S.die("no promoted method: the sealed split scores only the selected best idea (`researchrsi select`) or `baseline`")
        if best["idea"] != a.idea:
            S.die(f"{a.idea} is not the promoted method (the best is {best['idea']}); the sealed split scores only "
                  "the promoted idea or `baseline`")
        exps, commit = best["experiments"], best.get("commit")
    vault = Path(hook_state_dir(root)) / "sealed"
    man_p = vault / "manifest.json"
    if not man_p.exists():
        S.die("the sealed split is missing from the hooks' state folder; it cannot be scored")
    manifest = json.loads(man_p.read_text())
    used = [r for r in accesses(vault) if r.get("idea") == a.idea and r.get("experiments") == exps]
    limit = int(c.get("test_eval_limit", 1))
    if len(used) >= limit:
        S.die(f"{a.idea} ({exps}) was already scored on the sealed split ({used[-1].get('time')}, "
              f"{used[-1].get('out')}); the limit is {limit} per promoted version. Report that score; a second one "
              "would select on test.")
    sealed = {}
    for rel in c["sealed"]:
        m = manifest.get(rel)
        p = vault / rel
        if not m or not p.exists():
            S.die(f"the sealed {rel} is missing from the vault")
        if digest(p) != m["sha256"] or c.get("sealed_sha256", {}).get(rel) != m["sha256"]:
            S.die(f"the sealed {rel} does not match its recorded hash; the evaluation is refused")
        sealed.setdefault(m["kind"], str(p))
    e = S.resolve(cfg, exps)
    if not os.path.isdir(e):
        S.die(f"experiment folder not found: {exps}")
    out = Path(e) / "final" / (a.idea if not used else f"{a.idea}.{len(used) + 1}")
    if out.exists():
        S.die(f"{out} exists; it belongs to an earlier evaluation")
    out.mkdir(parents=True)
    ctx = {"test": sealed.get("test"), "check": sealed.get("check"), "experiments": e, "out": str(out),
           "idea": a.idea, "commit": commit or "", "root": root, "python": sys.executable}
    cmd = fill(c["final_cmd"], ctx)
    env = dict(os.environ, EXP_TEST=ctx["test"] or "", EXP_CHECK=ctx["check"] or "", EXP_OUT=str(out),
               EXP_EXPERIMENTS=e, EXP_IDEA=a.idea, EXP_PHASE="final")
    start = time.time()
    access = {"idea": a.idea, "time": now(), "experiments": exps, "out": os.path.relpath(out, root).replace(os.sep, "/"),
              "host": socket.gethostname(), "pid": os.getpid()}
    append(vault / "access.jsonl", access, private=True)     # the split is opened from here on: the access counts
    log_p = out / "stdout.log"
    try:
        with open(log_p, "w", encoding="utf-8", errors="replace") as f:
            r = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=root, env=env, stdout=f, stderr=subprocess.STDOUT,
                               timeout=a.timeout * 3600 if a.timeout else None)
        code, why = r.returncode, None
    except subprocess.TimeoutExpired:
        code, why = None, "timeout"
    metrics, mfile = {}, out / "metrics.json"
    if mfile.exists():
        try:
            raw = json.loads(mfile.read_text())
            metrics = {k: v for k, v in flat(raw).items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        except ValueError:
            why = why or "metrics.json is not JSON"
    ok = code == 0 and bool(metrics)
    if not ok and why is None:
        why = f"exit code {code}" if code != 0 else f"no metrics.json with numbers in {out}"
    rec = {"idea": a.idea, "time": access["time"], "experiments": exps, "commit": commit, "split": "test",
           "status": "ok" if ok else "failed", "exit_code": code, "reason": why, "metrics": metrics,
           "out": access["out"], "seconds": round(time.time() - start, 2),
           "command": cmd if isinstance(cmd, list) else str(cmd), "sealed_sha256": c.get("sealed_sha256"),
           "files": {n: H.sha(out / n) for n in ("metrics.json", "stdout.log") if (out / n).exists()}}
    S.write_json(str(out / "run.json"), rec)
    append(os.path.join(root, c.get("registry", f"{srel}/{FINAL_LOG}")), {k: rec.get(k) for k in REGISTRY_KEYS})
    append(vault / "access.jsonl", {**access, "status": rec["status"], "end": now(), "closes": True}, private=True)
    S.log(d, st, f"final evaluation of {a.idea} on the sealed split: {rec['status']}"
                 + (f" ({why})" if why else "") + f"; record {access['out']}/run.json")
    S.save(d, st)
    if not ok:
        S.die(f"the final evaluation failed ({why}); see {access['out']}/stdout.log. The access is counted.")
    for k, v in sorted(metrics.items()):
        print(f"{k} = {v}")
    print(f"final evaluation of {a.idea} recorded in {access['out']}/run.json ({rec['seconds']} s)")
    return 0


# ---------------------------------------------------------------- parsers

FINAL_CMD_HELP = ("the command that scores a method on the sealed split: a string run by the shell, or a JSON list; "
                  "placeholders " + ", ".join("{" + x + "}" for x in FINAL_PLACEHOLDERS) + "; it must write "
                  "{out}/metrics.json")


def add_card_options(p, defaults=True):
    p.add_argument("--final-cmd", help=FINAL_CMD_HELP)
    p.add_argument("--protect", action="append", metavar="PATH",
                   help="an evaluation script or metric file the agent may not change (repeatable)")
    p.add_argument("--test-eval-limit", type=int, default=1 if defaults else None,
                   help="final evaluations per idea on the sealed split (default 1)")
    p.add_argument("--report", default="report.md" if defaults else None,
                   help="the report the hooks check (default report.md)")


def add_subparsers(sub):
    """`researchrsi exp seal | final | card`, added to exp.py's own parser."""
    p = sub.add_parser("seal", help="move the sealed test split out of the project and lock the task card")
    p.add_argument("--test", action="append", metavar="PATH", help="the test split (default: the task card's "
                   "'Sealed test' paths); repeat for several")
    p.add_argument("--check", action="append", metavar="PATH", help="an extra held-out split scored with the test "
                   "split, {check} in the command")
    p.add_argument("--final-cmd", help=FINAL_CMD_HELP)
    p.add_argument("--protect", action="append", metavar="PATH")
    p.add_argument("--session")
    p.set_defaults(fn=cmd_seal)
    p = sub.add_parser("final", help="score the promoted method (or `baseline`) on the sealed split, once per idea")
    p.add_argument("idea")
    p.add_argument("--timeout", type=float, metavar="HOURS")
    p.add_argument("--session")
    p.set_defaults(fn=cmd_final)
    p = sub.add_parser("card", help="rewrite .researchrsi/task_card.json, the card the integrity hooks read")
    add_card_options(p, defaults=False)
    p.add_argument("--json", action="store_true", help="print the card")
    p.add_argument("--session")
    p.set_defaults(fn=cmd_card)
