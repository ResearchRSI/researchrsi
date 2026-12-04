"""The lab notebook: one shared record of what the team learned. `researchrsi note add`, `researchrsi note list`. Standard library only.

Analysts, diagnosticians and critics write a note when a run teaches something ("temperature alone helps; spending
calibration data on a fold hurts"). Proposers, the idea-evolver and the referee read the notebook before they write,
so a failed idea informs the next round. Notes are appended to <session>/notebook.jsonl, one JSON object per line:
{"seq", "when", "kind", "idea", "text", "evidence", "author"}, and rendered to research/notebook.md (the config's
paths.notebook). Appends take a lock file, so agents working in parallel can write without losing a note.

  researchrsi note add --kind finding|failure|mechanism|question|protocol --text "..." [--idea <id>] [--evidence <file>] [--author <agent>]
  researchrsi note answer <seq> --text "..."      a person's answer to a protocol question (agents may not run it)
  researchrsi note list [--kind ...] [--idea <id>] [--json]
"""
import json
import os
import time

from . import state as ST

KINDS = ("finding", "failure", "mechanism", "question", "protocol")
# A protocol question is one the team may not settle itself: the baseline or the protocol seems to break a rule of the
# task card (a privacy or fairness requirement, a wrong split, a metric that rewards the wrong thing). It holds the
# loop until a person answers it with `researchrsi note answer`.
TITLES = {"mechanism": "Mechanisms", "protocol": "Protocol questions (a person decides)"}
FILE = "notebook.jsonl"
LOCK = "notebook.lock"
DEFAULT_MD = "research/notebook.md"


def path(d):
    return os.path.join(d, FILE)


def md_path(cfg):
    return ST.resolve(cfg, (cfg.get("paths") or {}).get("notebook") or DEFAULT_MD)


