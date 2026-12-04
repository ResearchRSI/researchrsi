"""The hypothesis ledger: `researchrsi hyp list` and `researchrsi hyp set`. Standard library only.

In scientist mode every idea card states its hypotheses before any code runs, in a `## Hypotheses` section:

    ## Hypotheses
    - H1: Recalibrating the softmax lowers the worst-case risk.
      - prediction: risk objective, lower, by at least 0.002, on the dev seeds of the subset
      - falsifier: the paired gain interval includes zero, or coverage drops below 1 - alpha

A heading form (`### H1: <statement>` with `Prediction:` and `Falsifier:` lines) is read the same way. `researchrsi idea add`
copies the hypotheses into the state with status `untested`. After each run the analyst marks each one supported,
refuted or open with the file that shows it; in scientist mode a critic's label needs a status recorded for every
hypothesis of the idea since its previous label.

  researchrsi hyp list [--idea <id>] [--json]
  researchrsi hyp sync <idea>      re-read a card revised before any of its hypotheses was tested
  researchrsi hyp set <idea> <H> --status supported|refuted|open --evidence <file> --reason "..." [--experiments <folder>]
  researchrsi hyp set <idea> --file <folder>/analysis/hypotheses.json
      {"idea": id, "experiments": folder, "hypotheses": [{"id": "H1", "status", "evidence", "reason"}, ...]}
"""
import json
import os
import re

from . import state as ST

STATUSES = ("untested", "supported", "refuted", "open")
SET_STATUSES = ("supported", "refuted", "open")
FIELDS = ("statement", "prediction", "falsifier")
SECTION = "Hypotheses"
HEAD = re.compile(r"^\s*(?:[-*]\s*|#{2,4}\s*)?\**\s*(H\d+)\s*\**\s*[:.)]\s*\**\s*(.*?)\s*$")
FIELD = re.compile(r"^\s*(?:[-*]\s*)?\**\s*(statement|prediction|predicts|falsifier|falsified if|kill)\s*\**\s*:"
                   r"\s*\**\s*(.*?)\s*$", re.I)
ALIASES = {"predicts": "prediction", "falsified if": "falsifier", "kill": "falsifier"}
PLACEHOLDER = re.compile(r"<[A-Za-z][^<>\n]{2,}>")


def section_text(text, name=SECTION):
    """The body of `## <name>` in a card, or None."""
    m = re.search(r"(?m)^##\s+" + re.escape(name) + r"\s*$", text)
    if not m:
        return None
    rest = text[m.end():]
    n = re.search(r"(?m)^##\s+\S", rest)
    return rest[:n.start()] if n else rest


def parse(text):
    """Hypotheses from the body of a `## Hypotheses` section: a list of dicts with id, statement, prediction and
    falsifier (empty strings where missing), in the card's order."""
    out, cur = [], None
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        f = FIELD.match(line)
        if f and cur is not None:
            key = ALIASES.get(f.group(1).lower(), f.group(1).lower())
            cur[key] = (cur.get(key, "") + " " + f.group(2)).strip() if cur.get(key) else f.group(2).strip()
            continue
        h = HEAD.match(line)
        if h:
            cur = {"id": h.group(1).upper(), "statement": h.group(2).strip(), "prediction": "", "falsifier": ""}
            out.append(cur)
            continue
        if cur is not None and not cur["statement"]:
            cur["statement"] = line.strip().lstrip("-* ").strip()
    return out


def problems(hyps):
    """What is wrong with a parsed list: none, duplicates, missing or placeholder fields."""
    P = []
    if not hyps:
        return [f"no hypotheses: add a `## {SECTION}` section with H1, H2, ... each with a statement, a prediction "
                "(metric, direction, magnitude, where) and a falsifier"]
    seen = set()
    for h in hyps:
        if h["id"] in seen:
            P.append(f"{h['id']} appears twice")
        seen.add(h["id"])
        for k in FIELDS:
            v = h.get(k, "")
            if not v.strip():
                P.append(f"{h['id']} has no {k}")
            elif PLACEHOLDER.search(v):
                P.append(f"{h['id']}: the {k} is still a template placeholder")
    return P


