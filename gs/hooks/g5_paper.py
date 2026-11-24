"""Hook gate G5: every number written into a paper's .tex files must recompute from the repository's data.

This is PaperAnchor (vendor/paperanchor, MIT) wired into the gs dispatcher. As in PaperAnchor, the gate is active only
where `paper/sources.py` exists under the project root (`labcrew paper anchor --init` creates it). It covers every .tex
file under paper/, including the version folders that `labcrew paper init` makes (paper/<version>/main.tex,
paper/<version>/sections/*.tex), but not the copied analysis in inputs/, the build/ folder or reviews/.

The dispatcher calls four functions; each returns quietly when the gate is off, and none raises:
  start(root, st)                                    SessionStart: snapshot the repository and the paper
  pre_check(root, st, tool, inp, cwd)                PreToolUse: ("G5", reason) for an edit that adds or changes a
                                                     number without a working recipe, or a shell command that
                                                     writes a paper .tex file; else None
  post_messages(root, st, tool, inp, cwd, mode)      PostToolUse: approve edits; a shell change to the paper's
                                                     .tex files that adds a number that does not recompute is
                                                     reverted (gate mode) or reported (feedback mode)
  stop_problems(root, st)                            Stop: every number that fails, across the paper
State lives in <hook state>/paperanchor/, which gate G0 keeps off limits.
"""
import json
import re
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
VENDOR = PLUGIN / "vendor"
SKIP_PARTS = {"inputs", "build", "reviews", "__pycache__"}
EDIT_TOOLS = {"Edit", "MultiEdit", "Write"}
SHELL_WRITE = re.compile(r"(>|\btee\b|\bsed\s+-i|\bperl\s+-p?i|\bcp\b|\bmv\b|\bdd\b|python|\bawk\b|truncate|rm\b)")


def _pa():
    """The vendored PaperAnchor modules (gate, sources)."""
    if str(VENDOR) not in sys.path:
        sys.path.insert(0, str(VENDOR))
    from paperanchor import gate, sources  # noqa: E402
    return gate, sources


def skeleton():
    if str(VENDOR) not in sys.path:
        sys.path.insert(0, str(VENDOR))
    from paperanchor import cli  # noqa: E402
    return cli.SKELETON


def sources_path(root):
    return Path(root) / "paper" / "sources.py"


def active(root):
    return root is not None and sources_path(root).is_file()


def is_paper_tex(root, p):
    """A .tex file under <root>/paper/, outside inputs/, build/ and reviews/."""
    if p is None or p.suffix != ".tex":
        return False
    try:
        rel = p.resolve().relative_to((Path(root) / "paper").resolve())
    except ValueError:
        return False
    return not SKIP_PARTS.intersection(rel.parts[:-1])


def tex_files(root, only=None):
    base = Path(only) if only else Path(root) / "paper"
    return sorted(p for p in base.rglob("*.tex") if is_paper_tex(root, p))


def _target(root, inp, cwd):
    s = inp.get("file_path") or inp.get("notebook_path")
    if not s:
        return None
    p = Path(s)
    if not p.is_absolute():
        p = Path(cwd) / p
    return p if is_paper_tex(root, p) else None


def _sdir(st):
    d = Path(st) / "paperanchor"
    (d / "approved").mkdir(parents=True, exist_ok=True)
    (d / "original").mkdir(parents=True, exist_ok=True)
    return d


def _rel(root, p):
    return p.resolve().relative_to(Path(root).resolve()).as_posix()


def _copy(d, kind, root, p):
    return d / kind / _rel(root, p)


def _get(d, kind, root, p):
    f = _copy(d, kind, root, p)
    return f.read_text() if f.exists() else None


def _put(d, kind, root, p, text):
    f = _copy(d, kind, root, p)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def _baseline(root, st):
    """The repository snapshot of SessionStart (taken now on a late start, which is weaker)."""
    d = _sdir(st)
    f = d / "baseline.json"
    if not f.exists():
        start(root, st)
    return json.loads(f.read_text()) if f.exists() else None


def start(root, st):
    try:
        if not active(root):
            return
        _, sources = _pa()
        d = _sdir(st)
        (d / "baseline.json").write_text(json.dumps(sources.snapshot(Path(root))))
        for p in tex_files(root):
            text = p.read_text()
            _put(d, "approved", root, p, text)
            _put(d, "original", root, p, text)
    except Exception:  # noqa: BLE001  (a hook never breaks the session)
        return


