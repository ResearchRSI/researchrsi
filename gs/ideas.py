"""Idea generation bookkeeping: `researchrsi ideas ...`. Standard library only.

Files in the idea folder (research/ideas/<slug>/):
  brief.md         mode, depth, problem, constraints, criteria weights, log of changed decisions
  evidence.csv     one row per piece of evidence: id,type,statement,source,location,basis,round
                   (round: the Limitation Extractor round that added the row; empty for rows added outside the loop)
  limitations.csv  the Limitation Verifier's verdict per round: round,sufficient,reason,missing,checked
  limitations/     JSON copies for gs/state.py: round-N.json {"round", "limitations": [rows of rounds 1..N]}
                   after each `add`, and verify-N.json {"round", "verdict": sufficient|insufficient, "reason",
                   "feedback"} after each `verify` (`researchrsi limitations extract --file` / `verify --evidence`)
  candidates.csv   the divergent pool: id,title,move,evidence,status,reason[,novelty,closest]
  baseline.md      incremental mode only: the baseline(s), weaknesses, reproduction status
  probes/          quick prior-work probes: <candidate id>-q<n>.jsonl from `researchrsi lit search`
  cards/<id>.md    idea cards: front matter (key: value lines between '---') and fixed '## ' sections
  ranking.md       from `researchrsi ideas rank --by weighted`

Limitation loop (ScientistTwo Sec. 3.1). The Limitation Extractor adds rows for round N with
`limitations add --round N`; the Limitation Verifier then records `limitations verify --round N --sufficient yes|no`.
"no" names what is missing and opens round N+1. The loop closes at the first "yes" or after the cap, which is the
session's `max_limitation_rounds` (default 16, App. A.2) unless --max-rounds overrides it.

Card front matter used by the loop, besides id, title, mode, move, status, evidence and the five 1-5 scores:
  source: initial | seed | evolved  (default seed; initial is h0; initial and seed form the seed pool H0)
  novelty: <status>                 unchecked, probe-clear, probe-overlap, already-done, checked-novel, checked-partial
  novelty_score: 1-5                written by `researchrsi novelty apply` (the Novelty Checker's score); 5 is most novel
  novelty_report: <path>            written by `researchrsi novelty apply`
  evolved_from: H2=Good; H5=Bad     evolved cards only: the execution traces the idea came from, as
                                    <idea id>=<final label>, labels Good or Bad (ScientistTwo Sec. 3.3)

Subcommands
  init         create the folder with templates (never overwrites existing files)
  limitations  add | verify | status: the Limitation Extractor and Verifier loop
  probes       print hits of probes or any search file (title, year, venue, key, abstract), deduplicated
  check        consistency gate: fields, values, links between files, sections, pool diversity, the limitation
               loop, novelty scores and evolution traces; exit 1 on problems
  dedupe       most similar pairs in the pool and among cards, and candidates citing the same evidence
  rank         the seed pool sorted by descending novelty score (ScientistTwo Sec. 3.1), --json for gs/state.py;
               --by weighted gives the Pareto front, weighted ranking, stability and portfolio -> ranking.md

Run `researchrsi ideas <subcommand> -h` for options.
"""
import csv
import datetime
import glob
import json
import math
import os
import random
import re
import sys
from collections import Counter, OrderedDict

from . import lit_config

MODES = ("original", "incremental")
DEPTHS = ("quick", "standard", "deep")
MOVES = ("overturn-assumption", "fix-weakness", "change-regime", "transfer", "unify", "remove-component",
         "new-evaluation", "explain-phenomenon", "efficiency", "new-constraint", "other")
ANALYSIS_MOVES = ("new-evaluation", "explain-phenomenon")  # propose no change to a baseline by themselves
EVIDENCE_TYPES = ("limitation", "failure", "assumption", "conflict", "open-problem", "negative-result",
                  "evaluation-gap", "trend", "observation")
BASIS = ("stated", "shown", "inferred")
CAND_STATUS = ("keep", "drop", "developed")
CARD_STATUS = ("developed", "shortlisted", "dropped", "handed-off")
PROBED = ("probe-clear", "probe-overlap", "already-done")
NOVELTY = ("unchecked",) + PROBED + ("checked-novel", "checked-partial")
CHECKED = ("checked-novel", "checked-partial")  # written only by `researchrsi novelty apply`, with a report
IDEA_SOURCES = ("initial", "seed", "evolved", "synthesis")  # initial is h0; initial and seed form the seed pool H0;
# synthesis: a debate referee's merge of two ideas (scientist mode), also in the pool
TRACE_LABELS = ("Good", "Bad")
EVIDENCE_FIELDS = ["id", "type", "statement", "source", "location", "basis", "round"]
VERIFY_FIELDS = ["round", "sufficient", "reason", "missing", "checked"]
CRITERIA = ("significance", "originality", "feasibility", "testability", "fit")
REPRO_STATUS = ("not started", "code inspected", "checkpoint evaluated", "running", "partially reproduced",
                "reproduced within tolerance", "not reproduced")
PLACEHOLDER = r"<[A-Za-z][^<>\n]{2,}>"
SECTIONS = ("Hypothesis", "Motivation", "Mechanism", "Closest prior work", "Minimal experiment",
            "Kill criterion", "Strongest objection", "What we learn either way", "Scores", "Next step")
QUICK_SECTIONS = ("Hypothesis", "Closest prior work", "Minimal experiment", "Kill criterion", "Scores")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def show(path):
    return os.path.normpath(path)


def read_text(path):
    with open(path, encoding="utf-8-sig") as f:  # tolerate a BOM (some Windows editors write one)
        return f.read()


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_jsonl(path):
    out = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return out


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def ids_of(cell, seps=";,"):
    return [x.strip() for x in re.split(f"[{seps}]", cell or "") if x.strip()]


def has_number(text):
    return bool(re.search(r"\d", text or ""))


# ---------------------------------------------------------------- cards

def parse_card(path):
    """Front matter between '---' lines (key: value), then '## Section' blocks. has_fm is False when the
    file has no front matter (not a card)."""
    text = read_text(path)
    meta, body, dup = OrderedDict(), text, []
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n(.*)$", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            kv = re.match(r"^\s*([A-Za-z_]+)\s*:\s*(.*?)\s*$", line)
            if kv:
                k = kv.group(1).lower()
                if k in meta:
                    dup.append(k)
                v = kv.group(2).strip().strip('"')
                meta[k] = v.lower() if k in ("mode", "move", "status", "novelty") else v
        body = m.group(2)
    sections, cur = OrderedDict(), None
    for line in body.splitlines():
        h = re.match(r"^##\s+(.+?)\s*$", line)
        if h:
            cur = h.group(1)
            sections[cur] = []
        elif cur:
            sections[cur].append(line)
    sections = {k: "\n".join(v).strip() for k, v in sections.items()}
    return meta, sections, dup, bool(m)


def load_cards(d):
    """(cards by id, problems): duplicate ids and files without front matter are reported, not loaded."""
    cards, problems, warnings = OrderedDict(), [], []
    for p in sorted(glob.glob(os.path.join(d, "cards", "*.md"))):
        meta, sections, dup, has_fm = parse_card(p)
        name = os.path.basename(p)
        if not has_fm:
            problems.append(f"{name}: not a card (no front matter between '---' lines); move it out of cards/")
            continue
        stem = os.path.splitext(name)[0]
        cid = meta.get("id") or stem
        if cid in cards:
            problems.append(f"{name}: id {cid} is already used by {os.path.basename(cards[cid]['path'])}")
            continue
        if meta.get("id") and meta["id"] != stem:
            warnings.append(f"{name}: id {meta['id']} differs from the file name")
        cards[cid] = {"path": p, "meta": meta, "sections": sections, "dup": dup}
    return cards, problems, warnings


def scores_of(meta):
    return {c: int(meta[c]) for c in CRITERIA if re.fullmatch(r"[1-5]", meta.get(c, ""))}