def from_card(path):
    """(hypotheses, problems) of a card file."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    body = section_text(text)
    if body is None:
        return [], [f"no `## {SECTION}` section"]
    hyps = parse(body)
    return hyps, problems(hyps)


def ledger(hyps):
    """State records for freshly parsed hypotheses: status untested."""
    return [{"id": h["id"], "statement": h["statement"], "prediction": h["prediction"], "falsifier": h["falsifier"],
             "status": "untested", "evidence": None, "reason": "", "seq": None, "history": []} for h in hyps]


def card_differs(cfg, x):
    """True when the idea's card now states other hypotheses than the ledger holds (a card revised after it was
    registered)."""
    card = x.get("card")
    if not card or not os.path.isfile(ST.resolve(cfg, card)):
        return False
    hyps, probs = from_card(ST.resolve(cfg, card))
    if probs:
        return False
    key = lambda h: (h["id"], " ".join(str(h.get("statement") or "").split()),
                     " ".join(str(h.get("prediction") or "").split()), " ".join(str(h.get("falsifier") or "").split()))
    return [key(h) for h in hyps] != [key(h) for h in x.get("hypotheses") or []]


def tested(x):
    return any(h.get("status") != "untested" for h in x.get("hypotheses") or []) or \
        any(x["labels"][ph] for ph in ST.PHASES)


def cmd_sync(a):
    d, st, cfg = ST.load(a.session)
    x = st["ideas"].get(a.idea)
    if not x:
        ST.die(f"unknown idea {a.idea}")
    if tested(x):
        ST.die(f"{a.idea} already has a tested hypothesis or a critic label: its hypotheses are fixed. A changed idea "
               "is a new card (`researchrsi idea add <id> --source evolved`)")
    hyps, probs = from_card(ST.resolve(cfg, x["card"]))
    if probs:
        ST.die(f"{x['card']}: " + "; ".join(probs))
    if not card_differs(cfg, x):
        print(f"{a.idea}: the ledger already matches its card")
        return 0
    x["hypotheses"] = ledger(hyps)
    ST.log(d, st, f"hypotheses of {a.idea} re-read from its revised card, before any run: "
                  + ", ".join(h["id"] for h in hyps))
    ST.save(d, st)
    print(f"{a.idea}: {len(hyps)} hypotheses re-read from {x['card']}")
    return 0


def last_label_seq(x):
    seqs = [h["seq"] for ph in ST.PHASES for h in x["labels"][ph]]
    return max(seqs) if seqs else 0


def stale(x):
    """Hypotheses of an idea with no status recorded since the idea's previous critic label."""
    since = last_label_seq(x)
    return [h["id"] for h in x.get("hypotheses") or [] if h["status"] == "untested" or (h.get("seq") or 0) <= since]


def check_evidence(cfg, x, evidence, experiments):
    """Evidence for a status: an existing file under the experiments root (and under --experiments when given),
    never a sealed-test record."""
    if not evidence:
        ST.die("a status needs --evidence, the file the analysis wrote")
    p = ST.resolve(cfg, evidence)
    if not os.path.isfile(p):
        ST.die(f"evidence not found: {evidence}")
    root = cfg["paths"].get("experiments_root") or "research/experiments"
    if not ST.inside(cfg, evidence, root):
        ST.die(f"{evidence} is not under the experiments root {root}: a hypothesis is settled by a file a run or "
               "an analysis script wrote")
    if experiments and not ST.inside(cfg, evidence, experiments):
        ST.die(f"{evidence} is not inside {experiments}")
    parts = os.path.normcase(os.path.relpath(ST.real(cfg, evidence), ST.real(cfg, root))).split(os.sep)
    if "final" in parts:
        ST.die(f"{evidence} is a sealed-test record: hypotheses are settled on development data only")
    if p.endswith(".json"):
        try:
            ST.read_json(p)
        except ValueError:
            ST.die(f"{evidence} is not valid JSON")


def set_one(d, st, cfg, idea, hid, status, evidence, reason, experiments):
    x = st["ideas"].get(idea)
    if not x:
        ST.die(f"unknown idea {idea}")
    if x.get("dropped"):
        ST.die(f"{idea} was dropped")
    hyps = x.get("hypotheses") or []
    h = next((y for y in hyps if y["id"] == hid.upper()), None)
    if h is None:
        ST.die(f"{idea} has no hypothesis {hid} (it has {', '.join(y['id'] for y in hyps) or 'none'})")
    if status not in SET_STATUSES:
        ST.die(f"status must be one of {', '.join(SET_STATUSES)}")
    if not (reason or "").strip():
        ST.die("--reason is required: one sentence on what the evidence shows")
    check_evidence(cfg, x, evidence, experiments)
    if h["status"] != "untested":
        h["history"].append({"status": h["status"], "evidence": h["evidence"], "reason": h["reason"],
                             "seq": h["seq"]})
    h.update(status=status, evidence=evidence, reason=reason.strip(), seq=ST.tick(st), when=ST.now(),
             experiments=experiments)
    ST.log(d, st, f"hypothesis {idea}/{h['id']} {status} ({evidence}): {reason.strip()}")
    return h