def check_file(root, p, baseline=None, original=None):
    """PaperAnchor's checks for one .tex file: every tagged number and \\val, plus the numbers added or changed since
    `original`. Without `original` (a manual check), untagged numbers are out of scope, as in `paperanchor check`."""
    _, sources = _pa()
    checks = sources.check(original or "", Path(p).read_text(), Path(root), sources_path(root), tagged_too=True,
                           baseline=baseline)
    return [c for c in checks if c.key is not None] if original is None else checks


def pre_check(root, st, tool, inp, cwd):
    try:
        if not active(root):
            return None
        if tool == "Bash":
            cmd = inp.get("command", "")
            in_paper = "paper/" in cmd or is_paper_tex(root, Path(cwd) / "x.tex")
            if re.search(r"\.tex\b", cmd) and in_paper and SHELL_WRITE.search(cmd):
                return "G5", ("Shell commands may not write the paper's .tex files (PaperAnchor, gate G5). Edit "
                              "the paper with the Edit or Write tool, so that every number is checked.")
            return None
        if tool not in EDIT_TOOLS:
            return None
        p = _target(root, inp, cwd)
        if p is None:
            return None
        gate, sources = _pa()
        old = p.read_text() if p.exists() else ""
        new = gate.apply_edit(tool, inp, old)
        if new is None:
            return None
        checks = sources.check(old, new, Path(root), sources_path(root), baseline=_baseline(root, st))
        if any(not c.ok for c in checks):
            return "G5", sources.deny_message(checks)
    except Exception:  # noqa: BLE001
        return None
    return None


def post_messages(root, st, tool, inp, cwd, mode):
    try:
        if not active(root):
            return []
        d = _sdir(st)
        if tool in EDIT_TOOLS:
            p = _target(root, inp, cwd)
            if p is not None and p.exists():
                _put(d, "approved", root, p, p.read_text())
            return []
        if tool != "Bash":
            return []
        _, sources = _pa()
        base = _baseline(root, st)
        msgs, reverted = [], []
        for p in tex_files(root):
            text = p.read_text()
            old = _get(d, "approved", root, p)
            if old == text:
                continue
            if old is None:
                # a file a command created (labcrew paper init or bump): adopted, and its numbers are checked from scratch
                _put(d, "approved", root, p, text)
                if _get(d, "original", root, p) is None:
                    _put(d, "original", root, p, "")
                bad = [c for c in sources.check("", text, Path(root), sources_path(root), baseline=base) if not c.ok]
                if bad and mode in ("feedback", "gate"):
                    msgs.append(f"{_rel(root, p)} was created by a shell command; "
                                + sources.deny_message(bad, limit=5))
                continue
            bad = [c for c in sources.check(old, text, Path(root), sources_path(root), baseline=base) if not c.ok]
            if bad and mode == "gate":
                # a shell change that adds or changes a number that does not recompute is undone; one that touches
                # no number (labcrew paper build rewriting mode.tex) is kept
                p.write_text(old)
                reverted.append(_rel(root, p))
                continue
            _put(d, "approved", root, p, text)
            if bad and mode == "feedback":
                msgs.append(f"{_rel(root, p)} was changed by a shell command; " + sources.deny_message(bad, limit=5))
        if reverted:
            msgs.insert(0, "Your shell command changed " + ", ".join(reverted) + "; the change was reverted "
                        "(PaperAnchor, gate G5). Edit the paper only with the Edit or Write tool.")
        return msgs
    except Exception:  # noqa: BLE001
        return []


def stop_problems(root, st):
    try:
        if not active(root):
            return []
        _, sources = _pa()
        d = _sdir(st)
        base = _baseline(root, st)
        out = []
        for p in tex_files(root):
            orig = _get(d, "original", root, p)
            bad = [c for c in check_file(root, p, base, orig if orig is not None else "") if not c.ok]
            if bad:
                out.append(f"{_rel(root, p)}: " + sources.deny_message(bad, limit=5).split("\nEvery number")[0])
        return out
    except Exception:  # noqa: BLE001
        return []
