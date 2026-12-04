"""The idea tournament: `researchrsi tourney pair|status` and `researchrsi debate record`. Standard library only.

In scientist mode the seed pool is ranked by argument, not by arrival order. Each round pairs the ideas Swiss-style
by Elo rating (closest ratings meet, never the same pair twice; with an odd pool the lowest-rated idea without a bye
sits out). Each pair meets in one debate, in the folder <ideas>/debates/<debate id>/:

  advocate-<a>.md, advocate-<b>.md   one advocate per idea argues for it and rebuts the other
  skeptic.md                          attacks both: leakage, budget, why neither will beat the SOTA result
  verdict.json                        the referee's decision, recorded with `researchrsi debate record --file`

verdict.json:
  {"debate": "<id>", "a": "<idea>", "b": "<idea>", "winner": "<a>|<b>|draw",
   "criteria": {"expected_gain": {"a": 1-5, "b": 1-5, "why": "..."}, "mechanism": {...}, "feasibility": {...},
                "novelty": {...}, "risk": {...}},
   "reason": "...", "transcript": ["<folder>/advocate-<a>.md", "<folder>/advocate-<b>.md", "<folder>/skeptic.md"],
   "synthesis": null | {"title": "...", "rationale": "..."}}

A win moves the ratings by Elo (K = elo_k, start elo_start). A synthesis the referee proposes may be written as a card
by a proposer and registered with `researchrsi idea add <id> --source synthesis --debate <debate id>`; it enters the pool at
the mean rating of the two ideas it came from. Leaving the stage ranks the seed pool by rating (seed_order elo).

  researchrsi tourney pair             pair the next round (state["tournament"]["rounds"])
  researchrsi tourney status [--json]  the ladder, the rounds and the open debates
  researchrsi debate record --file <debates>/<id>/verdict.json
"""
import json
import os

from . import state as ST

CRITERIA = ("expected_gain", "mechanism", "feasibility", "novelty", "risk")
POOL_SOURCES = ("initial", "seed", "synthesis")
OUTCOMES = ("draw",)


def empty():
    return {"ratings": {}, "rounds": [], "debates": []}


def tour(st):
    t = st.get("tournament")
    if not isinstance(t, dict):
        t = st["tournament"] = empty()
    for k, v in empty().items():
        t.setdefault(k, v)
    return t


def pool(st):
    return [i for i, x in ST.live_ideas(st).items() if x["source"] in POOL_SOURCES]


def ensure_ratings(st, cfg):
    t = tour(st)
    for i in pool(st):
        t["ratings"].setdefault(i, float(cfg.get("elo_start", 1200)))


def ladder(st):
    """Pool ids by rating (highest first), then novelty score, then registration order."""
    t = tour(st)
    ids = pool(st)
    return sorted(ids, key=lambda i: (-t["ratings"].get(i, 0.0), -(st["ideas"][i].get("novelty_score") or 0),
                                      st["ideas"][i]["seq"]))


def debate_id(r, a, b):
    return f"r{r}-{a}-vs-{b}"


def folder(cfg, did):
    return f"{cfg['paths']['ideas']}/debates/{did}"


def played(st):
    return {frozenset(p) for rnd in tour(st)["rounds"] for p in rnd["pairs"]}


def byes(st):
    return [rnd.get("bye") for rnd in tour(st)["rounds"] if rnd.get("bye")]


def _match(order, seen):
    """Pair the list in order, each with the nearest later idea it has not met; backtrack when stuck."""
    if not order:
        return []
    a, rest = order[0], order[1:]
    for k, b in enumerate(rest):
        if frozenset((a, b)) in seen:
            continue
        sub = _match(rest[:k] + rest[k + 1:], seen)
        if sub is not None:
            return [[a, b]] + sub
    return None


def next_pairs(st):
    """(pairs, bye) of the next Swiss round, or ([], None) when no full round without a rematch exists."""
    order = ladder(st)
    if len(order) < 2:
        return [], None
    seen = played(st)
    had = set(byes(st))
    cands = [None] if len(order) % 2 == 0 else (
        [i for i in reversed(order) if i not in had] + [i for i in reversed(order) if i in had])
    for bye in cands:
        rest = [i for i in order if i != bye]
        pairs = _match(rest, seen)
        if pairs:
            return pairs, bye
    return [], None


def open_debates(st):
    """Debates of the latest round with no recorded verdict: (id, round, a, b)."""
    t = tour(st)
    if not t["rounds"]:
        return []
    rnd = t["rounds"][-1]
    done = {x["id"] for x in t["debates"]}
    return [(debate_id(rnd["round"], a, b), rnd["round"], a, b) for a, b in rnd["pairs"]
            if debate_id(rnd["round"], a, b) not in done]


def status(st, cfg):
    """skip (fewer than two ideas), debate (verdicts open), pair (next round due) or done."""
    if len(pool(st)) < 2:
        return "skip"
    ensure_ratings(st, cfg)
    if open_debates(st):
        return "debate"
    if len(tour(st)["rounds"]) >= cfg.get("debate_rounds", 3):
        return "done"
    pairs, _ = next_pairs(st)
    return "pair" if pairs else "done"