def cmd_set(a):
    d, st, cfg = ST.load(a.session)
    if a.file:
        rec = ST.evidence_json(cfg, a.file, "researchrsi hyp set --file")
        if rec.get("idea") not in (None, a.idea):
            ST.die(f"{a.file} is about idea {rec.get('idea')}, not {a.idea}")
        rows = rec.get("hypotheses")
        if not isinstance(rows, list) or not rows:
            ST.die(f"{a.file} needs a non-empty \"hypotheses\" list")
        exp = rec.get("experiments") or a.experiments
        done = []
        for r in rows:
            if not isinstance(r, dict):
                ST.die(f"{a.file}: every row is an object with id, status, evidence and reason")
            done.append(set_one(d, st, cfg, a.idea, str(r.get("id", "")), r.get("status"), r.get("evidence"),
                                r.get("reason"), exp))
    else:
        if not a.hid or not a.status:
            ST.die("give <H> --status --evidence --reason, or --file <hypotheses.json>")
        done = [set_one(d, st, cfg, a.idea, a.hid, a.status, a.evidence, a.reason, a.experiments)]
    ST.save(d, st)
    for h in done:
        print(f"{a.idea}/{h['id']} {h['status']}")
    left = stale(st["ideas"][a.idea])
    if left and ST.mode(cfg) == "scientist":
        print(f"still without a status since the last label: {', '.join(left)}")
    return 0


def cmd_list(a):
    d, st, cfg = ST.load(a.session)
    ideas = {a.idea: st["ideas"].get(a.idea)} if a.idea else st["ideas"]
    if a.idea and not ideas[a.idea]:
        ST.die(f"unknown idea {a.idea}")
    if a.json:
        print(json.dumps({i: x.get("hypotheses") or [] for i, x in ideas.items()}, indent=2, ensure_ascii=False))
        return 0
    for i, x in ideas.items():
        hyps = x.get("hypotheses") or []
        if not hyps:
            continue
        print(f"{i}:")
        for h in hyps:
            print(f"  {h['id']:<4} {h['status']:<9} {h['statement'][:90]}")
            if h["status"] != "untested":
                print(f"       {h['reason'][:100]} ({h['evidence']})")
    return 0


def summary(x):
    """'2 supported, 1 refuted, 1 untested' for an idea."""
    hyps = x.get("hypotheses") or []
    if not hyps:
        return "-"
    counts = [(s, sum(1 for h in hyps if h["status"] == s)) for s in STATUSES]
    return ", ".join(f"{n} {s}" for s, n in counts if n)


def add_parsers(sub):
    import argparse
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the working directory)")
    top = sub.add_parser("hyp", help="the hypothesis ledger: list, set, sync", description=__doc__,
                         formatter_class=argparse.RawDescriptionHelpFormatter)
    hs = top.add_subparsers(dest="hyp_cmd", metavar="<subcommand>")
    hs.required = True
    p = hs.add_parser("list", parents=[common], help="hypotheses and their status")
    p.add_argument("--idea")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_list)
    p = hs.add_parser("set", parents=[common], help="record a hypothesis status with its evidence")
    p.add_argument("idea")
    p.add_argument("hid", nargs="?", metavar="H")
    p.add_argument("--status", choices=SET_STATUSES)
    p.add_argument("--evidence")
    p.add_argument("--reason", default="")
    p.add_argument("--experiments", help="the run folder the evidence comes from")
    p.add_argument("--file", help="analysis/hypotheses.json written by the analyst: every status at once")
    p.set_defaults(fn=cmd_set)
    p = hs.add_parser("sync", parents=[common], help="re-read a card revised before any of its hypotheses was tested")
    p.add_argument("idea")
    p.set_defaults(fn=cmd_sync)