def read_brief(d):
    """modes and depths found (lists, lower-cased) and criteria weights."""
    modes, depths, weights = [], [], {}
    p = os.path.join(d, "brief.md")
    if os.path.exists(p):
        for line in read_text(p).splitlines():
            m = re.match(r"^\s*[-*]?\s*mode\s*:\s*(.*?)\s*$", line, re.I)
            if m:
                modes.append(m.group(1).lower())
            m = re.match(r"^\s*[-*]?\s*depth\s*:\s*(.*?)\s*$", line, re.I)
            if m:
                depths.append(m.group(1).lower())
            m = re.match(r"^\s*[-*]?\s*weight[_ ](\w+)\s*:\s*([0-9.]+)", line, re.I)
            if m and m.group(1).lower() in CRITERIA:
                weights[m.group(1).lower()] = float(m.group(2))
    return modes, depths, weights


def research_root(d):
    """Nearest ancestor folder named 'research' (where `researchrsi lit` and `researchrsi fetch` write by default)."""
    cur = os.path.abspath(d)
    while True:
        if os.path.basename(cur).lower() == "research":
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def known_sources(d):
    """(identifiers of retrieved papers, folder scanned): research/papers/<slug> folders (slug, doi, arxiv),
    and key/doi/arxiv of every record in .jsonl and records.csv files under research/ (or under the idea
    folder only, when it is not inside a research/ folder)."""
    root = research_root(d) or os.path.abspath(d)
    known = set()

    def add(r):
        for k in ("key", "doi", "arxiv", "s2_id", "openalex"):
            v = str(r.get(k) or "").strip().lower()
            if v:
                known.add(v)
                if k in ("doi", "arxiv"):
                    known.add(f"{k}:{v}")
    for mp in glob.glob(os.path.join(root, "papers", "*", "meta.json")):
        known.add(os.path.basename(os.path.dirname(mp)).lower())
        try:
            add(json.loads(read_text(mp)).get("metadata") or {})
        except (OSError, ValueError):
            pass
    for jp in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        for r in read_jsonl(jp):
            add(r if "key" in r or "doi" in r else (r.get("match") or {}))
    for cp in glob.glob(os.path.join(root, "**", "records.csv"), recursive=True):
        for r in read_csv(cp):
            add(r)
    return known, root


def probe_files(d, ids):
    return [p for i in ids if i for p in glob.glob(os.path.join(d, "probes", f"{i}-q*.jsonl"))]


def baselines(d):
    """One entry per '- baseline: <name>, <paper key>, ...' line of baseline.md: (name, aliases). The aliases
    are the name, the name without its parenthesis ("DoRA (Weight-Decomposed ...)" -> "DoRA") and the paper key."""
    p = os.path.join(d, "baseline.md")
    out = []
    if os.path.exists(p):
        for line in re.findall(r"^\s*-\s*baseline\s*:\s*(.+?)\s*$", read_text(p), re.M | re.I):
            parts = [x.strip() for x in line.split(",")]
            if re.search(PLACEHOLDER, parts[0]):
                continue
            short = re.sub(r"\s*\(.*?\)", "", parts[0]).strip()
            key = re.match(r"[\w.:/-]*", parts[1]).group(0) if len(parts) > 1 else ""
            out.append((parts[0], {x.lower() for x in (parts[0], short, key) if len(x) > 1}))
    return out


def names_baseline(value, base):
    """True when a card's 'baseline:' value contains one of the aliases as a whole word."""
    return any(re.search(rf"(?<![\w-]){re.escape(al)}(?![\w-])", value.lower()) for _, als in base for al in als)


# ---------------------------------------------------------------- init

BRIEF = """# Brief: {slug}

- mode: {mode}
- depth: {depth}
- problem: <the field, task or baseline in one or two sentences>
- why now: <what changed or what the user noticed>
- field trend: <is the area heating up or cooling down: papers per year from the search, close hits from the last 12 months>
- constraints: <compute (GPU type x hours), data access, time to first result, skills, team size>
- target: <venue or deliverable, and by when>
- taste: <papers the user admires or wishes they had written; the result they would be proud of>
- interests and exclusions: <directions the user wants or rules out>
- ideas the user brought: <their own candidates and the ids they got in candidates.csv, or none>
- success looks like: <what a good idea must make possible>
- assumptions made: <anything you assumed instead of asking, and why you could not ask>

## Criteria weights (1 = normal; raise what matters most for this user)
- weight_significance: 1
- weight_originality: 1
- weight_feasibility: 1
- weight_testability: 1
- weight_fit: 1

## Sources used
<existing searches, paper cards, surveys; new searches run for this brief>

## Log
<one line per decision changed later: date, what changed, why (weights, scope, a card dropped after the user's reply)>
"""

BASELINE = """# Baseline dossier

One block per baseline; a card's `baseline:` names one of them.

- baseline: <name>, <paper key>, <code URL>
- why this baseline: <strong, current, widely used, reproducible: with evidence ids>
- stronger alternatives checked: <search run id(s) looking for newer or stronger methods, and the result>
- reported results to reproduce: <dataset, metric, number, location in the paper: on the benchmark the ideas will use>
- tolerance: <what counts as reproduced, decided before running, and why>
- status: not started

## Known weaknesses
| id | weakness | evidence ids | how it shows (setting, metric) |
|---|---|---|---|

## Reproduction log
<our numbers vs reported, once runs exist>
"""


def cmd_init(a):
    d = a.dir
    os.makedirs(os.path.join(d, "cards"), exist_ok=True)
    os.makedirs(os.path.join(d, "probes"), exist_ok=True)
    made = []
    files = {"brief.md": BRIEF.format(slug=os.path.basename(os.path.normpath(d)), mode=a.mode, depth=a.depth),
             "evidence.csv": ",".join(EVIDENCE_FIELDS) + "\n",
             "candidates.csv": "id,title,move,evidence,status,reason,novelty,closest\n"}
    if a.mode == "incremental":
        files["baseline.md"] = BASELINE
    for name, text in files.items():
        p = os.path.join(d, name)
        if not os.path.exists(p):
            write_text(p, text)
            made.append(name)
    log(f"{show(d)}: created {', '.join(made) or 'nothing (all files exist)'}; "
        f"probes go in {show(os.path.join(d, 'probes'))}, cards in {show(os.path.join(d, 'cards'))}")
    return 0


# ---------------------------------------------------------------- probes

def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def cmd_probes(a):
    pattern = f"{a.id}-*.jsonl" if a.id else "*.jsonl"
    files = a.files or sorted(glob.glob(os.path.join(a.dir, "probes", pattern)))
    if not files:
        sys.exit(f"no probe files {pattern} in {show(os.path.join(a.dir, 'probes'))}")
    seen, hits = {}, []
    for p in files:
        for r in (read_csv(p) if p.endswith(".csv") else read_jsonl(p)):
            t = norm_title(r.get("title"))
            if not t:
                continue
            q = os.path.splitext(os.path.basename(p))[0]
            if t in seen:
                seen[t]["queries"].add(q)
                continue
            r["queries"] = {q}
            seen[t] = r
            hits.append(r)
    words = sorted({w.lower() for w in a.grep or [] if w.strip()})
    if words:
        hits = [h for h in hits
                if any(w in f"{h.get('title', '')} {h.get('abstract') or ''}".lower() for w in words)]
    years = Counter(str(h.get("year") or "?") for h in hits)
    print(f"{len(hits)} distinct papers from {len(files)} file(s)" + (f" matching any of {words}" if words else ""))
    print("per year: " + ", ".join(f"{y}: {n}" for y, n in sorted(years.items(), reverse=True)[:8]) + "\n")
    for h in hits[:a.top]:
        key = h.get("doi") and f"doi:{h['doi']}" or h.get("arxiv") and f"arxiv:{h['arxiv']}" or h.get("key", "")
        print(f"- {h.get('title')} ({h.get('year', '?')}; {(h.get('venue') or '')[:60]}) {key}  "
              f"[found by {', '.join(sorted(h['queries']))}]")
        ab = re.sub(r"\s+", " ", h.get("abstract") or "").strip()
        print(f"  {ab[:a.chars]}{'...' if len(ab) > a.chars else ''}" if ab else "  (no abstract)")
    return 0


