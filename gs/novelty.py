"""Novelty check of one research idea: `researchrsi novelty ...`. Standard library only.

Files in one check folder (research/ideas/<slug>/novelty/<card id>/ or research/novelty/<slug>/):
  idea.md            the idea, its five elements, vocabulary, depth, reference papers, target, recent window, date
  contributions.csv  id,statement,novel_in,verdict,closest,delta,delta_kind,score (C1 is the main contribution)
  runs/NN-<perspective>[-note].jsonl   `researchrsi lit search|chase|lookup --out` outputs with their .run.json logs
  screening.csv      one row per distinct paper found: tier (close, related, background, unrelated, unresolved), note
  comparison.csv     one row per (contribution, compared paper): relation on each element, what was read, version, where
  assessment.md      positioning, what must be compared, what would change the verdict (hand-written)
  report.md          generated from all of the above by `report`
  novelty.json       written by `report` next to report.md, for `researchrsi idea add --novelty <novelty.json>`:
                     {"idea", "score", "verdict", "novel", "references": [{"key", "title", "date", "tier",
                     "read"}], "report", "checked_on", "depth", "reference_papers"}; references are the papers
                     compared with the main contribution

Depths. `paper` (the default) follows ScientistTwo (arXiv 2609.19644, App. A.2): the Novelty Checker retrieves
reference papers (2 by default: idea.md `- reference papers:`, else the session's novelty_refs),
compares the idea with each, and scores it. Any search or lookup run counts, the most similar records up to that
number must be screened, and the main contribution needs a comparison row for that many papers. `quick`,
`standard` and `deep` keep the full multi-perspective search with its coverage rules, for a deeper check.

Verdicts: no-close-prior-work, partial-overlap, already-done, undetermined (the deciding paper could not be read).

Novelty score. Column `score` of the main contribution C1: an integer from 1 (covered) to 5 (nothing compared is
close), the Novelty Checker's s_i that ranks the seed pool (`researchrsi ideas rank`). It must agree with the verdict:
already-done 1; partial-overlap 2 to 4 (at most 3 for a weak-combination delta, at most 2 for a cosmetic one);
no-close-prior-work 4 or 5; undetermined any value (provisional). `apply` writes it to the card as novelty_score.

Subcommands
  init      create the folder with templates; --card takes the idea, closest work and probes from an idea card
  search    run `researchrsi lit search` in-process into the next runs/NN-<perspective>[-note].jsonl
  pool      merge runs/*.jsonl into screening.csv (keeps your decisions), ranked by similarity to the idea
  show      print papers with abstracts (unscreened first by default)
  tier      record screening decisions (tier and note) for one paper or for many from a file
  coverage  what the searches covered: perspectives, sources, caps, new close papers per run, yield since the last
  check     consistency gate: files, links, screening, comparisons, verdicts and score; exit 1 on problems
  report    write report.md and novelty.json (refuses while check reports problems)
  apply     write the verdict and score into an idea card's front matter (novelty, closest, novelty_score,
            novelty_report); never changes the card's status unless --drop is given, which records the user's
            decision to drop a covered idea

Run `researchrsi novelty <subcommand> -h` for options.
"""
import csv
import datetime
import glob
import json
import math
import os
import re
import shutil
import sys
from collections import Counter, OrderedDict

from . import lit, lit_config

DEPTHS = ("paper", "quick", "standard", "deep")
ELEMENTS = ("problem", "mechanism", "information", "setting", "claim")
RELATIONS = ("same", "partial", "different", "na", "unknown")
# `unresolved`: a record that could not be screened (no abstract and no reachable page, a garbled reference
# fragment). It counts as screened for the gates, is listed in the report as an open lead, and is never silent.
TIERS = ("close", "related", "background", "unrelated", "unresolved")
READ = ("abstract", "method", "full")
# `undetermined`: the comparison that would decide between the other three could not be made (the deciding
# paper is unreachable, or a relation is unknown where the contribution claims to be new). `delta` then says
# what is missing and the next action. It is not an escape from a hard judgement: `check` refuses it when every
# compared paper was read and nothing is unknown on the claimed elements.
VERDICTS = ("no-close-prior-work", "partial-overlap", "already-done", "undetermined")
CARD_NOVELTY = {"no-close-prior-work": "checked-novel", "partial-overlap": "checked-partial",
                "already-done": "already-done", "undetermined": None}  # None: the card keeps its probe status
PERSPECTIVES = ("exact", "mechanism", "problem", "vocab", "component", "chase", "recent", "known", "probe", "other")
NOT_SEARCHES = ("known", "probe")  # lookups of named papers and copied probes: no run log, no yield signal
REQUIRED = {"paper": (),  # ScientistTwo: any search or lookup that retrieves the reference papers
            "quick": ("exact", "mechanism", "recent"),
            "standard": ("exact", "mechanism", "problem", "vocab", "chase", "recent"),
            "deep": ("exact", "mechanism", "problem", "vocab", "chase", "recent")}
TOP_K = {"paper": 2, "quick": 20, "standard": 50, "deep": 100}  # most similar records that must be screened (a floor)
HEAD_N = 5  # the first records each database returned for a relevance-sorted keyword run must be screened too
HEAD_PERSPECTIVES = ("exact", "mechanism", "problem", "vocab", "component", "recent", "other")
YIELD_RECORDS = {"paper": 0, "quick": 50, "standard": 100, "deep": 100}  # new records without a new close paper
RECENT_MONTHS = 12  # default listing window for recent work; `- recent months:` in idea.md overrides it
SCREEN_FIELDS = ["key", "title", "date", "venue", "runs", "sim", "head", "tier", "note", "alt"]
CONTRIB_FIELDS = ["id", "statement", "novel_in", "verdict", "closest", "delta", "delta_kind", "score"]
SEARCH_LIMIT = {"paper": 10, "quick": 50, "standard": 100, "deep": 200}  # default `search --limit` per source
DELTA_KINDS = ("cosmetic", "weak-combination", "evaluation", "substantive")
TIER_RANK = {"close": 0, "related": 1, "background": 2, "unrelated": 3, "unresolved": 4}  # a decision beats none
COMPARE_FIELDS = ["contribution", "key"] + list(ELEMENTS) + ["read", "version", "locations", "difference"]
DATABASES = ("openalex", "s2", "arxiv")
PLACEHOLDER = r"<[A-Za-z][^<>\n]{2,}>"  # shape of a template placeholder; see TEMPLATE_PLACEHOLDERS
OVERCLAIM = (r"\bfirst to\b", r"\bthe first (?:work|paper|method|study|approach|attempt|one)\b",
             r"\bno prior work\b", r"\bnever been\b", r"\bexhaustive\b",
             r"\bguarantee", r"\bcertainly novel\b", r"\bis novel\b", r"\bcompletely new\b")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def show_path(path):
    return os.path.normpath(path)


def read_text(path):
    with open(path, encoding="utf-8-sig") as f:  # tolerate a BOM (some Windows editors write one)
        return f.read()


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        # a hand-edited row with too many cells puts the extras under the key None: ignore them
        return [{k.strip(): (v or "").strip() for k, v in r.items() if isinstance(k, str)}
                for r in csv.DictReader(f)]