def read_notes(d):
    out = []
    p = path(d)
    if not os.path.exists(p):
        return out
    with open(p, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
    return out


class Lock:
    """A lock file made with O_EXCL; a lock older than `stale` seconds is taken over (its writer died)."""

    def __init__(self, p, timeout=30.0, stale=60.0):
        self.p, self.timeout, self.stale = p, timeout, stale

    def __enter__(self):
        t0 = time.time()
        while True:
            try:
                fd = os.open(self.p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.p) > self.stale:
                        os.remove(self.p)
                        continue
                except OSError:
                    continue
                if time.time() - t0 > self.timeout:
                    ST.die(f"the notebook is locked by another writer ({self.p}); try again")
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            os.remove(self.p)
        except OSError:
            pass


def render(d, cfg, notes=None):
    notes = read_notes(d) if notes is None else notes
    L = ["# Lab notebook", "",
         "What the team learned, newest last. Written by `researchrsi note add`; do not edit by hand.", ""]
    ans = answers(notes)
    for kind in KINDS:
        ks = [n for n in notes if n.get("kind") == kind]
        if not ks:
            continue
        L.append(f"## {TITLES.get(kind, kind.capitalize() + 's')}")
        L.append("")
        for n in ks:
            tail = []
            if n.get("idea"):
                tail.append(f"idea {n['idea']}")
            if n.get("evidence"):
                tail.append(f"`{n['evidence']}`")
            if n.get("author"):
                tail.append(n["author"])
            L.append(f"- [{n['seq']}] {n['text']}" + (f" ({'; '.join(tail)})" if tail else ""))
            if n["seq"] in ans:
                L.append(f"  - Answer ({ans[n['seq']]['when']}): {ans[n['seq']]['text']}")
            elif kind == "protocol":
                L.append("  - Open: the loop waits for a person's answer (`researchrsi note answer "
                         f"{n['seq']} --text \"...\"`).")
        L.append("")
    ST.write(md_path(cfg), "\n".join(L).rstrip("\n") + "\n")


def add(d, cfg, st, kind, text, idea=None, evidence=None, author=None):
    if kind not in KINDS:
        ST.die(f"kind must be one of {', '.join(KINDS)}")
    text = (text or "").strip()
    if len(text) < 10:
        ST.die("a note states what was learned in a full sentence (--text)")
    if "\n" in text:
        text = " ".join(text.split())
    if idea and idea not in st["ideas"]:
        ST.die(f"unknown idea {idea}")
    if evidence and not os.path.exists(ST.resolve(cfg, evidence)):
        ST.die(f"evidence not found: {evidence}")
    if kind in ("finding", "mechanism", "protocol") and not evidence:
        ST.die(f"a {kind} names the file that shows it (--evidence)")
    with Lock(os.path.join(d, LOCK)):
        notes = read_notes(d)
        rec = {"seq": (max([n.get("seq", 0) for n in notes]) if notes else 0) + 1, "when": ST.now(), "kind": kind,
               "idea": idea, "text": text, "evidence": evidence, "author": author or os.environ.get("GS_AGENT")}
        with open(path(d), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        notes.append(rec)
        render(d, cfg, notes)
    return rec


def answers(notes):
    """{question seq: its answer record}."""
    return {n.get("answers"): n for n in notes if n.get("kind") == "answer"}


def open_protocol(d):
    notes = read_notes(d)
    ans = answers(notes)
    return [n for n in notes if n.get("kind") == "protocol" and n.get("seq") not in ans]


def cmd_answer(a):
    d, st, cfg = ST.load(a.session)
    text = " ".join((a.text or "").split())
    if len(text) < 10:
        ST.die("an answer says what to do in a full sentence (--text)")
    with Lock(os.path.join(d, LOCK)):
        notes = read_notes(d)
        q = next((n for n in notes if n.get("seq") == a.seq), None)
        if not q or q.get("kind") not in ("protocol", "question"):
            ST.die(f"note {a.seq} is not a question or a protocol question")
        if a.seq in answers(notes):
            ST.die(f"note {a.seq} is already answered")
        rec = {"seq": max(n.get("seq", 0) for n in notes) + 1, "when": ST.now(), "kind": "answer", "answers": a.seq,
               "text": text, "author": "person"}
        with open(path(d), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        notes.append(rec)
        render(d, cfg, notes)
    ST.log(d, st, f"protocol question {a.seq} answered: {text}" if q["kind"] == "protocol"
           else f"question {a.seq} answered: {text}")
    ST.save(d, st)
    print(f"note {a.seq} answered")
    return 0


def cmd_add(a):
    d, st, cfg = ST.load(a.session)
    rec = add(d, cfg, st, a.kind, a.text, a.idea, a.evidence, a.author)
    print(f"note {rec['seq']} ({rec['kind']}) added; {os.path.relpath(md_path(cfg), cfg.get('root', os.getcwd()))}")
    return 0


def cmd_list(a):
    d, st, cfg = ST.load(a.session)
    notes = [n for n in read_notes(d) if (not a.kind or n.get("kind") == a.kind)
             and (not a.idea or n.get("idea") == a.idea)]
    if a.json:
        print(json.dumps(notes, indent=2, ensure_ascii=False))
        return 0
    for n in notes:
        print(f"[{n['seq']}] {n['kind']:<9} {n.get('idea') or '-':<6} {n['text']}"
              + (f" ({n['evidence']})" if n.get("evidence") else ""))
    if not notes:
        print("the notebook is empty")
    return 0


def add_parsers(sub):
    import argparse
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the working directory)")
    top = sub.add_parser("note", help="the lab notebook: add, list, answer", description=__doc__,
                         formatter_class=argparse.RawDescriptionHelpFormatter)
    ns = top.add_subparsers(dest="note_cmd", metavar="<subcommand>")
    ns.required = True
    p = ns.add_parser("add", parents=[common], help="append a note")
    p.add_argument("--kind", required=True, choices=KINDS)
    p.add_argument("--text", required=True)
    p.add_argument("--idea")
    p.add_argument("--evidence")
    p.add_argument("--author", help="the agent writing the note (default: $GS_AGENT)")
    p.set_defaults(fn=cmd_add)
    p = ns.add_parser("list", parents=[common], help="print the notes")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--idea")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_list)
    p = ns.add_parser("answer", parents=[common], help="a person's answer to a protocol question (not for agents)")
    p.add_argument("seq", type=int)
    p.add_argument("--text", required=True)
    p.set_defaults(fn=cmd_answer)