def expected(ra, rb):
    return 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))


def elo(ra, rb, score_a, k):
    ea = expected(ra, rb)
    return ra + k * (score_a - ea), rb + k * ((1 - score_a) - (1 - ea))


# ---------------------------------------------------------------- commands

def cmd_pair(a):
    d, st, cfg = ST.load(a.session)
    ST.need_stage(st, "debate")
    ensure_ratings(st, cfg)
    s = status(st, cfg)
    if s == "debate":
        ST.die("the current round has open debates: " + ", ".join(x[0] for x in open_debates(st)))
    if s != "pair":
        ST.die(f"no round to pair ({'fewer than two ideas in the pool' if s == 'skip' else 'the tournament is done'})")
    pairs, bye = next_pairs(st)
    t = tour(st)
    r = len(t["rounds"]) + 1
    t["rounds"].append({"round": r, "pairs": pairs, "bye": bye, "seq": ST.tick(st)})
    rows = []
    for x, y in pairs:
        did = debate_id(r, x, y)
        rows.append({"debate": did, "a": x, "b": y, "folder": folder(cfg, did),
                     "cards": {x: st["ideas"][x]["card"], y: st["ideas"][y]["card"]},
                     "ratings": {x: round(t["ratings"][x], 1), y: round(t["ratings"][y], 1)}})
        os.makedirs(ST.resolve(cfg, folder(cfg, did)), exist_ok=True)
    ST.write_json(ST.resolve(cfg, f"{cfg['paths']['ideas']}/debates/round-{r}.json"),
                  {"round": r, "bye": bye, "debates": rows})
    ST.log(d, st, f"debate round {r}: " + "; ".join(f"{x} vs {y}" for x, y in pairs) + (f"; bye {bye}" if bye else ""))
    ST.save(d, st)
    print(f"round {r}: {len(pairs)} debate(s)" + (f", bye {bye}" if bye else ""))
    for row in rows:
        print(f"  {row['debate']}  {row['a']} ({row['ratings'][row['a']]}) vs {row['b']} ({row['ratings'][row['b']]})"
              f"  -> {row['folder']}/")
    return 0


def check_verdict(cfg, st, path):
    """The verdict file, validated against the open debate it names."""
    rec = ST.evidence_json(cfg, path, "a debate verdict")
    did = rec.get("debate")
    opened = {x[0]: x for x in open_debates(st)}
    recorded = {x["id"] for x in tour(st)["debates"]}
    if did in recorded:
        ST.die(f"debate {did} is already recorded")
    if did not in opened:
        ST.die(f"{path}: debate {did!r} is not an open debate of the current round "
               f"({', '.join(opened) or 'none open'})")
    _, rnd, a, b = opened[did]
    if (rec.get("a"), rec.get("b")) != (a, b):
        ST.die(f"{path}: debate {did} is {a} (a) against {b} (b); the file says a={rec.get('a')}, b={rec.get('b')}")
    if rec.get("winner") not in (a, b) + OUTCOMES:
        ST.die(f"{path}: winner must be {a}, {b} or draw")
    base = folder(cfg, did)
    if not ST.inside(cfg, path, base):
        ST.die(f"{path} is not in the debate folder {base}/")
    crit = rec.get("criteria")
    if not isinstance(crit, dict):
        ST.die(f"{path}: \"criteria\" scores both ideas on {', '.join(CRITERIA)}")
    for c in CRITERIA:
        row = crit.get(c)
        if not isinstance(row, dict):
            ST.die(f"{path}: criterion {c} is missing")
        for side in ("a", "b"):
            v = row.get(side)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not 1 <= v <= 5:
                ST.die(f"{path}: criterion {c} needs a score from 1 to 5 for {side}")
        if not ST.nonempty(row.get("why")):
            ST.die(f"{path}: criterion {c} needs a \"why\"")
    if not ST.nonempty(rec.get("reason")):
        ST.die(f"{path}: the referee's \"reason\" is empty")
    tr = rec.get("transcript")
    if not isinstance(tr, list) or len(tr) < 3:
        ST.die(f"{path}: \"transcript\" lists the two advocates' files and the skeptic's (at least 3 files)")
    for f in tr:
        if not isinstance(f, str) or not os.path.isfile(ST.resolve(cfg, f)):
            ST.die(f"{path}: transcript file not found: {f}")
        if not ST.inside(cfg, f, base):
            ST.die(f"{path}: transcript file {f} is not in {base}/")
    names = " ".join(os.path.basename(f) for f in tr)
    for need in (f"advocate-{a}", f"advocate-{b}", "skeptic"):
        if need not in names:
            ST.die(f"{path}: the transcript has no {need} file")
    syn = rec.get("synthesis")
    if syn is not None and (not isinstance(syn, dict) or not ST.nonempty(syn.get("title"))
                            or not ST.nonempty(syn.get("rationale"))):
        ST.die(f"{path}: \"synthesis\" is null or an object with a title and a rationale")
    return rec, rnd, a, b