# ---------------------------------------------------------------- check

def check_probe_claim(where, ids, novelty, closest, d, retrieved, problems):
    """A probe status must rest on retrieved text. probe-clear needs probe files. Overlap claims must name the
    closest work, and need probe files unless every closest key is a paper already retrieved (found while
    reading, or by another candidate's probe)."""
    if novelty not in PROBED:
        return
    probed = bool(probe_files(d, ids))
    ids = [i for i in ids if i]
    if novelty == "probe-clear":
        if not probed:
            problems.append(f"{where}: novelty probe-clear but no probe file probes/<id>-q*.jsonl for {ids}")
    elif not closest:
        problems.append(f"{where}: novelty {novelty} needs 'closest' (paper keys of the overlapping work)")
    elif not probed and not all(k.lower() in retrieved for k in closest):
        problems.append(f"{where}: novelty {novelty} but no probe file probes/<id>-q*.jsonl for {ids}, and "
                        f"'closest' {closest} is not all among the retrieved papers")


def cmd_check(a):
    d, problems, warnings = a.dir, [], []
    modes, depths, _ = read_brief(d)
    mode = modes[0] if len(modes) == 1 and modes[0] in MODES else None
    depth = depths[0] if len(depths) == 1 and depths[0] in DEPTHS else "standard"
    if not os.path.exists(os.path.join(d, "brief.md")):
        problems.append("brief.md is missing (run init)")
    else:
        if mode is None:
            problems.append(f"brief.md: needs exactly one line '- mode: original' or '- mode: incremental' (found {modes})")
        if depths and (len(depths) != 1 or depths[0] not in DEPTHS):
            problems.append(f"brief.md: '- depth:' must be one of {DEPTHS} (found {depths})")

    known, scanned = known_sources(d)
    ev_path = os.path.join(d, "evidence.csv")
    ev = OrderedDict()
    if not os.path.exists(ev_path):
        problems.append("evidence.csv is missing")
    else:
        for i, r in enumerate(read_csv(ev_path), 2):
            rid = (r.get("id") or "").strip()
            if not rid:
                problems.append(f"evidence.csv line {i}: empty id")
                continue
            if rid in ev:
                problems.append(f"evidence.csv line {i}: duplicate id {rid}")
            ev[rid] = r
            basis = (r.get("basis") or "").strip()
            if (r.get("type") or "").strip() not in EVIDENCE_TYPES:
                problems.append(f"evidence {rid}: type {r.get('type')!r} not in {EVIDENCE_TYPES}")
            if basis not in BASIS:
                problems.append(f"evidence {rid}: basis {r.get('basis')!r} not in {BASIS}")
            if not (r.get("statement") or "").strip():
                problems.append(f"evidence {rid}: empty statement")
            if basis in ("stated", "shown") and not (r.get("source") or "").strip():
                problems.append(f"evidence {rid}: a {basis} item needs a source (paper key, doi:, arxiv:)")
            if basis in ("stated", "shown") and not (r.get("location") or "").strip():
                warnings.append(f"evidence {rid}: no location (Sec, Tab, Fig, abstract) for a {basis} item")
        if not ev:
            problems.append("evidence.csv has no rows")
        srcs = {s for r in ev.values() for s in ids_of(r.get("source"), ";")}
        # URLs (code repository issues, documentation) are locations a reader can open, not paper keys.
        unknown = sorted(x for x in srcs if x.lower() not in known and not re.match(r"https?://", x, re.I))
        if unknown:
            warnings.append(f"evidence sources not found among retrieved papers under {show(scanned)}: "
                            f"{unknown[:10]}. Fetch or search them, or fix the key")
        if ev and len(srcs) < 3:
            warnings.append(f"evidence comes from {len(srcs)} source(s): ideas grounded in so few papers are fragile")

    cards, card_problems, card_warnings = load_cards(d)
    problems += card_problems
    warnings += card_warnings
    live = {cid: c for cid, c in cards.items() if c["meta"].get("status") != "dropped"}
    card_of_cand = {}
    for cid, c in cards.items():
        if c["meta"].get("candidate"):
            card_of_cand.setdefault(c["meta"]["candidate"], []).append(cid)

    cand_path = os.path.join(d, "candidates.csv")
    cands = OrderedDict()
    if os.path.exists(cand_path):
        for i, r in enumerate(read_csv(cand_path), 2):
            cid = (r.get("id") or "").strip()
            if not cid or cid in cands:
                problems.append(f"candidates.csv line {i}: empty or duplicate id {cid!r}")
                continue
            cands[cid] = r
        if not cands:
            problems.append("candidates.csv has no rows: record the divergent pool")
        for cid, r in cands.items():
            if (r.get("move") or "").strip() not in MOVES:
                problems.append(f"candidate {cid}: move {r.get('move')!r} not in {MOVES}")
            st = (r.get("status") or "").strip()
            if st not in CAND_STATUS and not st.startswith("merged:"):
                problems.append(f"candidate {cid}: status {st!r} not in {CAND_STATUS} or merged:<id>")
            if (st == "drop" or st.startswith("merged:")) and not (r.get("reason") or "").strip():
                problems.append(f"candidate {cid}: {st} needs a reason")
            if st.startswith("merged:"):
                target = st.split(":", 1)[1].strip()
                if target not in cands or target == cid:
                    problems.append(f"candidate {cid}: merged into {target!r}, which is not another candidate")
            if st == "developed" and cid not in card_of_cand:
                problems.append(f"candidate {cid}: status developed but no card has 'candidate: {cid}'")
            nov = (r.get("novelty") or "").strip().lower()
            if nov:
                if nov not in ("unchecked",) + PROBED:
                    problems.append(f"candidate {cid}: novelty {nov!r} not in {('unchecked',) + PROBED}")
                close = ids_of(r.get("closest"), ";")
                check_probe_claim(f"candidate {cid}", [cid], nov, close, d, known, problems)
                stray = [k for k in close if k.lower() not in known]
                if stray:
                    warnings.append(f"candidate {cid}: closest work {stray} appears in no retrieved file (use paper "
                                    "keys, doi:... or arxiv:..., separated by ';')")
            for e in ids_of(r.get("evidence")):
                if e not in ev:
                    problems.append(f"candidate {cid}: evidence id {e} is not in evidence.csv")
        if cands:
            moves = Counter((r.get("move") or "").strip() for r in cands.values())
            top_move, top_n = moves.most_common(1)[0]
            if len(cands) >= 10 and len(moves) < 4:
                warnings.append(f"the pool uses only {len(moves)} kinds of move ({dict(moves)}): widen it")
            if len(cands) >= 10 and top_n / len(cands) > 0.5:
                warnings.append(f"{top_n} of {len(cands)} candidates use '{top_move}': the pool is narrow")
            no_ev = [c for c, r in cands.items() if not ids_of(r.get("evidence"))]
            if no_ev:
                warnings.append(f"{len(no_ev)} candidates cite no evidence: {no_ev[:8]}")
    else:
        problems.append("candidates.csv is missing (the divergent pool must be recorded)")

    ev_sources = {s.lower() for r in ev.values() for s in ids_of(r.get("source"), ";")}
    base = baselines(d)
    bnames = [n for n, _ in base]

    if not live:
        problems.append("no live idea cards: develop at least one (cards/<id>.md)")
    sections_needed = QUICK_SECTIONS if depth == "quick" else SECTIONS
    for cid, c in cards.items():
        m, s, where = c["meta"], c["sections"], os.path.basename(c["path"])
        if c["dup"]:
            problems.append(f"{where}: front matter repeats {sorted(set(c['dup']))}")
        for k in ("id", "title", "mode", "move", "status", "novelty", "evidence"):
            if not m.get(k):
                problems.append(f"{where}: front matter lacks '{k}'")
        if m.get("mode") and m["mode"] not in MODES:
            problems.append(f"{where}: mode {m['mode']!r} not in {MODES}")
        if mode and m.get("mode") in MODES and m["mode"] != mode:
            warnings.append(f"{where}: mode {m['mode']} differs from brief.md ({mode})")
        if m.get("move") and m["move"] not in MOVES:
            problems.append(f"{where}: move {m['move']!r} not in {MOVES}")
        st, nov = m.get("status"), m.get("novelty")
        if st and st not in CARD_STATUS:
            problems.append(f"{where}: status {st!r} not in {CARD_STATUS}")
        if nov and nov not in NOVELTY:
            problems.append(f"{where}: novelty {nov!r} not in {NOVELTY}")
        if nov == "already-done" and st == "handed-off":
            warnings.append(f"{where}: novelty already-done from novelty-check: the user decides whether to drop "
                            "(researchrsi novelty apply --drop), replicate with a purpose, or reshape in a new card")
        elif nov == "already-done" and st != "dropped":
            problems.append(f"{where}: novelty already-done: drop the card, or reshape the idea in a new card")
        closest = ids_of(m.get("closest"), ";")
        if st != "dropped":
            check_probe_claim(where, [m.get("candidate"), cid], nov, closest, d, known, problems)
            if nov == "probe-clear":
                # A developed idea needs 2 to 3 queries in different vocabulary before probe-clear means much.
                files = sorted({os.path.basename(p) for p in probe_files(d, [m.get("candidate"), cid])})
                if len(files) == 1:
                    warnings.append(f"{where}: probe-clear rests on one probe query ({files[0]}); run a second "
                                    "query in different vocabulary before developing the idea")
        if nov in CHECKED:
            rep = m.get("novelty_report", "")
            if not rep or not (os.path.exists(os.path.join(d, rep)) or os.path.exists(rep)):
                problems.append(f"{where}: novelty {nov} is set only by `researchrsi novelty apply`, with 'novelty_report:' "
                                f"pointing to its report (not found: {rep!r})")
            # novelty-check rewrites the front matter, not the body: a card whose text still reports the old probe
            # contradicts its own verdict.
            said = s.get("Closest prior work", "").lower()
            named = [k for k in closest if k.lower() in said or k.split(":", 1)[-1].lower() in said]
            if st != "dropped" and not named and not (rep and rep.lower() in said):
                warnings.append(f"{where}: novelty {nov}, but 'Closest prior work' names none of the papers in "
                                "'closest' nor the novelty report: rewrite the section from the report")
        if m.get("candidate") and cands:
            cs = (cands.get(m["candidate"]) or {}).get("status", "").strip()
            if m["candidate"] not in cands:
                problems.append(f"{where}: candidate {m['candidate']} is not in candidates.csv")
            elif cs != "developed":
                problems.append(f"{where}: its candidate {m['candidate']} has status {cs!r}, expected developed")
        refs = ids_of(m.get("evidence"))
        missing = [e for e in refs if e not in ev]
        if missing:
            problems.append(f"{where}: evidence ids not in evidence.csv: {missing}")
        if refs and not missing and all((ev[e].get("basis") or "").strip() == "inferred" for e in refs):
            warnings.append(f"{where}: rests only on inferred evidence: find a stated or shown source")
        unknown_closest = [k for k in closest if k.lower() not in known and k.lower() not in ev_sources]
        if unknown_closest:
            warnings.append(f"{where}: closest work {unknown_closest} appears in no retrieved file or evidence source "
                            "(use paper keys, doi:... or arxiv:..., separated by ';')")
        if m.get("mode") == "incremental":
            if not m.get("baseline"):
                problems.append(f"{where}: incremental idea needs 'baseline:' in the front matter")
            elif base and not names_baseline(m["baseline"], base):
                problems.append(f"{where}: baseline {m['baseline']!r} names none of the baselines in baseline.md "
                                f"({bnames}) by name or paper key; add a block for it there")
            if not os.path.exists(os.path.join(d, "baseline.md")):
                problems.append(f"{where}: incremental idea but baseline.md is missing")
            if m.get("move") in ANALYSIS_MOVES and m.get("side_study", "").lower() != "yes" and st != "dropped":
                warnings.append(f"{where}: a {m['move']} card proposes no change to the baseline: say in the "
                                "Hypothesis what change it leads to, or mark 'side_study: yes' (it then does not "
                                "count as an incremental contribution)")
        if st == "dropped":
            if not m.get("reason"):
                problems.append(f"{where}: dropped card needs 'reason:'")
            continue
        for sec in sections_needed:
            txt = s.get(sec, "")
            # A section of only placeholders ("<...>") and empty "Label:" lines is not filled in.
            filled = re.sub(PLACEHOLDER, "", txt)
            filled = re.sub(r"^\s*-?\s*[\w ]{0,40}:\s*$", "", filled, flags=re.M).strip()
            if not filled:
                problems.append(f"{where}: section '{sec}' is missing or still a placeholder")
            elif re.search(PLACEHOLDER, txt):
                warnings.append(f"{where}: section '{sec}' still contains template placeholders <...>")
        if m.get("mode") == "incremental" and not re.search(r"reproduc", s.get("Minimal experiment", ""), re.I):
            problems.append(f"{where}: incremental idea: 'Minimal experiment' must start by reproducing the baseline "
                            "on the benchmark it uses")
        for sec in ("Minimal experiment", "Kill criterion"):
            if s.get(sec) and not has_number(s[sec]):
                warnings.append(f"{where}: '{sec}' has no numbers (effect size, threshold, budget, seeds)")
        sc = scores_of(m)
        if len(sc) < len(CRITERIA):
            problems.append(f"{where}: scores 1-5 needed for {[c for c in CRITERIA if c not in sc]}")
        undocumented = [c for c in CRITERIA if not re.search(rf"\b{c}\b", s.get("Scores", ""), re.I)]
        if undocumented:
            problems.append(f"{where}: 'Scores' section gives no reason for {undocumented}")
        if nov == "unchecked" and sc.get("originality", 0) >= 4:
            warnings.append(f"{where}: originality scored {sc['originality']} but no prior-work probe was run")
    if len(live) >= 3:
        moves = Counter(c["meta"].get("move") for c in live.values())
        if len(moves) == 1:
            warnings.append(f"all live cards use the same move ({next(iter(moves))})")

    if mode == "incremental" or any(c["meta"].get("mode") == "incremental" for c in live.values()):
        bp = os.path.join(d, "baseline.md")
        if os.path.exists(bp):
            text = read_text(bp)
            stat = re.findall(r"^\s*-?\s*status\s*:\s*(.*?)\s*$", text, re.M | re.I)
            n_base = max(1, len(bnames))
            if len(stat) != n_base or any(x.lower() not in REPRO_STATUS for x in stat):
                problems.append(f"baseline.md: needs one '- status:' line per baseline ({n_base}), each one of "
                                f"{REPRO_STATUS} (found {stat})")
            alt = re.findall(r"^\s*-\s*stronger alternatives checked\s*:\s*(.*?)\s*$", text, re.M | re.I)
            if not alt or any(not x or x.lower() in ("no", "none") or re.fullmatch(PLACEHOLDER, x) for x in alt):
                warnings.append("baseline.md: 'stronger alternatives checked' is missing or 'no': search for newer or "
                                "stronger methods before committing to the baseline")
        elif mode == "incremental":
            problems.append("baseline.md is missing (incremental mode)")

    lp, lw = limitation_problems(d, limitation_cap(a, d))
    problems += lp
    warnings += lw
    tp, tw = card_loop_problems(d, cards, getattr(a, "session", None))
    problems += tp
    warnings += tw

    for p in problems:
        print(f"PROBLEM {p}")
    for w in warnings:
        print(f"WARNING {w}")
    print(f"{len(ev)} evidence items, {len(cands)} candidates, {len(cards)} cards ({len(live)} live), depth {depth}: "
          f"{len(problems)} problems, {len(warnings)} warnings")
    return 1 if problems else 0