def write_csv(path, fields, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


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


def split(cell, seps=";"):
    return [x.strip() for x in re.split(f"[{seps}]", cell or "") if x.strip()]


# ---------------------------------------------------------------- idea.md

IDEA = """# Novelty check: {slug}

- depth: {depth}
- reference papers: {refs}
- source: {source}
- target: <venue or deliverable and its date, or none>
- recent months: 12
- checked on: {today}

## Idea
{idea}

## Elements
- problem: {problem}
- mechanism: {mechanism}
- information: <data, supervision, signals or access the idea uses that others may not>
- setting: <the regime it is claimed for: scale, modality, constraints, assumptions>
- claim: {claim}

## Vocabulary
One line per element: the terms used here, then other names found for the same thing (with the paper that uses them).
- problem: <terms | synonyms>
- mechanism: <terms | synonyms>
- setting: <terms | synonyms>
"""

ASSESSMENT = """# Assessment

## Position
<How the contribution can honestly be stated given the closest work: what is shared, what is different, in one paragraph.>

## Must compare against
<The papers a reviewer will expect as baselines or discussion, with keys, and what to compare (method, setting, numbers).>

## What would change the verdict
<The unread or unreachable papers, the searches not run, the element whose relation is uncertain.>
"""


INIT_FILL = {"source": "<idea card path, draft path, or 'user statement'>",
             "idea": "<the idea in two to four plain sentences: what is done, to what, and what is claimed>",
             "problem": "<the task and what is to be achieved>",
             "mechanism": "<how: the method, change or explanation>",
             "claim": "<the result or finding asserted>"}
STATEMENT_PLACEHOLDER = "<one sentence: the contribution a paper would claim>"
# Only text the templates themselves contain counts as "not filled in": prose may use angle brackets.
TEMPLATE_PLACEHOLDERS = sorted(set(re.findall(PLACEHOLDER, IDEA + ASSESSMENT)) | set(INIT_FILL.values())
                               | {STATEMENT_PLACEHOLDER}, key=len, reverse=True)


def has_placeholder(text):
    return any(t in (text or "") for t in TEMPLATE_PLACEHOLDERS)


def strip_placeholders(text):
    for t in TEMPLATE_PLACEHOLDERS:
        text = (text or "").replace(t, "")
    return text


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def parse_idea(d):
    """depth, checked date, the sections of idea.md and the element lines."""
    p = os.path.join(d, "idea.md")
    info = {"exists": os.path.exists(p), "depth": None, "depths": [], "checked": None, "source": "", "target": "",
            "recent_months": RECENT_MONTHS, "recent_months_raw": None, "refs": None, "refs_raw": None,
            "sections": {}, "elements": {}, "title": os.path.basename(os.path.normpath(d))}
    if not info["exists"]:
        return info
    text = read_text(p)
    cur = None
    for line in text.splitlines():
        h = re.match(r"^##\s+(.+?)\s*$", line)
        if h:
            cur = h.group(1).lower()
            info["sections"][cur] = []
            continue
        if cur:
            info["sections"][cur].append(line)
        m = re.match(r"^\s*[-*]\s*([A-Za-z ]+?)\s*:\s*(.*?)\s*$", line)
        if not m:
            continue
        k, v = m.group(1).lower(), m.group(2)
        if cur is None and k == "depth":
            info["depths"].append(v.lower())
        elif cur is None and k == "checked on":
            info["checked"] = v
        elif cur is None and k in ("source", "target"):
            info[k] = v
        elif cur is None and k == "reference papers":
            info["refs_raw"] = v
            if re.match(r"^\d{1,2}$", v):
                info["refs"] = int(v)
        elif cur is None and k == "recent months":
            info["recent_months_raw"] = v
            if re.match(r"^\d{1,3}$", v) and int(v) > 0:
                info["recent_months"] = int(v)
        elif cur == "elements" and k in ELEMENTS:
            info["elements"][k] = v
    info["sections"] = {k: "\n".join(v).strip() for k, v in info["sections"].items()}
    if len(info["depths"]) == 1 and info["depths"][0] in DEPTHS:
        info["depth"] = info["depths"][0]
    if info["refs"] is None:
        info["refs"] = lit_config.setting("novelty_refs", start=d)
    return info


def top_k(info):
    """How many of the most similar records must be screened: the reference papers at depth paper."""
    depth = info.get("depth") or "standard"
    return info["refs"] if depth == "paper" else TOP_K[depth]


def head_n(info):
    """How many of the first results of each relevance-sorted keyword run must be screened."""
    return min(HEAD_N, info["refs"]) if (info.get("depth") or "standard") == "paper" else HEAD_N


def check_date(info):
    """Date of the check as (year, month); today when idea.md has none."""
    m = re.match(r"(\d{4})-(\d{2})", info.get("checked") or "")
    if m:
        return int(m.group(1)), int(m.group(2))
    t = datetime.date.today()
    return t.year, t.month


def recency_anchor(info):
    """((year, month), label): the target's date when '- target:' holds one (YYYY-MM or YYYY-MM-DD), since
    concurrency is judged from the submission date; otherwise the date of the check. The window counted back
    from it is `info['recent_months']` (idea.md '- recent months:', default 12): a listing aid chosen for this
    check, not any venue's definition of concurrent work."""
    m = re.search(r"\b(20\d{2})-(\d{2})(?:-\d{2})?\b", info.get("target") or "")
    if m and 1 <= int(m.group(2)) <= 12:
        return (int(m.group(1)), int(m.group(2))), f"the target date {m.group(0)}"
    return check_date(info), f"the check date {info.get('checked') or 'today'}"


# ---------------------------------------------------------------- records

def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def rec_ids(r):
    """Identifiers under which two records count as the same paper."""
    out = set()
    if r.get("doi"):
        out.add("doi:" + str(r["doi"]).lower())
    if r.get("arxiv"):
        out.add("arxiv:" + re.sub(r"v\d+$", "", str(r["arxiv"]).lower()))
    if r.get("openalex"):
        out.add("oa:" + str(r["openalex"]).lower())
    if r.get("s2_id"):
        out.add("s2:" + str(r["s2_id"]).lower())
    if r.get("key"):
        out.add(str(r["key"]).lower())
    t = norm_title(r.get("title"))
    if len(t) > 25:
        out.add("t:" + t)
    return out


def rec_date(r, ids=()):
    """'YYYY-MM' from an arXiv id (of this record or of another version of the paper), else 'YYYY', else ''."""
    cands = [str(r.get("arxiv") or "")] + sorted(i[6:] for i in ids if i.startswith("arxiv:"))
    for c in cands:
        m = re.match(r"^(\d{2})(\d{2})\.\d{4,5}", c)
        if m and 1 <= int(m.group(2)) <= 12:
            return f"20{m.group(1)}-{m.group(2)}"
    y = re.match(r"\d{4}", str(r.get("year") or ""))
    return y.group(0) if y else ""


def is_recent(date, checked, months=12):
    """Within `months` of the check. A year-only date counts when its December is inside the window."""
    m = re.match(r"(\d{4})(?:-(\d{2}))?", date or "")
    if not m:
        return False
    y, mo = int(m.group(1)), int(m.group(2) or 12)
    return (checked[0] - y) * 12 + (checked[1] - mo) <= months


def run_name(path):
    return os.path.splitext(os.path.basename(path))[0]


def run_perspective(name):
    m = re.match(r"^(\d+)[-_]([a-z]+)", name.lower())
    return (int(m.group(1)), m.group(2)) if m else (None, None)


def list_runs(d):
    """Run files in order: (name, path, number, perspective, log dict or None)."""
    runs = []
    for p in glob.glob(os.path.join(d, "runs", "*.jsonl")):
        name = run_name(p)
        n, persp = run_perspective(name)
        lp = os.path.join(d, "runs", name + ".run.json")
        try:
            lg = json.loads(read_text(lp)) if os.path.exists(lp) else None
        except ValueError:
            lg = None
        runs.append((name, p, n, persp, lg))
    return sorted(runs, key=lambda r: (r[2] is None, r[2] or 0, r[0]))


def load_records(d, head=HEAD_N):
    """Distinct papers over all runs, in order of first appearance. Each: dict(rec fields, ids, runs, first)."""
    papers, index = [], {}
    for name, path, _, persp, lg in list_runs(d):
        # In a relevance-sorted keyword run the engine's own order carries information that pooling loses:
        # close papers tend to sit in the first few results of the run that found them.
        ranked = (persp in HEAD_PERSPECTIVES and (lg or {}).get("command", "search") == "search"
                  and (((lg or {}).get("args") or {}).get("sort") or "relevance") == "relevance")
        pos = Counter()
        for r in read_jsonl(path):
            if "match" in r or "verified" in r:  # a `researchrsi lit lookup --out` line: keep the verified match
                r = r.get("match") if r.get("verified") else None
            if not r:
                continue
            src = split(str(r.get("sources") or "?"))[0] if r.get("sources") else "?"
            pos[src] += 1
            if not norm_title(r.get("title")):
                continue
            ids = rec_ids(r)
            hits = sorted({index[i] for i in ids if i in index})
            if not hits:
                hit = len(papers)
                papers.append({"rec": dict(r), "ids": set(), "runs": [], "first": name, "head": None})
            else:
                hit = hits[0]
                for other in hits[1:]:  # this record shows that two papers seen earlier are one
                    o, papers[other] = papers[other], None
                    papers[hit]["ids"] |= o["ids"]
                    papers[hit]["runs"] += [x for x in o["runs"] if x not in papers[hit]["runs"]]
                    if o["head"] and (papers[hit]["head"] is None or o["head"][0] < papers[hit]["head"][0]):
                        papers[hit]["head"] = o["head"]
                    if not papers[hit]["rec"].get("abstract") and o["rec"].get("abstract"):
                        papers[hit]["rec"]["abstract"] = o["rec"]["abstract"]
                    for i in o["ids"]:
                        index[i] = hit
            p = papers[hit]
            if ranked and pos[src] <= head and (p["head"] is None or pos[src] < p["head"][0]):
                p["head"] = (pos[src], name)
            p["ids"] |= ids
            if name not in p["runs"]:
                p["runs"].append(name)
            if not p["rec"].get("abstract") and r.get("abstract"):
                p["rec"]["abstract"] = r["abstract"]
            for i in ids:
                index[i] = hit
    return [p for p in papers if p is not None]


def paper_key(p):
    r = p["rec"]
    return (r.get("key") or (r.get("doi") and f"doi:{r['doi']}") or (r.get("arxiv") and f"arxiv:{r['arxiv']}")
            or "t:" + norm_title(r.get("title")))


# ---------------------------------------------------------------- similarity

STOP = set("""a an and are as at be by can do does for from has have how if in into is it its of on or our so
than that the their then there these this to under using via was we what when which while with without
new novel method approach model models learning based use improve improving better towards test whether
same each per all any more most less only paper propose proposed show results""".split())


def stem(w):
    for suf in ("ization", "isation", "ations", "ation", "ings", "ing", "ness", "ies", "ied", "ers", "er",
                "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[:-len(suf)]
    return w


def words(text):
    return {stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and len(w) > 2}


def idea_words(info):
    text = " ".join(strip_placeholders(info["sections"].get(s, "")) for s in ("idea", "elements", "vocabulary"))
    return words(text) - {stem(e) for e in ELEMENTS} - {"term", "synonym", "element"}


def similarities(papers, info):
    """Cosine-style overlap between the idea's words and a paper's title and abstract, with words weighted by
    their rarity among the retrieved papers (0 to 1). A lexical aid for ordering the screening, nothing more."""
    iw = idea_words(info)
    docs = [words(f"{p['rec'].get('title', '')} {p['rec'].get('abstract') or ''}") for p in papers]
    df = Counter(w for ws in docs for w in ws)
    n = len(docs)

    def weight(ws):
        return sum(math.log((n + 1) / (df.get(w, 0) + 0.5)) for w in ws)
    wi = weight(iw)
    return [weight(iw & ws) / (math.sqrt(wi * weight(ws)) or 1.0) for ws in docs]


# ---------------------------------------------------------------- state

def load(d):
    info = parse_idea(d)
    papers = load_records(d, head_n(info))
    screening = read_csv(os.path.join(d, "screening.csv"))
    by_key = {}
    for row in screening:
        for k in [row.get("key", "")] + split(row.get("alt", "")):
            if k:
                by_key[k.lower()] = row
    return {"dir": d, "info": info, "papers": papers, "runs": list_runs(d), "screening": screening,
            "by_key": by_key, "contributions": read_csv(os.path.join(d, "contributions.csv")),
            "comparison": read_csv(os.path.join(d, "comparison.csv"))}


def resolve(st, key):
    """Screening row for a paper key written by hand (key, doi:, arxiv:, or an alternative id)."""
    k = (key or "").strip().lower()
    return st["by_key"].get(k) or st["by_key"].get(re.sub(r"^(doi|arxiv):", "", k))


# ---------------------------------------------------------------- init

def card_parts(path):
    text = read_text(path)
    meta, body = {}, text
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n(.*)$", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            kv = re.match(r"^\s*([A-Za-z_]+)\s*:\s*(.*?)\s*$", line)
            if kv:
                meta[kv.group(1).lower()] = kv.group(2).strip().strip('"')
        body = m.group(2)
    sections, cur = {}, None
    for line in body.splitlines():
        h = re.match(r"^##\s+(.+?)\s*$", line)
        if h:
            cur = h.group(1).lower()
            sections[cur] = []
        elif cur:
            sections[cur].append(line)
    return meta, {k: "\n".join(v).strip() for k, v in sections.items()}


def cmd_init(a):
    d = a.dir
    for sub in ("runs",):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    slug = os.path.basename(os.path.normpath(d))
    refs = lit_config.setting("novelty_refs", a.refs, getattr(a, "session", None), start=d)
    fill = dict(INIT_FILL, slug=slug, depth=a.depth, refs=refs, today=datetime.date.today().isoformat())
    statement, copied = STATEMENT_PLACEHOLDER, []
    if a.card:
        meta, sec = card_parts(a.card)
        fill["source"] = os.path.relpath(a.card, d).replace("\\", "/")
        fill["idea"] = (meta.get("title", "") + "\n\n" + sec.get("hypothesis", "")).strip() or fill["idea"]
        if sec.get("mechanism"):
            fill["mechanism"] = re.sub(r"\s+", " ", sec["mechanism"])
        if sec.get("hypothesis"):
            fill["claim"] = re.sub(r"\s+", " ", sec["hypothesis"])
        statement = meta.get("title") or statement
        idea_dir = os.path.dirname(os.path.dirname(os.path.abspath(a.card)))
        n = 0
        for cid in (meta.get("candidate"), meta.get("id")):
            for p in sorted(glob.glob(os.path.join(idea_dir, "probes", f"{cid}-q*.jsonl"))) if cid else []:
                dest = os.path.join(d, "runs", f"00-probe-{run_name(p)}.jsonl")
                if not os.path.exists(dest):
                    shutil.copyfile(p, dest)
                    lp = os.path.splitext(p)[0] + ".run.json"
                    if os.path.exists(lp):
                        shutil.copyfile(lp, os.path.splitext(dest)[0] + ".run.json")
                    n += 1
        copied.append(f"{n} probe file(s) copied into runs/ as 00-probe-*")
    files = {"idea.md": IDEA.format(**fill), "assessment.md": ASSESSMENT}
    made = []
    for name, text in files.items():
        p = os.path.join(d, name)
        if not os.path.exists(p):
            write_text(p, text)
            made.append(name)
    for name, fields, rows in (("contributions.csv", CONTRIB_FIELDS, [{"id": "C1", "statement": statement}]),
                               ("comparison.csv", COMPARE_FIELDS, [])):
        p = os.path.join(d, name)
        if not os.path.exists(p):
            write_csv(p, fields, rows)
            made.append(name)
    log(f"{show_path(d)}: created {', '.join(made) or 'nothing (all files exist)'}"
        + ("; " + "; ".join(copied) if copied else "") + f". Searches go in {show_path(os.path.join(d, 'runs'))} "
        "as NN-<perspective>[-note].jsonl (`researchrsi novelty search` names them)")
    return 0


# ---------------------------------------------------------------- pool, show

def cmd_pool(a):
    st = load(a.dir)
    papers = st["papers"]
    if not papers:
        sys.exit(f"no records in {show_path(os.path.join(a.dir, 'runs'))}: run searches first")
    sims = similarities(papers, st["info"])
    old = st["screening"]
    rows, used, new, merged = [], set(), 0, 0
    for p, s in zip(papers, sims):
        # Every old row that is this paper: a later run can show that two rows were versions of one paper.
        prevs = []
        for r in old:
            mine = {r.get("key", "").lower()} | {x.lower() for x in split(r.get("alt", ""))}
            if id(r) not in used and r.get("runs") != "manual" and (mine & p["ids"] or paper_key(p).lower() in mine):
                prevs.append(r)
        key = paper_key(p)
        row = {"key": key, "title": p["rec"].get("title", ""), "date": rec_date(p["rec"], p["ids"]),
               "venue": (p["rec"].get("venue") or "")[:60], "runs": "; ".join(p["runs"]), "sim": f"{s:.2f}",
               "head": f"{p['head'][0]} in {p['head'][1]}" if p.get("head") else "", "tier": "", "note": ""}
        if prevs:
            row["key"] = prevs[0].get("key") or key  # keep the key already cited in other files
            tiers = [r.get("tier") for r in prevs if r.get("tier") in TIER_RANK]
            row["tier"] = min(tiers, key=TIER_RANK.get) if tiers else ""
            notes = []
            for r in prevs:
                n = r.get("note", "")
                if len(set(tiers)) > 1 and r.get("tier") and r is not prevs[0]:
                    n = f"{n} (merged with {r.get('key')}, which was {r.get('tier')})".strip()
                if n and n not in notes:
                    notes.append(n)
            row["note"] = "; ".join(notes)
            merged += len(prevs) - 1
            used.update(id(r) for r in prevs)
        else:
            new += 1
        own = row["key"].lower()
        row["alt"] = "; ".join(sorted(i for i in p["ids"] | {key.lower()} if i != own and not i.startswith("t:")))
        rows.append(row)
    manual = [r for r in old if id(r) not in used and r.get("runs") == "manual"]  # finds added by hand
    stale = [r for r in old if id(r) not in used and r.get("runs") != "manual"]
    rows.sort(key=lambda r: -fnum(r["sim"]))
    write_csv(os.path.join(a.dir, "screening.csv"), SCREEN_FIELDS, rows + manual)
    un = sum(1 for r in rows if not r["tier"])
    heads = sum(1 for r in rows if r["head"] and not r["tier"])
    print(f"{len(rows)} distinct papers from {len(st['runs'])} run file(s): {new} new, {un} unscreened "
          f"({heads} of them among the first {head_n(st['info'])} results of a search), {len(manual)} manual row(s) kept"
          + (f", {merged} row(s) merged as versions of one paper" if merged else "")
          + (f", {len(stale)} row(s) dropped that match no paper in runs/ ({[r.get('key') for r in stale][:5]})"
             if stale else "")
          + f". Wrote {show_path(os.path.join(a.dir, 'screening.csv'))}, sorted by similarity to idea.md (a lexical "
            "aid: close work in other words scores low, so screen the search heads and skim every title).")
    return 0


def cmd_show(a):
    st = load(a.dir)
    if not st["screening"]:
        sys.exit("screening.csv is empty: run pool first")
    recs = {}
    for p in st["papers"]:
        for i in p["ids"] | {paper_key(p).lower()}:
            recs[i] = p["rec"]
    rows = st["screening"]
    everything = a.all or a.run or a.grep or a.recent or a.todo
    if a.tier:
        rows = [r for r in rows if r.get("tier") == a.tier]
    elif not everything:
        rows = [r for r in rows if not r.get("tier")]
    if a.todo:
        k = top_k(st["info"])
        ranked = sorted((r for r in st["screening"] if r.get("runs") != "manual"), key=lambda r: -fnum(r.get("sim")))
        top = {id(r) for r in ranked[:k]}
        rows = [r for r in st["screening"] if not r.get("tier") and (id(r) in top or r.get("head"))]
    if a.head:
        rows = [r for r in rows if r.get("head")]
    if a.run:
        rows = [r for r in rows if any(a.run in x for x in split(r.get("runs")))]
    if a.recent:
        chk = recency_anchor(st["info"])[0]
        months = a.recent_months if a.recent_months else st["info"]["recent_months"]
        rows = [r for r in rows if is_recent(r.get("date"), chk, months)]
    pats = [w.lower() for w in a.grep or [] if w.strip()]
    out = []
    for r in rows:
        rec = recs.get(r["key"].lower(), {})
        ab = re.sub(r"\s+", " ", rec.get("abstract") or "").strip()
        if pats and not any(w in f"{r.get('title', '')} {ab}".lower() for w in pats):
            continue
        out.append((r, ab))
    shown = out[a.skip:a.skip + a.top]
    print(f"{len(out)} paper(s)" + (f" in tier {a.tier}" if a.tier else " that check requires to be screened"
                                    if a.todo else "" if everything else " unscreened")
          + (f" matching any of {pats}" if pats else "")
          + f"; showing {a.skip + 1 if shown else 0} to {a.skip + len(shown)}"
          + (f" (next page: --skip {a.skip + len(shown)})" if a.skip + len(shown) < len(out) else ""))
    for r, ab in shown:
        if a.titles:  # one compact line per paper
            print(f"- {r['key']}  [{r.get('sim', '')}] {(r.get('title') or '')[:110]} ({r.get('date') or '?'})"
                  + (f"  tier={r['tier']}" if r.get("tier") else "") + (f"  head={r['head']}" if r.get("head") else ""))
            continue
        print(f"\n- [{r.get('sim', '')}] {r.get('title')} ({r.get('date') or '?'}; {r.get('venue', '')}) {r['key']}"
              + (f"  tier={r['tier']}" if r.get("tier") else "")
              + (f"  head={r['head']}" if r.get("head") else "") + f"  [{r.get('runs', '')}]")
        print(f"  {ab[:a.chars]}{'...' if len(ab) > a.chars else ''}" if ab else "  (no abstract)")
    return 0


def cmd_tier(a):
    """Set tier and note for papers: 'tier <dir> <key> <tier> [note]', or many at once from a tab-separated file
    with one 'key<TAB>tier<TAB>note' per line."""
    st = load(a.dir)
    if not st["screening"]:
        sys.exit("screening.csv is empty: run pool first")
    todo = []
    if a.file:
        for n, line in enumerate(read_text(a.file).splitlines(), 1):
            if line.strip() and not line.lstrip().startswith("#"):
                parts = [x.strip() for x in line.split("\t")]
                if len(parts) < 2:
                    sys.exit(f"{a.file} line {n}: expected key<TAB>tier[<TAB>note]")
                todo.append((parts[0], parts[1], parts[2] if len(parts) > 2 else None))
    elif a.key and a.tier:
        todo.append((a.key, a.tier, a.note))
    else:
        sys.exit("give a key and a tier, or --file <tab-separated decisions>")
    bad = [f"{k}: tier {t!r} not in {TIERS}" for k, t, _ in todo if t not in TIERS]
    bad += [f"{k}: not in screening.csv" for k, _, _ in todo if resolve(st, k) is None]
    if bad:
        sys.exit("nothing changed:\n  " + "\n  ".join(bad[:20]))
    for k, t, note in todo:
        row = resolve(st, k)
        row["tier"] = t
        if note is not None:
            row["note"] = note
    write_csv(os.path.join(a.dir, "screening.csv"), SCREEN_FIELDS, st["screening"])
    left = sum(1 for r in st["screening"] if not r.get("tier"))
    print(f"set {len(todo)} tier(s); {left} paper(s) still unscreened")
    return 0


# ---------------------------------------------------------------- coverage

QUERY_ARGS = ("block", "exclude", "field", "query", "from_year", "to_year", "id", "direction")
CHASE_SAMPLE = 500  # a citing list cut below this many records counts as unread for the top coverage level


def same_query(a, b):
    """Two run logs ask the same question (same blocks and filters; limit, sort and sources may differ)."""
    x, y = (a or {}).get("args") or {}, (b or {}).get("args") or {}
    return bool(x) and (a or {}).get("command") == (b or {}).get("command") and all(
        x.get(k) == y.get(k) for k in QUERY_ARGS)


def repaired(runs, i, source, what):
    """The name of a later run of the same query that got this source to answer (what='failed') or fully
    retrieved ('capped'), else None. The original failure or cap stays in the run table; only the warning
    is withdrawn, since the question was answered under another run number."""
    for name, _, _, _, lg in runs[i + 1:]:
        if not same_query(runs[i][4], lg):
            continue
        for s in (lg.get("sources") or []):
            if isinstance(s, dict) and s.get("source") == source and str(s.get("status")) == "ok" and (
                    what == "failed" or not is_capped(s)):
                return name
    return None


def is_capped(s):
    """More matches exist than were retrieved (an unknown total counts as capped when the log says so)."""
    if not (s.get("capped_at_limit") or s.get("capped_at_endpoint")):
        return False
    total, got = s.get("reported_total"), s.get("retrieved")
    return not (isinstance(total, int) and isinstance(got, int) and total <= got)


def coverage(st):
    """What the searches covered, computed from run logs and screening decisions."""
    info, runs = st["info"], st["runs"]
    depth = info["depth"] or "standard"
    first = {}
    for p in st["papers"]:
        row = next((st["by_key"][i] for i in p["ids"] if i in st["by_key"]), None) or resolve(st, paper_key(p))
        first.setdefault(p["first"], []).append((row or {}).get("tier", ""))
    table, sources_ok, failed, repaired_failures, capped, cap_runs, got, short_chases = [], set(), [], [], [], [], {}, []
    for i, (name, _, n, persp, lg) in enumerate(runs):
        tiers = first.get(name, [])
        entry = {"run": name, "perspective": persp if persp in PERSPECTIVES else "?", "new": len(tiers),
                 "new_close": sum(1 for t in tiers if t == "close"), "sources": "", "note": ""}
        srcs = (lg or {}).get("sources") or []
        parts = []
        for s in srcs if isinstance(srcs, list) else []:
            if not isinstance(s, dict):
                continue
            status = str(s.get("status", "?"))
            parts.append(f"{s.get('source', '?')}:{status}")
            if status == "ok":  # chase logs list directions (refs, cites), not databases
                sources_ok.add(s.get("source") if s.get("source") in DATABASES else "openalex")
            else:
                by = repaired(runs, i, s.get("source"), "failed")
                (repaired_failures if by else failed).append(
                    f"{name} ({s.get('source', '?')}: {status})" + (f", repaired by {by}" if by else ""))
            if isinstance(s.get("retrieved"), int):
                got[i] = got.get(i, 0) + s["retrieved"]
            if is_capped(s) and not repaired(runs, i, s.get("source"), "capped"):
                limit = ((lg or {}).get("args") or {}).get("limit")
                limit = limit if isinstance(limit, int) else s.get("retrieved") if isinstance(s.get("retrieved"), int) else 0
                total = s.get("reported_total")
                cap_runs.append((i, persp, min(total, 2 * limit) if isinstance(total, int) else 2 * limit))
                if persp == "chase" and isinstance(s.get("retrieved"), int) and s["retrieved"] < CHASE_SAMPLE:
                    short_chases.append(name)
                capped.append(f"{name} ({s.get('source', '?')}: {s.get('retrieved', '?')} of "
                              f"{s.get('reported_total', '?')})")
        entry["sources"] = ", ".join(parts) or ("lookup" if persp == "known" else "copied" if persp == "probe"
                                                 else "no run log" if lg is None else "")
        table.append(entry)
    have = Counter(e["perspective"] for e in table)
    missing = [p for p in REQUIRED[depth] if not have.get(p)]
    search_runs = [e for e in table if e["perspective"] not in NOT_SEARCHES]
    rows = [r for r in st["screening"] if r.get("runs") != "manual"]
    ranked = sorted(rows, key=lambda r: -fnum(r.get("sim")))
    k = top_k(info)
    top_un = [r["key"] for r in ranked[:k] if not r.get("tier")]
    head_un = []
    for p in st["papers"]:
        if p.get("head"):
            row = next((st["by_key"][i] for i in p["ids"] if i in st["by_key"]), None) or resolve(st, paper_key(p))
            if row is not None and not row.get("tier"):
                head_un.append(row["key"])
    # Yield: "no new close paper" means nothing until the records have been screened, and little when the runs
    # since the last close paper were few or tiny, so count the records they added. A low yield is an
    # observation about these queries and sources, not evidence that nothing exists; it is one of the
    # conditions for the top coverage level and a stopping signal, nothing more.
    assessable = bool(rows) and not top_un and not head_un
    last = max((i for i, e in enumerate(search_runs) if e["new_close"] > 0), default=-1)
    since = search_runs[last + 1:]
    since_runs, since_records = len(since), sum(e["new"] for e in since)
    low_yield = assessable and since_runs >= 2 and since_records >= YIELD_RECORDS[depth]
    unresolved = [r for r in st["screening"] if r.get("tier") == "unresolved"]
    unscreened = [r for r in rows if not r.get("tier")]
    other_notes = sorted(os.path.basename(x) for x in glob.glob(os.path.join(st["dir"], "runs", "*-other*.md")))
    web_leads = sum(e["new"] for e in table if e["perspective"] == "known" and re.search(r"web|other", e["run"]))
    manual_rows = [r for r in st["screening"] if r.get("runs") == "manual"]
    close = [r for r in st["screening"] if r.get("tier") == "close"]
    compared = {}
    for c in st["comparison"]:
        row = resolve(st, c.get("key"))
        if row is not None:
            compared.setdefault(row["key"], []).append(c)
    unread = [r["key"] for r in close if not any(c.get("read") in ("method", "full") for c in compared.get(r["key"], []))]
    # Reading is reported next to the search level, not folded into it: an unreachable paper does not make a
    # search small. The main verdict "rests on something unread" when one of its closest papers was not read at
    # method level, or a relation is unknown on an element where the contribution claims to be new, unless a
    # paper that was read already covers the idea.
    main = st["contributions"][0] if st["contributions"] else {}
    main_rows = contribution_rows(st, main.get("id"))
    settled = main.get("verdict") == "already-done" and any(
        covers(c) and c.get("read") in ("method", "full") for c in main_rows)
    ni = [e for e in split(main.get("novel_in"), ";,") if e in ELEMENTS]
    closest_unread = []
    for key in split(main.get("closest")):
        row = resolve(st, key)
        if row is not None and not any(c.get("read") in ("method", "full") for c in compared.get(row["key"], [])
                                       if c.get("contribution") == main.get("id")):
            closest_unread.append(key)
    unknown_core = sorted({c.get("key") for c in main_rows for e in ni if c.get(e) == "unknown"})
    rests = [] if settled else closest_unread + [k for k in unknown_core if k not in closest_unread]
    n_chase = have.get("chase", 0)
    level, why = "adequate", []
    if missing:
        why.append(f"perspectives not run: {missing}")
    if top_un:
        why.append(f"{len(top_un)} of the {k} most similar records are unscreened")
    if head_un:
        why.append(f"{len(head_un)} record(s) from the first {head_n(info)} results of a search are unscreened")
    if not st["papers"]:
        why.append("no search results")
    if why:
        level = "thin"
    elif depth == "paper":
        why = []  # the reference-paper check has no thorough level: its question is the comparison, not recall
    else:
        need = []
        if not low_yield:
            need.append(f"yield not yet low: {since_records} new record(s) in {since_runs} run(s) since the last new "
                        f"close paper (needs at least {YIELD_RECORDS[depth]} in at least 2)")
        if len(sources_ok) < 2:
            need.append("only one database answered")
        if n_chase < max(1, min(3, len(close))):
            need.append(f"{n_chase} citation chase(s) for {len(close)} close paper(s)")
        if failed:
            need.append(f"{len(failed)} source failure(s) not repaired by a rerun of the same query")
        # A keyword run cut at its limit leaves matches unread unless the same query was rerun in full, or later
        # runs of that perspective, each read whole and none trivially small, together retrieved about as much as
        # was left unread (an empty or tiny follow-up clears nothing). Citation chases of much-cited papers are
        # samples by nature and are listed, not counted here.
        capped_idx = {i for i, _, _ in cap_runs}
        open_caps = set()
        for i, pp, needed in cap_runs:
            if pp == "chase":
                continue
            follow = sum(got.get(j, 0) for j, (_, _, _, qq, lg2) in enumerate(runs)
                         if j > i and qq == pp and lg2 and j not in capped_idx and got.get(j, 0) >= 10)
            if follow < max(needed, 10):
                open_caps.add(pp)
        if open_caps:
            need.append(f"keyword runs cut at their limit with too little read after them: {sorted(open_caps)}")
        if short_chases:
            need.append(f"citation chases cut below {CHASE_SAMPLE} records: {sorted(set(short_chases))[:4]} (rerun "
                        "the same chase with a higher --limit)")
        if not need:
            level = "thorough"
        why = need
    chk, anchor_label = recency_anchor(info)
    months = info["recent_months"]
    deep_gaps = []
    if depth == "deep":
        deep_gaps += [f"only {have.get(x, 0)} run(s) for perspective {x} (deep needs 2)" for x in REQUIRED[depth]
                      if 0 < have.get(x, 0) < 2]
        if n_chase < len(close):
            deep_gaps.append(f"{n_chase} citation chase(s) for {len(close)} close paper(s) (deep chases each)")
        if not other_notes and not manual_rows:
            deep_gaps.append("no search of other sources recorded (runs/NN-other-<note>.md, or manual rows)")
    return {"depth": depth, "table": table, "missing": missing, "failed": failed, "repaired": repaired_failures,
            "capped": capped, "low_yield": low_yield, "assessable": assessable,
            "sources_ok": sorted(x for x in sources_ok if x), "top_k": k, "head_n": head_n(info),
            "refs": info["refs"],
            "top_unscreened": top_un, "head_unscreened": head_un, "since": (since_records, since_runs),
            "unresolved": unresolved, "unscreened": unscreened,
            "other_notes": other_notes, "web_leads": web_leads, "deep_gaps": deep_gaps,
            "anchor_label": anchor_label, "months": months, "closest_unread": [] if settled else closest_unread,
            "n_close_read": len(close) - len(unread), "rests_on_unread": rests,
            "independent": any("independent" in name for name, _, _, pp, _ in runs if pp == "known"),
            "close": close, "unread_close": unread, "level": level, "why": why,
            "n_records": len(rows), "n_screened": sum(1 for r in rows if r.get("tier")),
            "tiers": Counter(r.get("tier") or "unscreened" for r in st["screening"]),
            "recent_close": [r for r in close if is_recent(r.get("date"), chk, months)],
            "recent_related": [r for r in st["screening"] if r.get("tier") == "related"
                               and is_recent(r.get("date"), chk, months)],
            "checked": chk, "manual": manual_rows}


def coverage_lines(cov):
    lines = ["| Run | Perspective | Sources | New papers | New close |", "|---|---|---|---|---|"]
    for e in cov["table"]:
        lines.append(f"| {e['run']} | {e['perspective']} | {e['sources']} | {e['new']} | {e['new_close']} |")
    lines += ["", (f"- Depth paper: the idea is compared with {cov['refs']} reference papers (ScientistTwo App. A.2)."
                   if cov["depth"] == "paper" else
                   f"- Depth {cov['depth']}; required perspectives: {', '.join(REQUIRED[cov['depth']])}"
                   + (f"; **not run: {', '.join(cov['missing'])}**" if cov["missing"] else "; all run") + "."),
              f"- Databases that answered: {', '.join(cov['sources_ok']) or 'none'}."
              + (f" Failures not repaired: {'; '.join(cov['failed'])}." if cov["failed"] else "")
              + (f" Failures repaired by a later run of the same query: {'; '.join(cov['repaired'])}."
                 if cov["repaired"] else ""),
              f"- Runs cut at their limit (more matches exist than were retrieved): "
              f"{'; '.join(cov['capped']) if cov['capped'] else 'none'}.",
              f"- Records: {cov['n_records']} distinct, {cov['n_screened']} screened ("
              + ", ".join(f"{t} {cov['tiers'].get(t, 0)}" for t in TIERS) + f"); the {cov['top_k']} most similar "
              + ("are all screened" if not cov["top_unscreened"] else f"include {len(cov['top_unscreened'])} unscreened")
              + f"; the first {cov['head_n']} results of each relevance-sorted search "
              + ("are all screened" if not cov["head_unscreened"] else f"include {len(cov['head_unscreened'])} unscreened")
              + f"; {len(cov['unscreened'])} record(s) unscreened beyond those floors (the tool cannot see which "
                "titles were skimmed or filtered: assessment.md says)"
              + (f"; {len(cov['unresolved'])} unresolved lead(s)" if cov["unresolved"] else "") + ".",
              "- Other sources (web, code repositories, OpenReview, library documentation): "
              + (f"{len(cov['other_notes'])} search note(s) in runs/, {len(cov['manual'])} find(s) added by hand, "
                 f"{cov['web_leads']} paper(s) brought in by lookup (runs named NN-known-web...)"
                 if cov["other_notes"] or cov["manual"] or cov["web_leads"] else "not searched") + ".",
              f"- Yield: {cov['since'][0]} new record(s) in {cov['since'][1]} search run(s) since the last new "
              f"close paper (the top level needs at least {YIELD_RECORDS[cov['depth']]} in at least 2): "
              + ("low, a stopping signal for these queries and sources, not evidence that nothing exists"
                 if cov["low_yield"] else "still finding close work, or too few records since"
                 if cov["assessable"] else "not assessable until the required records are screened") + ".",
              f"- **Search coverage: {cov['level']}**" + (f" ({'; '.join(cov['why'])})" if cov["why"] else "")
              + ". The level describes the logged search, not the chance that something was missed.",
              reading_line(cov)]
    return lines


def reading_line(cov):
    return (f"- **Reading: {cov['n_close_read']} of {len(cov['close'])} close paper(s) read at method level or "
            f"better; the main verdict rests on something unread: "
            + ("no" if not cov["rests_on_unread"] else "yes ("
               + "; ".join(x for x in (
                   f"closest paper(s) not read: {', '.join(cov['closest_unread'])}" if cov["closest_unread"] else "",
                   "relation unknown where the contribution claims to be new: "
                   + ", ".join(k for k in cov["rests_on_unread"] if k not in cov["closest_unread"])
                   if any(k not in cov["closest_unread"] for k in cov["rests_on_unread"]) else "") if x) + ")")
            + "**.")


def cmd_coverage(a):
    st = load(a.dir)
    print("\n".join(coverage_lines(coverage(st))))
    return 0


# ---------------------------------------------------------------- check

def contribution_rows(st, cid):
    return [c for c in st["comparison"] if c.get("contribution") == cid]


def all_same(c):
    rel = [c.get(e, "") for e in ELEMENTS if c.get(e, "") != "na"]
    return bool(rel) and all(r == "same" for r in rel)


def covers(c):
    """A row that can carry 'already-done': same on every applicable element, and the comparison is not hollow
    (the problem applies, and so does the mechanism or the claim)."""
    return all_same(c) and c.get("problem") == "same" and "same" in (c.get("mechanism"), c.get("claim"))


def problems_of(st):
    d, info, problems, warnings = st["dir"], st["info"], [], []
    if not info["exists"]:
        problems.append("idea.md is missing (run init)")
    else:
        if info["depth"] is None:
            problems.append(f"idea.md: needs exactly one line '- depth:' with one of {DEPTHS} (found {info['depths']})")
        if not re.match(r"\d{4}-\d{2}-\d{2}", info.get("checked") or ""):
            problems.append("idea.md: '- checked on:' needs a date YYYY-MM-DD (the verdict is dated)")
        idea = strip_placeholders(info["sections"].get("idea", "")).strip()
        if not idea:
            problems.append("idea.md: section 'Idea' is empty or still a placeholder")
        for e in ELEMENTS:
            v = info["elements"].get(e, "")
            if not v or has_placeholder(v):
                problems.append(f"idea.md: element '{e}' is missing or still a placeholder (write 'none' if the idea "
                                "has nothing specific there)")
        if has_placeholder(info["sections"].get("vocabulary", "")):
            warnings.append("idea.md: 'Vocabulary' still contains placeholders: record the other names found")
        rr = info.get("refs_raw")
        if rr is not None and not re.match(r"^\d{1,2}$", rr):
            problems.append(f"idea.md: '- reference papers:' must be a whole number (found {rr!r})")
        raw = info.get("recent_months_raw")
        if raw is not None and not (re.match(r"^\d{1,3}$", raw) and int(raw) > 0):
            problems.append(f"idea.md: '- recent months:' must be a whole number of months (found {raw!r})")
    cov = coverage(st)
    if not st["runs"]:
        problems.append("runs/ has no search output: run the searches (researchrsi novelty search, researchrsi lit) before screening")
    for name, _, n, persp, lg in st["runs"]:
        if persp not in PERSPECTIVES:
            problems.append(f"runs/{name}.jsonl: name it NN-<perspective>[-note].jsonl with a perspective in "
                            f"{PERSPECTIVES}")
        elif lg is None and persp not in NOT_SEARCHES:
            warnings.append(f"runs/{name}.jsonl has no .run.json log: sources and caps of this run are unknown")
    if cov["missing"]:
        problems.append(f"perspectives required at depth {cov['depth']} but not run: {cov['missing']}")
    if cov["failed"]:
        warnings.append(f"source failures not repaired: {cov['failed'][:6]}"
                        + (f" and {len(cov['failed']) - 6} more" if len(cov["failed"]) > 6 else "")
                        + "; rerun the same query under a new run number (a successful rerun repairs this; the "
                          "failure stays in the Searches table), or use another source and say so")
    if cov["capped"]:
        warnings.append(f"runs cut at their limit: {cov['capped'][:6]}"
                        + (f" and {len(cov['capped']) - 6} more" if len(cov["capped"]) > 6 else "")
                        + "; the unread remainder may hold close work (rerun the same query with a higher --limit "
                          "under a new run number, which repairs this, or partition it by year or sub-topic so the "
                          "parts together cover the question, and say so)")
    if st["papers"] and not st["screening"]:
        problems.append("screening.csv is missing: run pool")
    keys = Counter(r.get("key", "").lower() for r in st["screening"])
    for k, n in keys.items():
        if n > 1 or not k:
            problems.append(f"screening.csv: empty or repeated key {k!r}")
    in_pool = set()
    for p in st["papers"]:
        if any(i in st["by_key"] for i in p["ids"]) or resolve(st, paper_key(p)):
            in_pool.add(id(p))
    if len(in_pool) < len(st["papers"]):
        problems.append(f"{len(st['papers']) - len(in_pool)} paper(s) in runs/ are not in screening.csv: run pool again")
    for r in st["screening"]:
        if r.get("tier") and r["tier"] not in TIERS:
            problems.append(f"screening {r.get('key')}: tier {r['tier']!r} not in {TIERS}")
        if r.get("tier") in ("close", "related") and not r.get("note"):
            warnings.append(f"screening {r.get('key')}: a {r['tier']} paper needs a note (what it shares with the idea)")
        if r.get("tier") == "unresolved" and not r.get("note"):
            warnings.append(f"screening {r.get('key')}: an unresolved lead needs a note (why it could not be screened)")
    if cov["unresolved"]:
        warnings.append(f"{len(cov['unresolved'])} unresolved lead(s) in screening.csv (first: "
                        f"{[r['key'] for r in cov['unresolved'][:4]]}): records that could not be screened. Resolve "
                        "them (paper page, another database, the citing paper's reference list) or leave them "
                        "listed in the report as open leads; they do not count as cleared")
    if cov["top_unscreened"]:
        problems.append(f"{len(cov['top_unscreened'])} of the {cov['top_k']} records most similar to the idea are "
                        f"unscreened (first: {cov['top_unscreened'][:5]}); screen them from their abstracts")
    if cov["head_unscreened"]:
        problems.append(f"{len(cov['head_unscreened'])} record(s) that a database ranked in its first {cov['head_n']} for a "
                        f"search are unscreened (first: {cov['head_unscreened'][:5]}); list them with 'show --head'")
    for g in cov["deep_gaps"]:
        problems.append(f"depth deep: {g}")
    if cov["depth"] == "deep" and not cov["independent"]:
        warnings.append("depth deep: no runs/NN-known-independent*.jsonl from a separate searcher")
    if cov["depth"] not in ("quick", "paper") and not (cov["other_notes"] or cov["manual"] or cov["web_leads"]):
        warnings.append("other sources (web, code repositories, library documentation) were not searched: record a "
                        "search in runs/NN-other-<note>.md, or say next to the verdict that none was made")
    main_verdict = (st["contributions"][0].get("verdict") if st["contributions"] else "")
    if cov["rests_on_unread"] and main_verdict != "undetermined":
        warnings.append(f"the main verdict rests on something unread ({cov['rests_on_unread']}): a closest paper "
                        "compared from its abstract, or an 'unknown' relation where the contribution claims to be "
                        "new. Say so next to the verdict, or use the verdict undetermined when that paper decides it")
    contribs = OrderedDict()
    if not st["contributions"]:
        problems.append("contributions.csv has no rows: state at least the main contribution as C1")
    for c in st["contributions"]:
        cid = c.get("id", "")
        if not cid or cid in contribs:
            problems.append(f"contributions.csv: empty or repeated id {cid!r}")
            continue
        contribs[cid] = c
        if not c.get("statement") or has_placeholder(c["statement"]):
            problems.append(f"contribution {cid}: statement is missing or still a placeholder")
        ni = split(c.get("novel_in"), ";,")
        if not ni or any(x not in ELEMENTS for x in ni):
            problems.append(f"contribution {cid}: novel_in must name the element(s) where it claims to be new, "
                            f"from {ELEMENTS}, separated by ';' (found {c.get('novel_in')!r})")
    comp_keys = {}
    for i, c in enumerate(st["comparison"], 2):
        where = f"comparison.csv line {i}"
        if c.get("contribution") not in contribs:
            problems.append(f"{where}: contribution {c.get('contribution')!r} is not in contributions.csv")
        row = resolve(st, c.get("key"))
        if row is None:
            problems.append(f"{where}: paper {c.get('key')!r} is not in screening.csv (search for it, or add a manual row)")
        else:
            comp_keys.setdefault(row["key"], []).append(c)
            if row.get("tier") not in ("close", "related"):
                problems.append(f"{where}: {c.get('key')} is compared but its tier is {row.get('tier')!r}; "
                                "set it to close or related")
        for e in ELEMENTS:
            if c.get(e) not in RELATIONS:
                problems.append(f"{where}: {e} must be one of {RELATIONS} (found {c.get(e)!r})")
        if c.get("read") not in READ:
            problems.append(f"{where}: read must be one of {READ} (found {c.get('read')!r})")
        elif c["read"] != "abstract" and not c.get("locations"):
            problems.append(f"{where}: read is {c['read']} but 'locations' is empty (Sec, Tab, Eq where the paper "
                            "shows each relation)")
        # Chronology matters for recent work: a contribution found only in a later revision must not be
        # backdated to the first posting, so the version read is recorded for papers inside the recent window.
        if (row is not None and c.get("read") in ("method", "full") and not c.get("version")
                and is_recent(row.get("date"), cov["checked"], cov["months"])):
            warnings.append(f"{where}: {c.get('key')} is dated within {cov['months']} months of {cov['anchor_label']} "
                            "but 'version' is empty: record the version read and its date (arXiv v2 2026-03, "
                            "ICML 2026 camera-ready), since a later revision may hold what the first posting did not")
        if not c.get("difference") and not all_same(c):
            problems.append(f"{where}: 'difference' is empty: say what differs, or mark every element same")
        if c.get("read") == "abstract" and any(c.get(e) == "same" for e in ("mechanism", "claim")):
            warnings.append(f"{where}: mechanism or claim judged 'same' from an abstract; read the method and "
                            "experiments, or use 'unknown' when the full text is unreachable")
    for r in cov["close"]:
        if r["key"] not in comp_keys:
            problems.append(f"close paper {r['key']} has no row in comparison.csv")
    for cid, c in contribs.items():
        v = c.get("verdict", "")
        rows = contribution_rows(st, cid)
        if v not in VERDICTS:
            problems.append(f"contribution {cid}: verdict must be one of {VERDICTS} (found {v!r})")
            continue
        closest = split(c.get("closest"))
        for k in closest:
            if resolve(st, k) is None:
                problems.append(f"contribution {cid}: closest paper {k!r} is not in screening.csv")
            elif not any(resolve(st, x.get("key")) is resolve(st, k) for x in rows):
                problems.append(f"contribution {cid}: closest paper {k} has no comparison row for {cid}")
        covering = [x for x in rows if covers(x)]
        hollow = [x for x in rows if all_same(x) and not covers(x)]
        if hollow and not covering:
            warnings.append(f"contribution {cid}: {hollow[0].get('key')} is 'same' wherever it is compared, but the "
                            "problem, or both mechanism and claim, are 'na': too little is compared to call it covered")
        ni = [e for e in split(c.get("novel_in"), ";,") if e in ELEMENTS]
        # A paper that is 'same' on the mechanism counts whatever its problem: a known mechanism on another
        # problem is a transfer. A paper that matches only on setting, information, claim or problem counts
        # when it addresses the same or an overlapping problem.
        core = [x for x in rows if ni and all(x.get(e) == "same" for e in ni)
                and ("mechanism" in ni or x.get("problem") in ("same", "partial"))]
        if covering and v != "already-done":
            problems.append(f"contribution {cid}: {covering[0].get('key')} is 'same' on every element, so the verdict "
                            f"is already-done, not {v}; or correct the relations")
        if v == "already-done":
            if not covering:
                problems.append(f"contribution {cid}: already-done needs a compared paper that is 'same' on every "
                                "applicable element; otherwise the verdict is partial-overlap")
            elif not any(x.get("read") in ("method", "full") for x in covering):
                problems.append(f"contribution {cid}: already-done rests on an abstract; read the covering paper's "
                                "method and experiments first")
            if not closest:
                problems.append(f"contribution {cid}: already-done needs 'closest' (the covering paper)")
        if v == "partial-overlap":
            if not closest:
                problems.append(f"contribution {cid}: partial-overlap needs 'closest' (paper keys, ';' separated)")
            if not c.get("delta"):
                problems.append(f"contribution {cid}: partial-overlap needs 'delta' (what remains new, and why it matters)")
            if c.get("delta_kind") not in DELTA_KINDS:
                problems.append(f"contribution {cid}: partial-overlap needs 'delta_kind', one of {DELTA_KINDS} "
                                f"(found {c.get('delta_kind')!r})")
        if v == "no-close-prior-work":
            if core and core[0].get("problem") not in ("same", "partial"):
                problems.append(f"contribution {cid}: {core[0].get('key')} is 'same' on {ni}, where {cid} claims to "
                                "be new; a known mechanism on another problem is a transfer, so the verdict is "
                                "partial-overlap and novel_in should name setting or problem")
            elif core:
                problems.append(f"contribution {cid}: {core[0].get('key')} is 'same' on {ni}, the elements where "
                                f"{cid} claims to be new, so the verdict cannot be no-close-prior-work")
            if not closest and any(r.get("tier") in ("close", "related") for r in st["screening"]):
                warnings.append(f"contribution {cid}: name the nearest papers in 'closest' even when none is close, "
                                "so the reader can judge the distance")
            if any(x.get(e) == "unknown" for x in rows for e in ELEMENTS):
                warnings.append(f"contribution {cid}: a compared paper has an 'unknown' relation; the verdict leans "
                                "on something unread")
            if cov["unresolved"]:
                warnings.append(f"contribution {cid}: no-close-prior-work with {len(cov['unresolved'])} unresolved "
                                "lead(s) in the pool; name them under 'What would change the verdict'")
            if cov["level"] == "thin":
                warnings.append(f"contribution {cid}: no-close-prior-work on thin search coverage is weak evidence; "
                                "say so wherever the verdict is repeated")
        if v == "undetermined":
            # Allowed only when the files show what is unresolved: a closest paper not read at method level, or
            # an unknown relation on an element where the contribution claims to be new.
            unread_closest = [k for k in closest if resolve(st, k) is not None and not any(
                x.get("read") in ("method", "full") for x in rows if resolve(st, x.get("key")) is resolve(st, k))]
            unknown_core = [x.get("key") for x in rows if any(x.get(e) == "unknown" for e in ni)]
            if not closest:
                problems.append(f"contribution {cid}: undetermined needs 'closest' (the paper(s) whose reading would "
                                "decide the verdict)")
            elif not unread_closest and not unknown_core:
                problems.append(f"contribution {cid}: undetermined, but every closest paper was read at method level "
                                f"and no relation is unknown on {ni or 'the claimed elements'}: nothing is unresolved, "
                                "so decide between partial-overlap and no-close-prior-work")
            if not c.get("delta"):
                problems.append(f"contribution {cid}: undetermined needs 'delta': what is missing (the paper, the "
                                "section, the version) and the next action that would resolve it")
    problems += score_problems(st, contribs, cov)
    ap = os.path.join(d, "assessment.md")
    if not os.path.exists(ap):
        problems.append("assessment.md is missing")
    else:
        text = read_text(ap)
        for sec in ("Position", "Must compare against", "What would change the verdict"):
            m = re.search(rf"^##\s+{re.escape(sec)}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
            if not m or not strip_placeholders(m.group(1)).strip():
                problems.append(f"assessment.md: section '{sec}' is missing or still a placeholder")
        said = text + " " + " ".join(f"{c.get('statement', '')} {c.get('delta', '')}" for c in contribs.values())
        hits = sorted({m.group(0).lower() for pat in OVERCLAIM for m in re.finditer(pat, said, re.I)})
        if hits:
            warnings.append(f"wording a search cannot support: {hits}. Say what was searched and what was found")
    return problems, warnings, cov, contribs


def cmd_check(a):
    st = load(a.dir)
    problems, warnings, cov, contribs = problems_of(st)
    for p in problems:
        print(f"PROBLEM {p}")
    for w in warnings:
        print(f"WARNING {w}")
    verdicts = ", ".join(f"{cid} {c.get('verdict') or 'no verdict'}" for cid, c in contribs.items()) or "none"
    print(f"{len(st['runs'])} runs, {cov['n_records']} papers ({cov['n_screened']} screened, {len(cov['close'])} close, "
          f"{cov['n_close_read']} read), {len(st['comparison'])} comparisons; verdicts: {verdicts}; "
          f"search coverage {cov['level']}: "
          f"{len(problems)} problems, {len(warnings)} warnings")
    return 1 if problems else 0


# ---------------------------------------------------------------- report

def md_cell(s):
    return re.sub(r"\s+", " ", str(s or "")).replace("|", "/")


def cmd_report(a):
    st = load(a.dir)
    problems, warnings, cov, contribs = problems_of(st)
    if problems:
        for p in problems:
            print(f"PROBLEM {p}")
        sys.exit(f"report not written: {len(problems)} problem(s); run check")
    info, d = st["info"], a.dir
    main = next(iter(contribs.values()))
    title = lambda k: md_cell((resolve(st, k) or {}).get("title", k))
    date = lambda k: (resolve(st, k) or {}).get("date", "")
    L = ["---", f"idea: {info['title']}", f"verdict: {main['verdict']}", f"novelty_score: {main.get('score')}",
         f"search_coverage: {cov['level']}",
         f"close_read: {cov['n_close_read']} of {len(cov['close'])}",
         f"rests_on_unread: {'yes' if cov['rests_on_unread'] else 'no'}",
         f"unresolved_leads: {len(cov['unresolved'])}",
         f"recent_window: {cov['months']} months before {cov['anchor_label']}",
         f"checked_on: {info['checked']}", f"depth: {cov['depth']}"]
    if cov["depth"] == "paper":
        L.append(f"reference_papers: {cov['refs']}")
    L += ["---", "",
         f"# Novelty check: {info['title']}", "",
         f"Checked on {info['checked']}. This is a dated statement about what the searches below found, not a "
         "guarantee: work that is unindexed, phrased in other terms or posted after this date is not covered.", "",
         "## Idea", "", info["sections"].get("idea", ""), ""]
    L += [f"- {e}: {info['elements'].get(e, '')}" for e in ELEMENTS]
    L += ["", "## Verdict", "",
          "| Contribution | Claims to be new in | Verdict | Score | Closest work | What remains new | Kind of difference |",
          "|---|---|---|---|---|---|---|"]
    for cid, c in contribs.items():
        close = "; ".join(f"{title(k)} ({date(k) or '?'}, {k})" for k in split(c.get("closest"))) or "none found"
        L.append(f"| {cid}: {md_cell(c['statement'])} | {md_cell(c.get('novel_in'))} | **{c['verdict']}** | "
                 f"{md_cell(c.get('score')) or '-'} | {close} | "
                 f"{md_cell(c.get('delta')) or ('nothing: covered' if c['verdict'] == 'already-done' else '')} | "
                 f"{md_cell(c.get('delta_kind'))} |")
    if any(c.get("verdict") == "partial-overlap" and c.get("delta_kind") == "cosmetic" for c in contribs.values()):
        L += ["", "A contribution whose remaining difference is cosmetic survives as a replication or an application, "
              "not as a new method."]
    L += ["", "Verdict values: `no-close-prior-work` (nothing compared matches the idea where it claims to be new), "
          "`partial-overlap` (the closest work shares part of it; the remaining difference is stated), `already-done` "
          "(a paper read in its method and experiments matches on every element), `undetermined` (the paper that "
          "would decide could not be read, or a relation is unknown where the idea claims to be new; the column "
          "'What remains new' then says what is missing and the next action).", "",
          "Kinds of difference: `cosmetic` (another dataset, backbone or scale with no reason for different "
          "behavior), `weak-combination` (known parts combined), `evaluation` (the same thing tested where or how it "
          "was not, or with stronger evidence), `substantive` (a different mechanism, explanation or requirement).", "",
          f"Search coverage: **{cov['level']}**" + (f" ({'; '.join(cov['why'])})" if cov["why"] else "") + ".",
          reading_line(cov)[2:], "",
          "## Comparison with the closest work", "",
          "| Contribution | Paper | " + " | ".join(ELEMENTS) + " | Read | Where | Difference |",
          "|---" * (len(ELEMENTS) + 5) + "|"]
    for c in st["comparison"]:
        L.append(f"| {c['contribution']} | {title(c['key'])} ({date(c['key']) or '?'}, {c['key']}) | "
                 + " | ".join(c.get(e, "") for e in ELEMENTS)
                 + f" | {c.get('read', '')}" + (f" ({md_cell(c['version'])})" if c.get("version") else "")
                 + f" | {md_cell(c.get('locations'))} | {md_cell(c.get('difference'))} |")
    if not st["comparison"]:
        L.append("| | no paper was close enough to compare | | | | | | | | |")
    related = [r for r in st["screening"] if r.get("tier") == "related"]
    if related:
        L += ["", "## Related, not close", ""]
        L += [f"- {md_cell(r['title'])} ({r.get('date') or '?'}, {r['key']}): {md_cell(r.get('note'))}"
              for r in related[:a.related]]
        if len(related) > a.related:
            L.append(f"- and {len(related) - a.related} more in screening.csv")
    if cov["unresolved"]:
        L += ["", "## Unresolved leads", "",
              f"{len(cov['unresolved'])} record(s) could not be screened (no abstract or reachable page, or a garbled "
              "reference). They are open leads, not cleared ones:", ""]
        L += [f"- {md_cell(r['title']) or '(no title)'} ({r.get('date') or '?'}, {r['key']}): {md_cell(r.get('note'))}"
              for r in cov["unresolved"][:a.related]]
        if len(cov["unresolved"]) > a.related:
            L.append(f"- and {len(cov['unresolved']) - a.related} more in screening.csv")
    rec = cov["recent_close"] + cov["recent_related"]
    L += ["", "## Recent and possibly concurrent work", ""]
    if rec:
        L += [f"{len(cov['recent_close'])} close and {len(cov['recent_related'])} related paper(s) are dated within "
              f"{cov['months']} months before {cov['anchor_label']} (year-only dates are counted generously):", ""]
        L += [f"- {md_cell(r['title'])} ({r.get('date') or '?'}, {r['key']}, {r['tier']})" for r in rec[:a.related]]
        L += ["", f"The {cov['months']}-month window is a listing aid chosen for this check, not any venue's "
              "definition of concurrent work. Whether these count as prior or concurrent depends on the target "
              "venue's current policy, the submission date and each paper's first public date (the comparison "
              "table's version column): check the policy; do not decide it from this list. Several recent papers "
              "on the same question mean the idea may be published by others first."]
    else:
        L.append(f"No close or related paper found is dated within {cov['months']} months before {cov['anchor_label']}.")
    ap = read_text(os.path.join(d, "assessment.md"))
    L += ["", re.sub(r"^#\s+Assessment\s*\n", "## Assessment\n", ap.strip(), count=1)
          .replace("\n## ", "\n### "), "", "## Searches", ""]
    L += coverage_lines(cov)
    if warnings:
        L += ["", "## Open warnings", ""] + [f"- {w}" for w in warnings]
    L += ["", "## Before relying on this later", "",
          "Rerun the `recent` and `chase` searches and `pool` before a submission or after a few months; add the new "
          "runs with higher numbers, screen what is new, and regenerate this report.", ""]
    out = os.path.join(d, "report.md")
    write_text(out, "\n".join(L))
    write_text(os.path.join(d, "novelty.json"), json.dumps(novelty_record(st, main, cov), ensure_ascii=False,
                                                           indent=1) + "\n")
    print(f"wrote {show_path(out)} and novelty.json: verdict {main['verdict']}, novelty score {main.get('score')} (main contribution "
          f"{main['id']}), search coverage {cov['level']}, {len(warnings)} open warning(s)")
    return 0


# ---------------------------------------------------------------- apply

def cmd_apply(a):
    st = load(a.dir)
    problems, _, cov, contribs = problems_of(st)
    rp = os.path.join(a.dir, "report.md")
    if problems or not os.path.exists(rp):
        sys.exit("card not changed: run check until it reports no problems, then report")
    main = next(iter(contribs.values()))
    m = re.search(r"^verdict:\s*(\S+)", read_text(rp), re.M)
    ms = re.search(r"^novelty_score:\s*(\S+)", read_text(rp), re.M)
    if not m or m.group(1) != main["verdict"] or not ms or ms.group(1) != str(main.get("score")):
        sys.exit("card not changed: report.md is older than contributions.csv; run report again")
    with open(a.card, encoding="utf-8-sig", newline="") as f:  # newline="" keeps CRLF visible
        text = f.read()
    fm = re.match(r"^(---[ \t]*\r?\n)(.*?)(\r?\n---[ \t]*\r?\n)(.*)$", text, re.S)
    if not fm:
        sys.exit(f"{a.card}: no front matter between '---' lines")
    idea_dir = os.path.dirname(os.path.dirname(os.path.abspath(a.card)))
    verdict = main["verdict"]
    report_rel = os.path.relpath(rp, idea_dir).replace("\\", "/")
    if verdict == "undetermined":
        # No card value says "could not decide": the card keeps its probe status and gets the report path, so the
        # reader finds what is missing there. `closest` is left too: the probe's value is a decision of its own.
        new = OrderedDict([("novelty_score", str(main["score"])), ("novelty_report", report_rel)])
    else:
        new = OrderedDict([("novelty", CARD_NOVELTY[verdict]),
                           ("closest", "; ".join(split(main.get("closest")))),
                           ("novelty_score", str(main["score"])),
                           ("novelty_report", report_rel)])
    if a.drop and verdict != "already-done":
        sys.exit(f"card not changed: --drop records the user's decision to drop a covered idea, and the verdict is "
                 f"{verdict}, not already-done")
    if a.drop:
        # The status is the user's decision: apply changes it only when told to.
        new["status"] = "dropped"
        new["reason"] = f"novelty check {st['info']['checked']}: covered by {new['closest']}; dropped at the user's decision"
    lines, seen = [], set()
    for line in fm.group(2).splitlines():
        kv = re.match(r"^\s*([A-Za-z_]+)\s*:", line)
        k = kv.group(1).lower() if kv else None
        if k in new:
            # The card's old 'closest' came from a quick probe: it is replaced, or removed when the check names none.
            if k not in seen and new[k]:
                lines.append(f"{k}: {new[k]}")
            seen.add(k)
        else:
            lines.append(line)
    rest = [f"{k}: {v}" for k, v in new.items() if k not in seen and v]
    at = max([i + 1 for i, line in enumerate(lines) if re.match(r"^\s*(closest|novelty)\s*:", line)] or [len(lines)])
    lines[at:at] = rest
    eol = "\r\n" if text.count("\r\n") > text.count("\n") / 2 else "\n"  # keep the card's line endings
    out = fm.group(1) + eol.join(lines) + eol + "---" + eol + fm.group(4)
    with open(a.card, "w", encoding="utf-8", newline="") as f:
        f.write(out)
    kind = main.get("delta_kind")
    print(f"{show_path(a.card)}: " + ", ".join(f"{k}: {v or '(removed)'}" for k, v in new.items())
          + f". Search coverage was {cov['level']}; repeat that next to the verdict.")
    if verdict == "undetermined":
        print("The verdict is undetermined, so the card's novelty status and closest work were left as they were; "
              "the provisional score and the report path were added. Resolve what 'delta' names, rerun check and report, then apply again.")
    if verdict == "already-done" and not a.drop:
        print("The card's status was not changed: whether a covered idea is dropped, replicated with a purpose or "
              "reshaped into a new card is the user's decision (researchrsi ideas check reports the pending decision as a "
              "problem until it is made). When the user decides to drop it, rerun apply with --drop.")
    print("Still to do by hand:\n"
          f"  1. Rewrite the card's '## Closest prior work' section from report.md (name {split(main.get('closest'))[:1] or 'the nearest papers'}"
          "; researchrsi ideas check warns while it does not).\n"
          "  2. Tell the user if the card's originality score no longer fits"
          + (f" (the remaining difference is {kind})" if kind else "") + "; the score is theirs to change.\n"
          "  3. Add a dated line to '## Log' in the idea folder's brief.md, then run researchrsi ideas check on that folder.")
    return 0


def score_problems(st, contribs, cov):
    """The novelty score of the main contribution, and at depth paper the comparison with the reference papers."""
    problems = []
    if not contribs:
        return problems
    items = list(contribs.items())
    cid, main = items[0]
    raw = (main.get("score") or "").strip()
    if not re.fullmatch(r"[1-5]", raw):
        problems.append(f"contribution {cid}: score must be an integer from 1 to 5, the novelty score that ranks the "
                        f"seed pool (found {raw!r})")
    else:
        sc, v, kind = int(raw), main.get("verdict"), main.get("delta_kind")
        rule = None
        if v == "already-done" and sc != 1:
            rule = "already-done takes score 1"
        elif v == "no-close-prior-work" and sc < 4:
            rule = "no-close-prior-work takes score 4 or 5"
        elif v == "partial-overlap":
            hi = 2 if kind == "cosmetic" else 3 if kind == "weak-combination" else 4
            if not 2 <= sc <= hi:
                rule = f"partial-overlap with a {kind or 'stated'} delta takes a score from 2 to {hi}"
        if rule:
            problems.append(f"contribution {cid}: score {sc} disagrees with the verdict ({rule})")
    for ocid, c in items[1:]:
        r = (c.get("score") or "").strip()
        if r and not re.fullmatch(r"[1-5]", r):
            problems.append(f"contribution {ocid}: score must be empty or an integer from 1 to 5 (found {r!r})")
    if cov["depth"] == "paper":
        need = min(cov["refs"], cov["n_records"] + len(cov["manual"]))
        compared = set()
        for c in st["comparison"]:
            row = resolve(st, c.get("key"))
            if c.get("contribution") == cid and row is not None:
                compared.add(row["key"])
        if len(compared) < need:
            problems.append(f"depth paper: {cid} is compared with {len(compared)} paper(s), but the check compares the "
                            f"idea with {need} reference paper(s) (ScientistTwo App. A.2): add rows to comparison.csv "
                            "for the most relevant retrieved papers (tier close or related)")
    return problems


def idea_id(st):
    """The card id when idea.md's source is a card, else the check folder's name."""
    src = st["info"].get("source") or ""
    p = os.path.join(st["dir"], src) if src else ""
    if p and os.path.isfile(p):
        meta, _ = card_parts(p)
        if meta.get("id"):
            return meta["id"]
    return st["info"]["title"]


def novelty_record(st, main, cov):
    """The machine-readable verdict that gs/state.py reads (`researchrsi idea add --novelty`)."""
    refs, seen = [], set()
    for c in contribution_rows(st, main.get("id")):
        row = resolve(st, c.get("key"))
        if row is None or row["key"] in seen:
            continue
        seen.add(row["key"])
        refs.append({"key": row["key"], "title": row.get("title", ""), "date": row.get("date", ""),
                     "tier": row.get("tier", ""), "read": c.get("read", "")})
    return {"idea": idea_id(st), "score": int(main["score"]), "verdict": main["verdict"],
            "novel": main["verdict"] != "already-done", "references": refs, "closest": split(main.get("closest")),
            "report": "report.md", "checked_on": st["info"].get("checked"), "depth": cov["depth"],
            "reference_papers": cov["refs"], "search_coverage": cov["level"]}


# ---------------------------------------------------------------- search (calls gs/lit.py in-process)

def next_run_path(d, perspective, note=None):
    nums = [n for _, _, n, _, _ in list_runs(d) if n is not None]
    tail = re.sub(r"[^a-z0-9]+", "-", (note or "").lower()).strip("-")
    name = f"{max(nums, default=0) + 1:02d}-{perspective}" + (f"-{tail}" if tail else "")
    return os.path.join(d, "runs", name + ".jsonl")


def cmd_search(a):
    info = parse_idea(a.dir)
    if not info["exists"]:
        sys.exit(f"researchrsi novelty search: {show_path(os.path.join(a.dir, 'idea.md'))} is missing: run init first")
    depth = info["depth"] or "standard"
    if a.known:
        out = next_run_path(a.dir, "known", a.note)
        got = lit.lookup_lines(a.known)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            for line, _ in got:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        bad = [line["query"] for line, ok in got if not ok]
        print(f"wrote {show_path(out)}: {len(got) - len(bad)} of {len(got)} paper(s) verified"
              + (f"; not verified: {bad}" if bad else ""))
        return 1 if bad else 0
    if a.perspective in NOT_SEARCHES:
        sys.exit(f"researchrsi novelty search: '{a.perspective}' runs are lookups or copies, not searches; use --known IDS")
    out = next_run_path(a.dir, a.perspective, a.note)
    try:
        if a.perspective == "chase":
            if not a.id:
                sys.exit("researchrsi novelty search: a chase needs --id (the paper to chase from)")
            code = lit.run_chase(out, a.id, a.direction, "citations" if a.sort == "relevance" else a.sort,
                                 a.from_year, a.limit or 300)
        else:
            code = lit.run_search(out, block=a.block, query=a.query, exclude=a.exclude, field=a.field,
                                  source=a.source, from_year=a.from_year, to_year=a.to_year, sort=a.sort,
                                  limit=a.limit or SEARCH_LIMIT[depth])
    except lit.LitError as e:
        sys.exit(f"researchrsi novelty search: {e}")
    print(f"wrote {show_path(out)}; next: researchrsi novelty pool {a.dir}")
    return code


# ---------------------------------------------------------------- CLI

def add_parsers(sub):
    import argparse
    top = sub.add_parser("novelty", help="novelty check of one idea: init, search, pool, show, tier, coverage, "
                                         "check, report, apply",
                         description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ns = top.add_subparsers(dest="novelty_cmd", metavar="<subcommand>")
    ns.required = True
    p = ns.add_parser("init", help="create the check folder with templates")
    p.add_argument("dir", help="research/ideas/<slug>/novelty/<card id>, or research/novelty/<slug>")
    p.add_argument("--card", help="idea card to take the idea and its probes from")
    p.add_argument("--depth", choices=DEPTHS, default="paper",
                   help="paper (default): compare with the reference papers, as ScientistTwo does; quick, standard "
                        "or deep: the full multi-perspective search")
    p.add_argument("--refs", type=int, help="reference papers at depth paper (default: the session's "
                   "novelty_refs, else 2 as in ScientistTwo App. A.2)")
    p.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the check folder)")
    p.set_defaults(fn=cmd_init)
    p = ns.add_parser("search", help="run a search (or a chase, or lookups with --known) into the next runs/ file")
    p.add_argument("dir")
    p.add_argument("--perspective", choices=[x for x in PERSPECTIVES if x not in NOT_SEARCHES], default="exact",
                   help="names the run file runs/NN-<perspective>[-note].jsonl (default exact)")
    p.add_argument("--note", help="short note appended to the run file name")
    p.add_argument("--known", nargs="+", metavar="ID", help="look up these papers (DOI, arXiv id, title) instead "
                   "of searching, e.g. papers found with a web search; writes runs/NN-known[-note].jsonl")
    p.add_argument("--id", help="with --perspective chase: the paper to chase from")
    p.add_argument("--direction", choices=["refs", "cites", "both"], default="both", help="with chase")
    lit.add_search_args(p, limit=0, limit_help="max records per source (default by depth: "
                        + ", ".join(f"{k} {v}" for k, v in SEARCH_LIMIT.items()) + "; 300 for a chase)")
    p.set_defaults(fn=cmd_search)
    p = ns.add_parser("pool", help="merge runs/*.jsonl into screening.csv, keeping decisions")
    p.add_argument("dir")
    p.set_defaults(fn=cmd_pool)
    p = ns.add_parser("show", help="print papers with abstracts (unscreened by default), most similar first")
    p.add_argument("dir")
    p.add_argument("--tier", choices=TIERS, help="papers of this tier instead of the unscreened ones (--run, --grep "
                   "and --recent look at every paper)")
    p.add_argument("--all", action="store_true", help="every paper, screened or not")
    p.add_argument("--run", help="only papers found by runs whose name contains this text")
    p.add_argument("--todo", action="store_true",
                   help="only the unscreened papers that check requires (most similar, and search heads)")
    p.add_argument("--head", action="store_true",
                   help="only papers a database ranked first for a relevance-sorted keyword run")
    p.add_argument("--recent", action="store_true",
                   help="only papers dated within --recent-months of the target date (or of the check date)")
    p.add_argument("--recent-months", type=int, default=0, help="window in months (default: idea.md's "
                   f"'- recent months:', else {RECENT_MONTHS})")
    p.add_argument("--grep", nargs="+", metavar="TEXT", help="keep papers whose title or abstract contains any of "
                   "these words or quoted phrases (case-insensitive)")
    p.add_argument("--titles", action="store_true", help="one line per paper, no abstracts")
    p.add_argument("--top", type=int, default=25, help="papers per page")
    p.add_argument("--skip", type=int, default=0, help="papers to skip (paging)")
    p.add_argument("--chars", type=int, default=500, help="abstract characters to print")
    p.set_defaults(fn=cmd_show)
    p = ns.add_parser("tier", help="record screening decisions (one paper, or many from a file)")
    p.add_argument("dir")
    p.add_argument("key", nargs="?", help="paper key or any of its identifiers")
    p.add_argument("tier", nargs="?", help="close, related, background, unrelated or unresolved")
    p.add_argument("note", nargs="?", help="what the paper shares with the idea")
    p.add_argument("--file", help="tab-separated file: key, tier, optional note per line")
    p.set_defaults(fn=cmd_tier)
    p = ns.add_parser("coverage", help="what the searches covered, from run logs and screening")
    p.add_argument("dir")
    p.set_defaults(fn=cmd_coverage)
    p = ns.add_parser("check", help="consistency gate (exit 1 on problems)")
    p.add_argument("dir")
    p.set_defaults(fn=cmd_check)
    p = ns.add_parser("report", help="write report.md from the files (refuses while check has problems)")
    p.add_argument("dir")
    p.add_argument("--related", type=int, default=15, help="related and recent papers to list")
    p.set_defaults(fn=cmd_report)
    p = ns.add_parser("apply", help="write the main contribution's verdict and score into an idea card (never its "
                                    "status, unless --drop)")
    p.add_argument("dir")
    p.add_argument("--card", required=True)
    p.add_argument("--drop", action="store_true", help="the user decided to drop a covered idea: also set "
                   "status: dropped with a dated reason (only with the verdict already-done)")
    p.set_defaults(fn=cmd_apply)