def cmd_record(a):
    d, st, cfg = ST.load(a.session)
    ST.need_stage(st, "debate")
    ensure_ratings(st, cfg)
    rec, rnd, x, y = check_verdict(cfg, st, a.file)
    t = tour(st)
    ra, rb = t["ratings"][x], t["ratings"][y]
    score = 0.5 if rec["winner"] == "draw" else (1.0 if rec["winner"] == x else 0.0)
    na, nb = elo(ra, rb, score, float(cfg.get("elo_k", 32)))
    t["ratings"][x], t["ratings"][y] = na, nb
    t["debates"].append({"id": rec["debate"], "round": rnd, "a": x, "b": y, "winner": rec["winner"],
                         "verdict": a.file, "synthesis": None, "proposed_synthesis": rec.get("synthesis"),
                         "ratings": {x: [round(ra, 2), round(na, 2)], y: [round(rb, 2), round(nb, 2)]},
                         "when": ST.now(), "seq": ST.tick(st)})
    ST.log(d, st, f"debate {rec['debate']}: {rec['winner']} wins; {x} {ra:.0f}->{na:.0f}, {y} {rb:.0f}->{nb:.0f}"
           + ("; synthesis proposed: " + rec["synthesis"]["title"] if rec.get("synthesis") else ""))
    ST.save(d, st)
    print(f"{rec['debate']}: winner {rec['winner']}; {x} {na:.0f}, {y} {nb:.0f}"
          + (f"; synthesis proposed ({rec['synthesis']['title']})" if rec.get("synthesis") else ""))
    return 0


def synthesis_parent(st, cfg, did, idea_id):
    """The recorded debate a synthesis idea comes from; refuses a debate with no proposal or one already used."""
    if not did:
        ST.die("a synthesis idea names the debate whose referee proposed it: --debate <debate id>")
    rec = next((x for x in tour(st)["debates"] if x["id"] == did), None)
    if rec is None:
        ST.die(f"debate {did} has no recorded verdict")
    if not rec.get("proposed_synthesis"):
        ST.die(f"the referee of {did} proposed no synthesis")
    if rec.get("synthesis"):
        ST.die(f"the synthesis of {did} is already registered as {rec['synthesis']}")
    n = len([i for i, x in ST.live_ideas(st).items() if x["source"] == "synthesis"])
    if n >= cfg.get("max_synthesis", 2):
        ST.die(f"the pool already holds {n} synthesis idea(s) (max_synthesis = {cfg.get('max_synthesis', 2)})")
    return rec


def admit_synthesis(st, rec, idea_id):
    t = tour(st)
    rec["synthesis"] = idea_id
    t["ratings"][idea_id] = (t["ratings"][rec["a"]] + t["ratings"][rec["b"]]) / 2.0


def cmd_status(a):
    d, st, cfg = ST.load(a.session)
    ensure_ratings(st, cfg)
    t = tour(st)
    if a.json:
        print(json.dumps({"status": status(st, cfg), "ladder": [{"id": i, "elo": round(t["ratings"][i], 1)}
                                                                for i in ladder(st)],
                          "rounds": t["rounds"], "debates": t["debates"],
                          "open": [{"debate": x[0], "round": x[1], "a": x[2], "b": x[3], "folder": folder(cfg, x[0])}
                                   for x in open_debates(st)]}, indent=2, ensure_ascii=False))
        return 0
    print(f"tournament: {status(st, cfg)}; {len(t['rounds'])}/{cfg.get('debate_rounds', 3)} rounds, "
          f"{len(t['debates'])} debate(s) recorded")
    for k, i in enumerate(ladder(st), 1):
        w = sum(1 for x in t["debates"] if x["winner"] == i)
        g = sum(1 for x in t["debates"] if i in (x["a"], x["b"]))
        print(f"  {k}. {i:<8} elo {t['ratings'][i]:7.1f}  {w}/{g} won  ({st['ideas'][i]['source']})")
    for did, rnd, x, y in open_debates(st):
        print(f"  open: {did} -> {folder(cfg, did)}/")
    return 0


def add_parsers(sub):
    import argparse
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the working directory)")
    top = sub.add_parser("tourney", help="the idea tournament: pair, status", description=__doc__,
                         formatter_class=argparse.RawDescriptionHelpFormatter)
    ts = top.add_subparsers(dest="tourney_cmd", metavar="<subcommand>")
    ts.required = True
    p = ts.add_parser("pair", parents=[common], help="pair the next round by Elo (Swiss, no rematches)")
    p.set_defaults(fn=cmd_pair)
    p = ts.add_parser("status", parents=[common], help="the ladder, the rounds and the open debates")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_status)
    top = sub.add_parser("debate", help="record a debate verdict", description=__doc__,
                         formatter_class=argparse.RawDescriptionHelpFormatter)
    ds = top.add_subparsers(dest="debate_cmd", metavar="<subcommand>")
    ds.required = True
    p = ds.add_parser("record", parents=[common], help="record the referee's verdict.json and update the ratings")
    p.add_argument("--file", required=True)
    p.set_defaults(fn=cmd_record)