# ---------------------------------------------------------------- dedupe

STOP = set("""a an and are as at be by can do does for from has have how if in into is it its of on or our so
than that the their then there these this to under using via was we what when which while with without
new novel method approach model models learning based use improve improving better towards test whether
same each per all any more most less only""".split())


def stem(w):
    for suf in ("ization", "isation", "ations", "ation", "ings", "ing", "ness", "ies", "ied", "ers", "er",
                "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[:-len(suf)]
    return w


def words(text):
    return {stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and len(w) > 2}


def make_similarity(items):
    """Pairwise score for one group: overlap of content words weighted by rarity within the group
    (words most items share, like the field's name, count little), blended with the overlap of
    cited evidence ids. Returns f(i, j) on item indexes."""
    df = Counter(w for _, _, (ws, _) in items for w in ws)
    idf = {w: math.log((len(items) + 1) / (c + 0.5)) for w, c in df.items()}

    def wsum(ws):
        return sum(idf[w] for w in ws)

    def f(i, j):
        (wa, ea), (wb, eb) = items[i][2], items[j][2]
        lo = min(wsum(wa), wsum(wb)) if wa and wb else 0.0
        sw = wsum(wa & wb) / lo if lo > 0 else 0.0
        se = len(ea & eb) / min(len(ea), len(eb)) if ea and eb else 0.0
        return 0.6 * sw + 0.4 * se
    return f


def cmd_dedupe(a):
    d, groups = a.dir, {"candidate": [], "card": []}
    cand_path = os.path.join(d, "candidates.csv")
    if os.path.exists(cand_path):
        for r in read_csv(cand_path):
            st = (r.get("status") or "").strip()
            if st in ("keep", "developed") or a.all:
                groups["candidate"].append((r["id"], r.get("title", ""), (words(r.get("title", "")),
                                                                         set(ids_of(r.get("evidence"))))))
    for cid, c in load_cards(d)[0].items():
        if c["meta"].get("status") != "dropped":
            s = c["sections"]
            text = " ".join([c["meta"].get("title", ""), s.get("Hypothesis", ""), s.get("Mechanism", "")])
            groups["card"].append((cid, c["meta"].get("title", ""),
                                   (words(text), set(ids_of(c["meta"].get("evidence"))))))
    for kind, items in groups.items():
        if len(items) < 2:
            continue
        f = make_similarity(items)
        pairs = sorted(((f(i, j), i, j) for i in range(len(items)) for j in range(i + 1, len(items))),
                       key=lambda x: -x[0])
        print(f"## {kind}s ({len(items)}): most similar pairs")
        for sim, i, j in pairs[:a.top]:
            flag = "  <-- check" if sim >= a.threshold else ""
            print(f"{sim:.2f}  {items[i][0]} ~ {items[j][0]}{flag}")
            print(f"      {items[i][1][:110]}")
            print(f"      {items[j][1][:110]}")
        two = [(items[i][0], items[j][0], sorted(items[i][2][1] & items[j][2][1]))
               for i in range(len(items)) for j in range(i + 1, len(items))
               if len(items[i][2][1] & items[j][2][1]) >= 2]
        if two:
            print()
            print(f"## {kind} pairs citing two or more of the same evidence rows (restatements are most likely here)")
            for x, y, e in two:
                print(f"- {x} ~ {y}: {', '.join(e)}")
        by_ev = OrderedDict()
        for k, _, (_, ev) in items:
            for e in sorted(ev):
                by_ev.setdefault(e, []).append(k)
        shared = [(e, ks) for e, ks in by_ev.items() if 2 <= len(ks) <= a.max_group]
        if shared:
            print()
            print(f"## {kind}s citing the same evidence row (same weakness or assumption)")
            for e, ks in sorted(shared, key=lambda x: -len(x[1])):
                print(f"- {e}: {', '.join(ks)}")
        print()
    print("This is a lexical aid: it ranks pairs to review, it does not decide. Duplicates phrased differently "
          "score low; read the pool grouped by the weakness or assumption each candidate targets and by its "
          "mechanism, and merge restatements with status merged:<id>.")
    return 0


# ---------------------------------------------------------------- rank

def cmd_rank_weighted(a):
    d = a.dir
    _, _, weights = read_brief(d)
    weights = {c: weights.get(c, 1.0) for c in CRITERIA}
    rows, skipped = [], []
    for cid, c in load_cards(d)[0].items():
        m = c["meta"]
        if m.get("status") == "dropped":
            continue
        sc = scores_of(m)
        if len(sc) < len(CRITERIA):
            skipped.append(f"{cid} (scores missing)")
        elif m.get("novelty") == "already-done":
            skipped.append(f"{cid} (already done)")
        else:
            rows.append((cid, m.get("title", ""), sc, m.get("novelty", ""), m.get("side_study", "").lower() == "yes"))
    if not rows:
        sys.exit("no scored live cards to rank (run check first)")
    n = len(rows)
    k = a.top if a.top else max(1, min(3, n - 1))

    def score(sc, w):
        return sum(w[c] * sc[c] for c in CRITERIA) / sum(w.values())

    dominated = {ri[0] for ri in rows for rj in rows
                 if rj is not ri and all(rj[2][c] >= ri[2][c] for c in CRITERIA)
                 and any(rj[2][c] > ri[2][c] for c in CRITERIA)}
    # Stability: share of random weightings (around the brief's) that rank each idea first or in the top k.
    # Ties share the credit, so identical score vectors never look decisive.
    rng = random.Random(a.seed)
    in_top, first = Counter(), Counter()
    for _ in range(a.draws):
        w = {c: weights[c] * rng.gammavariate(a.concentration, 1.0 / a.concentration) for c in CRITERIA}
        sc = {r[0]: round(score(r[2], w), 9) for r in rows}
        best = max(sc.values())
        winners = [i for i, v in sc.items() if v == best]
        for i in winners:
            first[i] += 1 / len(winners)
        cut = sorted(sc.values(), reverse=True)[k - 1]
        above = [i for i, v in sc.items() if v > cut]
        at = [i for i, v in sc.items() if v == cut]
        for i in above:
            in_top[i] += 1
        for i in at:
            in_top[i] += (k - len(above)) / len(at)
    ranked = sorted(rows, key=lambda r: (-score(r[2], weights), r[0]))
    same = Counter(tuple(r[2][c] for c in CRITERIA) for r in rows)
    lines = ["# Idea ranking", "",
             "Weights (brief.md): " + ", ".join(f"{c} {weights[c]:g}" for c in CRITERIA)
             + f". Stability over {a.draws} random weightings around these (gamma, concentration "
               f"{a.concentration:g}, seed {a.seed}): how often the idea ranks first, and how often in the top {k} "
               "(ties share the credit).", "",
             "| Rank | Id | Title | " + " | ".join(c[:4] for c in CRITERIA)
             + f" | Weighted | Pareto | First | Top {k} | Novelty |",
             "|---" * (len(CRITERIA) + 8) + "|"]
    for i, (cid, title, sc, nov, side) in enumerate(ranked, 1):
        t = (title if len(title) <= 60 else title[:57] + "...") + (" (side study)" if side else "")
        lines.append(f"| {i} | {cid} | {t} | " + " | ".join(str(sc[c]) for c in CRITERIA)
                     + f" | {score(sc, weights):.2f} | {'front' if cid not in dominated else 'dominated'} | "
                       f"{first[cid] / a.draws:.0%} | {in_top[cid] / a.draws:.0%} | {nov} |")
    front = [r for r in ranked if r[0] not in dominated]
    picks = OrderedDict()
    picks.setdefault(ranked[0][0], "best weighted score")
    for crit, label in (("significance", "highest significance on the front"),
                        ("originality", "highest originality on the front")):
        top = max(r[2][crit] for r in front)
        tied = [r for r in front if r[2][crit] == top]
        for r in tied:
            picks.setdefault(r[0], label + (" (tied)" if len(tied) > 1 else ""))
    if ranked[0][4] and any(not r[4] for r in ranked):  # a side study leads: also show the best real change
        picks.setdefault(next(r[0] for r in ranked if not r[4]), "best idea that changes the baseline")
    lines += ["", "## Portfolio to present", ""]
    lines += [f"- {cid}: {label} ({next(r[1] for r in rows if r[0] == cid)[:70]})" for cid, label in picks.items()]
    lean = [c for c in ("feasibility", "testability") if weights[c] > 1]
    lines += ["", "Present these as a choice between a safer and a more ambitious bet, not as a verdict. Small, cheap "
              "studies reach the top scores on feasibility and testability, so the weighted order leans toward them."
              + (f" The brief's weight above 1 on {' and '.join(lean)} strengthens this: check that an analysis-style "
                 "paper is what the user wants." if lean else "")]
    lines += ["", "Scores are 1-5 judgements with reasons in each card; the ranking is only as good as they are. "
              "A dominated idea has another idea at least as good on every criterion and better on at least one. "
              "When 'First' is split between ideas, the choice depends on how the criteria are weighed: ask the user."]
    tied = [v for v, c in same.items() if c > 1]
    if tied:
        lines.append(f"{sum(same[v] for v in tied)} ideas share identical score vectors: the scores do not "
                     "separate them; compare them directly.")
    if n <= k:
        lines.append(f"With {n} ranked ideas, top-{k} stability is uninformative; read 'First'.")
    if skipped:
        lines += ["", f"Not ranked: {', '.join(skipped)}"]
    write_text(os.path.join(d, "ranking.md"), "\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------- limitation loop (ScientistTwo Sec. 3.1)

def today():
    return datetime.date.today().isoformat()


def write_csv(path, fields, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def limitation_cap(a, d):
    return lit_config.setting("max_limitation_rounds", getattr(a, "max_rounds", None), getattr(a, "session", None),
                              start=d)


def loop_state(d, cap):
    """The limitation loop as files show it: rows per round, verdicts, and whether it is closed."""
    ev_path, ver_path = os.path.join(d, "evidence.csv"), os.path.join(d, "limitations.csv")
    rows = read_csv(ev_path) if os.path.exists(ev_path) else []
    verdicts = read_csv(ver_path) if os.path.exists(ver_path) else []
    per_round = Counter()
    for r in rows:
        rd = (r.get("round") or "").strip()
        if rd:
            per_round[rd] += 1
    last = 0
    for v in verdicts:
        if re.fullmatch(r"\d+", (v.get("round") or "").strip()):
            last = max(last, int(v["round"]))
    yes = [v for v in verdicts if (v.get("sufficient") or "").strip().lower() == "yes"]
    if yes:
        closed, why = True, f"sufficient at round {yes[0].get('round')}"
    elif last >= cap:
        closed, why = True, f"cap of {cap} rounds reached without a sufficient verdict"
    else:
        closed, why = False, ""
    return {"rows": rows, "verdicts": verdicts, "per_round": per_round, "last_verified": last,
            "open_round": None if closed else last + 1, "closed": closed, "why": why, "cap": cap,
            "used": bool(verdicts or per_round)}


def limitation_problems(d, cap):
    """Problems in the limitation loop's files (only when the loop is used in this folder)."""
    st = loop_state(d, cap)
    problems, warnings = [], []
    if not st["used"]:
        return problems, warnings
    seen = []
    for i, v in enumerate(st["verdicts"], 2):
        rd, suff = (v.get("round") or "").strip(), (v.get("sufficient") or "").strip().lower()
        if not re.fullmatch(r"\d+", rd):
            problems.append(f"limitations.csv line {i}: round {rd!r} is not a number")
            continue
        if int(rd) != len(seen) + 1:
            problems.append(f"limitations.csv line {i}: round {rd} out of order (expected {len(seen) + 1})")
        seen.append(int(rd))
        if suff not in ("yes", "no"):
            problems.append(f"limitations.csv line {i}: sufficient must be yes or no (found {suff!r})")
        if not (v.get("reason") or "").strip():
            problems.append(f"limitations.csv line {i}: the verifier's reason is empty")
        if suff == "no" and not (v.get("missing") or "").strip():
            problems.append(f"limitations.csv line {i}: an insufficient verdict must say what is missing")
        if not st["per_round"].get(rd):
            problems.append(f"limitations.csv line {i}: round {rd} was verified but evidence.csv has no row "
                            f"with round {rd}")
        if int(rd) > cap:
            problems.append(f"limitations.csv line {i}: round {rd} is beyond the cap of {cap} rounds")
    for rd in st["per_round"]:
        if not re.fullmatch(r"\d+", rd):
            problems.append(f"evidence.csv: round {rd!r} is not a number")
        elif st["open_round"] is None and int(rd) > st["last_verified"]:
            problems.append(f"evidence.csv: rows of round {rd} were added after the loop closed ({st['why']})")
        elif st["open_round"] is not None and int(rd) > st["open_round"]:
            problems.append(f"evidence.csv: rows of round {rd}, but the open round is {st['open_round']}")
    if not st["closed"]:
        nxt = st["open_round"]
        todo = "verify it" if st["per_round"].get(str(nxt)) else "add the missing limitations, then verify"
        problems.append(f"the limitation loop is open at round {nxt} of at most {cap}: {todo} "
                        f"(researchrsi ideas limitations add|verify --round {nxt})")
    elif "cap" in st["why"]:
        warnings.append(f"limitation loop: {st['why']}; the set was never judged sufficient")
    return problems, warnings


def export_round(d, rows, rnd):
    """limitations/round-N.json: every limitation row of rounds 1..N (the set grows each round, Sec. 3.1)."""
    keep = [{k: (r.get(k) or "").strip() for k in EVIDENCE_FIELDS} for r in rows
            if re.fullmatch(r"\d+", (r.get("round") or "").strip()) and int(r["round"]) <= rnd]
    p = os.path.join(d, "limitations", f"round-{rnd}.json")
    write_text(p, json.dumps({"round": rnd, "limitations": keep}, ensure_ascii=False, indent=1) + "\n")
    return p


def next_evidence_id(rows):
    n = max([int(m.group(1)) for r in rows for m in [re.fullmatch(r"E(\d+)", (r.get("id") or "").strip())] if m]
            or [0])
    return f"E{n + 1}"


def cmd_limitations(a):
    d = a.dir
    cap = limitation_cap(a, d)
    st = loop_state(d, cap)
    if a.lim_cmd == "status":
        per = {int(k): v for k, v in st["per_round"].items() if re.fullmatch(r"\d+", k)}
        rounds = []
        for rd in sorted(set(per) | {int(v["round"]) for v in st["verdicts"] if re.fullmatch(r"\d+", v.get("round") or "")}):
            v = next((x for x in st["verdicts"] if (x.get("round") or "").strip() == str(rd)), {})
            rounds.append({"round": rd, "rows": per.get(rd, 0), "sufficient": v.get("sufficient") or None,
                           "reason": v.get("reason") or "", "missing": v.get("missing") or ""})
        out = {"dir": d, "cap": cap, "closed": st["closed"], "why": st["why"], "open_round": st["open_round"],
               "rounds": rounds, "rows_total": sum(per.values())}
        if a.json:
            print(json.dumps(out, ensure_ascii=False, indent=1))
        else:
            for r in rounds:
                print(f"round {r['round']}: {r['rows']} row(s), sufficient {r['sufficient'] or '(not verified)'}"
                      + (f"; missing: {r['missing']}" if r["missing"] else ""))
            print(f"closed: {st['why']}" if st["closed"] else
                  f"open at round {st['open_round']} of at most {cap}")
        return 0
    if st["closed"]:
        sys.exit(f"researchrsi ideas limitations: the loop is closed ({st['why']}); nothing changed")
    if a.round != st["open_round"]:
        sys.exit(f"researchrsi ideas limitations: round {a.round} is not the open round ({st['open_round']}); "
                 "rounds are verified in order")
    if a.round > cap:
        sys.exit(f"researchrsi ideas limitations: round {a.round} is beyond the cap of {cap} rounds")
    ev_path = os.path.join(d, "evidence.csv")
    if a.lim_cmd == "add":
        if a.type not in EVIDENCE_TYPES:
            sys.exit(f"researchrsi ideas limitations add: --type must be one of {EVIDENCE_TYPES}")
        if a.basis in ("stated", "shown") and not (a.source or "").strip():
            sys.exit(f"researchrsi ideas limitations add: a {a.basis} row needs --source (paper key, doi:, arxiv: or URL)")
        rows = st["rows"]
        rid = a.id or next_evidence_id(rows)
        if any((r.get("id") or "").strip() == rid for r in rows):
            sys.exit(f"researchrsi ideas limitations add: evidence id {rid} already exists")
        rows.append({"id": rid, "type": a.type, "statement": a.statement.strip(), "source": a.source or "",
                     "location": a.location or "", "basis": a.basis, "round": str(a.round)})
        fields = EVIDENCE_FIELDS + [k for r in rows for k in r if k not in EVIDENCE_FIELDS]
        write_csv(ev_path, list(dict.fromkeys(fields)), rows)
        n = sum(1 for r in rows if (r.get("round") or "").strip() == str(a.round))
        jp = export_round(d, rows, a.round)
        print(f"{rid} added to round {a.round} ({n} row(s) in this round); {show(jp)} updated")
        return 0
    # verify
    if not st["per_round"].get(str(a.round)):
        sys.exit(f"researchrsi ideas limitations verify: round {a.round} has no evidence rows; the extractor adds them first")
    if a.sufficient == "no" and not (a.missing or "").strip():
        sys.exit("researchrsi ideas limitations verify: an insufficient verdict needs --missing (what the extractor should add)")
    verdicts = st["verdicts"] + [{"round": str(a.round), "sufficient": a.sufficient, "reason": a.reason.strip(),
                                  "missing": (a.missing or "").strip(), "checked": today()}]
    write_csv(os.path.join(d, "limitations.csv"), VERIFY_FIELDS, verdicts)
    vp = os.path.join(d, "limitations", f"verify-{a.round}.json")
    write_text(vp, json.dumps({"round": a.round, "verdict": "sufficient" if a.sufficient == "yes" else "insufficient",
                               "reason": a.reason.strip(), "feedback": (a.missing or "").strip(),
                               "checked": today()}, ensure_ascii=False, indent=1) + "\n")
    print(f"wrote {show(vp)}")
    if a.sufficient == "yes":
        print(f"round {a.round}: sufficient; the limitation loop is closed")
    elif a.round >= cap:
        print(f"round {a.round}: not sufficient, and the cap of {cap} rounds is reached; the loop is closed")
    else:
        print(f"round {a.round}: not sufficient; round {a.round + 1} is open (add: {a.missing.strip()})")
    return 0


# ---------------------------------------------------------------- novelty scores and evolution traces

def novelty_score_of(meta):
    v = (meta.get("novelty_score") or "").strip()
    return int(v) if re.fullmatch(r"[1-5]", v) else None


def parse_traces(cell):
    """'H2=Good; H5=Bad' -> [(id, label)]; malformed items come back with label None."""
    out = []
    for item in ids_of(cell, ";,"):
        m = re.fullmatch(r"([^=\s]+)\s*=\s*(\w+)", item)
        out.append((m.group(1), m.group(2).capitalize()) if m else (item, None))
    return out


def final_label(x):
    """The final decision d_h of a trace in the session state: Good, Bad, or None while it is still running."""
    lf, ls = x.get("label_full"), x.get("label_subset")
    if lf in TRACE_LABELS:
        return lf
    if ls == "Bad":
        return "Bad"
    return None


def card_loop_problems(d, cards, session=None):
    """Novelty scores, idea sources and evolution traces on the cards."""
    problems, warnings = [], []
    state_ideas = (lit_config.session_state(session, start=d).get("ideas") or {})
    by_card = {}
    for sid, x in state_ideas.items():
        if isinstance(x, dict) and x.get("card"):
            by_card[os.path.splitext(os.path.basename(x["card"]))[0]] = sid
    # Scientist mode (plan v5): every live card states its hypotheses (H1, H2 ... with prediction and falsifier).
    team = (lit_config.session_config(session, start=d).get("mode") == "scientist")
    for cid, c in cards.items():
        m, where = c["meta"], os.path.basename(c["path"])
        if team and m.get("status") != "dropped":
            from . import hyp
            _, bad = hyp.from_card(c["path"])
            problems += [f"{where}: {x} (scientist mode)" for x in bad]
        raw = (m.get("novelty_score") or "").strip()
        if raw and novelty_score_of(m) is None:
            problems.append(f"{where}: novelty_score {raw!r} is not an integer from 1 to 5")
        live = m.get("status") != "dropped"
        if live and m.get("novelty") in CHECKED and not raw:
            problems.append(f"{where}: novelty {m['novelty']} but no novelty_score: rerun `researchrsi novelty apply`")
        elif live and not raw:
            warnings.append(f"{where}: no novelty_score yet (the Novelty Checker writes it with `researchrsi novelty apply`); "
                            "`researchrsi ideas rank` lists it last")
        src = (m.get("source") or "seed").strip().lower()
        if src not in IDEA_SOURCES:
            problems.append(f"{where}: source {m.get('source')!r} not in {IDEA_SOURCES}")
            continue
        traces = parse_traces(m.get("evolved_from"))
        if src in ("seed", "initial", "synthesis"):
            if traces:
                problems.append(f"{where}: a {src} idea has evolved_from; set source: evolved or remove it")
            continue
        if not traces:
            problems.append(f"{where}: an evolved idea must cite the traces it came from: "
                            "evolved_from: <idea id>=Good|Bad; ...")
            continue
        for tid, label in traces:
            if label not in TRACE_LABELS:
                problems.append(f"{where}: evolved_from item {tid!r} needs a label Good or Bad (<id>=<label>)")
                continue
            if tid == cid:
                problems.append(f"{where}: evolved_from cites the card itself")
                continue
            sid = tid if tid in state_ideas else by_card.get(tid)
            if tid not in cards and sid is None:
                problems.append(f"{where}: evolved_from cites {tid}, which is neither a card here nor an idea "
                                "in the session")
                continue
            if sid is not None:
                actual = final_label(state_ideas[sid])
                if actual is None:
                    problems.append(f"{where}: evolved_from cites {tid}={label}, but that trace has no final "
                                    "label yet in the session")
                elif actual != label:
                    problems.append(f"{where}: evolved_from cites {tid}={label}, but the session labels it {actual}")
    return problems, warnings


def novelty_ranking(d, source="seed"):
    """Cards of the pool, most novel first (ScientistTwo Sec. 3.1: s_i >= s_j whenever i < j). Unscored cards come
    last; ties keep id order. Dropped and already-done cards are listed under 'skipped'."""
    cards, card_problems, _ = load_cards(d)
    ideas, skipped = [], []
    for cid, c in cards.items():
        m = c["meta"]
        src = (m.get("source") or "seed").strip().lower()
        if source != "all" and src != source and not (source == "seed" and src == "initial"):
            continue
        if m.get("status") == "dropped":
            skipped.append({"id": cid, "reason": "dropped: " + (m.get("reason") or "")})
            continue
        if m.get("novelty") == "already-done":
            skipped.append({"id": cid, "reason": "novelty already-done"})
            continue
        ideas.append({"id": cid, "title": m.get("title", ""), "card": os.path.abspath(c["path"]),
                      "card_rel": os.path.relpath(c["path"], d).replace("\\", "/"), "source": src,
                      "novelty_score": novelty_score_of(m), "novelty": m.get("novelty") or "unchecked",
                      "originality": int(m["originality"]) if re.fullmatch(r"[1-5]", m.get("originality", "")) else None,
                      "status": m.get("status") or "",
                      "evolved_from": [{"id": t, "label": lbl} for t, lbl in parse_traces(m.get("evolved_from"))],
                      "novelty_report": m.get("novelty_report") or ""})
    ideas.sort(key=lambda x: (x["novelty_score"] is None, -(x["novelty_score"] or 0), x["id"]))
    for i, x in enumerate(ideas, 1):
        x["rank"] = i
    return {"dir": os.path.abspath(d), "source": source,
            "order": "novelty_score descending; unscored last; ties by id",
            "ideas": ideas, "unscored": [x["id"] for x in ideas if x["novelty_score"] is None],
            "skipped": skipped, "card_problems": card_problems}


def cmd_rank(a):
    if a.by == "weighted":
        return cmd_rank_weighted(a)
    out = novelty_ranking(a.dir, a.source)
    if not out["ideas"] and not out["skipped"]:
        sys.exit(f"researchrsi ideas rank: no {'' if a.source == 'all' else a.source + ' '}idea cards in "
                 f"{show(os.path.join(a.dir, 'cards'))}")
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    print(f"{len(out['ideas'])} {a.source if a.source != 'all' else ''} idea(s) by descending novelty score")
    for x in out["ideas"]:
        sc = x["novelty_score"] if x["novelty_score"] is not None else "-"
        trace = ("  from " + "; ".join(f"{t['id']}={t['label']}" for t in x["evolved_from"])) if x["evolved_from"] else ""
        print(f"{x['rank']:>3}. {x['id']:<8} novelty {sc}  ({x['novelty']}, {x['source']})  {x['title'][:70]}{trace}")
    if out["unscored"]:
        print(f"unscored (run a novelty check first): {', '.join(out['unscored'])}")
    if out["skipped"]:
        print("not ranked: " + "; ".join(f"{s['id']} ({s['reason'].strip()})" for s in out["skipped"]))
    return 0


# ---------------------------------------------------------------- CLI

def cmd_card_template(a):
    """Print the idea-card template that `researchrsi ideas check` accepts."""
    print(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates",
                            "idea_card.md"), encoding="utf-8").read())
    return 0


def add_parsers(sub):
    import argparse
    top = sub.add_parser("ideas", help="idea bookkeeping: init, limitations, probes, check, dedupe, rank",
                         description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    isub = top.add_subparsers(dest="ideas_cmd", metavar="<subcommand>")
    isub.required = True
    loopcfg = argparse.ArgumentParser(add_help=False)
    loopcfg.add_argument("--max-rounds", type=int, help="cap on limitation rounds (default: the session's "
                         "max_limitation_rounds, else 16 as in ScientistTwo App. A.2)")
    loopcfg.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the idea folder)")

    p = isub.add_parser("card-template", help="print the idea-card template that `check` accepts")
    p.set_defaults(fn=cmd_card_template)
    p = isub.add_parser("init", help="create the folder with templates")
    p.add_argument("dir", help="research/ideas/<slug>")
    p.add_argument("--mode", choices=MODES, required=True)
    p.add_argument("--depth", choices=DEPTHS, default="standard")
    p.set_defaults(fn=cmd_init)

    p = isub.add_parser("limitations", help="the Limitation Extractor / Verifier loop: add, verify, status")
    lsub = p.add_subparsers(dest="lim_cmd", metavar="<action>")
    lsub.required = True
    q = lsub.add_parser("add", parents=[loopcfg], help="add one evidence row to the open round")
    q.add_argument("dir")
    q.add_argument("--round", type=int, required=True)
    q.add_argument("--statement", required=True, help="one specific sentence that names the setting")
    q.add_argument("--type", default="limitation", help=f"one of {', '.join(EVIDENCE_TYPES)} (default limitation)")
    q.add_argument("--source", help="paper key, doi:..., arxiv:... or URL; ';' separated")
    q.add_argument("--location", help="Sec 6, Tab 3, Fig 4, App C")
    q.add_argument("--basis", choices=BASIS, default="stated")
    q.add_argument("--id", help="evidence id (default: the next E<n>)")
    q.set_defaults(fn=cmd_limitations)
    q = lsub.add_parser("verify", parents=[loopcfg], help="record the verifier's verdict for the open round")
    q.add_argument("dir")
    q.add_argument("--round", type=int, required=True)
    q.add_argument("--sufficient", choices=("yes", "no"), required=True,
                   help="is the set sufficient to guide novel improvements")
    q.add_argument("--reason", required=True)
    q.add_argument("--missing", help="with --sufficient no: the limitations or weaknesses still missing")
    q.set_defaults(fn=cmd_limitations)
    q = lsub.add_parser("status", parents=[loopcfg], help="rounds, verdicts and whether the loop is closed")
    q.add_argument("dir")
    q.add_argument("--json", action="store_true")
    q.set_defaults(fn=cmd_limitations)

    p = isub.add_parser("probes", help="print probe (or any search) hits with abstracts, deduplicated")
    p.add_argument("dir")
    p.add_argument("--id", help="candidate id: reads probes/<id>-*.jsonl (default: all probe files)")
    p.add_argument("--files", nargs="+", help="read these `researchrsi lit` .jsonl or records.csv files instead of probes/")
    p.add_argument("--grep", nargs="+", metavar="TEXT",
                   help="keep hits whose title or abstract contains any of these words or quoted phrases "
                        "(case-insensitive substring match)")
    p.add_argument("--top", type=int, default=25)
    p.add_argument("--chars", type=int, default=400, help="abstract characters to print")
    p.set_defaults(fn=cmd_probes)

    p = isub.add_parser("check", parents=[loopcfg], help="consistency gate (exit 1 on problems)")
    p.add_argument("dir")
    p.set_defaults(fn=cmd_check)

    p = isub.add_parser("dedupe", help="similar pairs and shared-evidence groups among candidates and cards")
    p.add_argument("dir")
    p.add_argument("--top", type=int, default=15, help="pairs to show per group")
    p.add_argument("--threshold", type=float, default=0.4, help="mark pairs at or above this score")
    p.add_argument("--max-group", type=int, default=8, help="largest shared-evidence group to list")
    p.add_argument("--all", action="store_true", help="include dropped and merged candidates")
    p.set_defaults(fn=cmd_dedupe)

    p = isub.add_parser("rank", help="seed pool by descending novelty score (--json for gs/state.py), or "
                                     "--by weighted for the multi-criteria ranking")
    p.add_argument("dir")
    p.add_argument("--by", choices=("novelty", "weighted"), default="novelty")
    p.add_argument("--source", choices=("seed", "evolved", "all"), default="seed",
                   help="which cards to rank by novelty (default seed: the seed pool H0, initial and seed cards)")
    p.add_argument("--json", action="store_true", help="print the novelty ranking as JSON")
    p.add_argument("--top", type=int, help="weighted: k for top-k stability (default: min(3, ideas - 1))")
    p.add_argument("--draws", type=int, default=2000, help="weighted: random weightings")
    p.add_argument("--concentration", type=float, default=4.0,
                   help="weighted: spread of the random weights around the brief's (lower = wider)")
    p.add_argument("--seed", type=int, default=0, help="weighted: random seed")
    p.set_defaults(fn=cmd_rank)
