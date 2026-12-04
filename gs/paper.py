"""Paper tooling for the drafter and the paper enhancer: `researchrsi paper ...`. Standard library only (pypdf used when present).

ScientistTwo drafts in the ICLR 2025 format (App. A.2). The official style files carry no license, so they are not
shipped: `researchrsi paper kit --fetch iclr2025` downloads them from the official repository at a pinned commit and checks
each file's hash. A plain `article` kit ships for offline work and tests; it is not a venue format.

Subcommands
  register --dir <paper dir>
        record a built paper folder in the session (the state's own command; see `researchrsi next`)
  kit [--fetch <venue>] [--from <folder>] [--kits <cache>]
        list the venue kits and whether each is ready; --fetch downloads one into the kit cache
  init --dir <paper dir> --name <Method> [--venue iclr2025|article] [--title "..."] [--mode review|final]
        a paper folder from the venue kit: main.tex, mode.tex, sections/, references.bib, figures/, outline.md,
        omitted.md, inputs/, paper.json (with the session's best idea when there is one)
  ingest --dir <paper dir> --experiments <experiments dir> [--ideas <ideas dir>] [--card <id or path>]
        copies the analysis (summary, verdicts, tables, numbers), the plan and the idea card into inputs/, writes
        inputs/<slug>/digest.md (every claim with its verdict and how the paper may use it) and adds the verdicts
        file to paper.json's "results"
  build --dir <paper dir> [--mode review|final] [--engine latexmk|pdflatex|tectonic]
        compiles into build/ and copies <name>.pdf next to main.tex; prints pages and where references start
  check --dir <paper dir> [--no-build] [--allow-raster ...]
        the writer's gate: build, then lint (em dashes, TODOs, numbers not traceable to inputs/, citations,
        figures, page limit, outline and omitted files, words that need evidence); exit 1 on problems
  numbers --dir <paper dir>
        prints the pool of numbers the check accepts
  bump --dir <paper dir> --to <new paper dir>
        the next version folder: everything but build/ and reviews/, provenance in paper.json and outline.md
  anchor --init | --check [--dir <paper dir>]
        PaperAnchor (hook gate G5): --init creates paper/sources.py, which turns the recompute check on;
        --check recomputes every number tagged with \\src{key} in the paper's .tex files
  write --dir <workspace> [--detach | --wait MIN | --package | --from <workspace> [--rerun-from STAGE]]
        ScientistCrew writes the paper from the session's evidence (gs/writer.py)
  writer [--set auto|scientistcrew|builtin]
        which writer the session uses: ScientistCrew when installed (auto), else the built-in drafter
"""
import argparse
import csv
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from collections import OrderedDict

from . import state as S

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
TEMPLATES = os.path.join(PLUGIN, "templates", "paper")
EM_DASH = "\u2014"
NUM_RE = re.compile(r"(?<![\w./#-])[-+]?\d+\.\d+(?![\w])")        # the same rule as researchrsi stats
WEASEL = ["very", "extremely", "clearly", "obviously", "novel", "significantly", "significant", "remarkable",
          "remarkably", "dramatically", "drastic", "huge", "massive", "vastly", "it is well known", "we believe",
          "it can be seen", "outperforms all", "state-of-the-art", "state of the art", "best"]
OUTLINE_HEADS = ("Problem (one sentence)", "Limitation resolved (one sentence)", "Idea (one sentence)")
BIB = "references.bib"
ENGINES = ("latexmk", "pdflatex", "tectonic")
MODES = ("review", "final")


# ---------------------------------------------------------------- small helpers

def today():
    return datetime.date.today().isoformat()


def read(path):
    return S.read(path)


def write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read_json(path, default=None):
    try:
        return S.read_json(path, default)
    except ValueError:
        return default


def write_json(path, obj):
    write(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def venues():
    return read_json(os.path.join(TEMPLATES, "venues.json"))


def session(a):
    """(session dir, state, config) of the nearest gs session, or (None, None, None) outside one."""
    try:
        return S.load(getattr(a, "session", None))
    except S.StateError:
        return None, None, None


def project_rel(cfg, path):
    """A path relative to the session's project root when it lies inside it, else absolute."""
    p = os.path.abspath(path)
    root = (cfg or {}).get("root")
    if root:
        rel = os.path.relpath(p, root)
        if not rel.startswith(".."):
            return rel.replace(os.sep, "/")
    return p


def paper_meta(d):
    m = read_json(os.path.join(d, "paper.json"))
    if not isinstance(m, dict):
        S.die(f"{d} is not a paper folder (no paper.json): run `researchrsi paper init` first")
    return m


def strip_tex_comments(text):
    out = []
    for line in text.splitlines():
        i, cut = 0, len(line)
        while i < len(line):
            ch = line[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "%":
                cut = i
                break
            i += 1
        out.append(line[:cut])
    return "\n".join(out)


def fill(template, subs):
    for k, v in subs.items():
        template = template.replace(f"@@{k}@@", str(v))
    return template


def section_files():
    return sorted(os.path.splitext(n)[0] for n in os.listdir(os.path.join(TEMPLATES, "sections")) if n.endswith(".tex"))


# ---------------------------------------------------------------- venue kits

def kit_cache(a=None):
    if a is not None and getattr(a, "kits", None):
        return os.path.abspath(a.kits)
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    new = os.path.join(base, "researchrsi", "kits")
    old = os.path.join(base, "labcrew", "kits")      # kits fetched under the plugin's older name
    return old if os.path.isdir(old) and not os.path.isdir(new) else new


def venue(name):
    V = venues()
    if name not in V:
        S.die(f"unknown venue {name}; known: {', '.join(V)}")
    return V[name]


def kit_dir(name, cache):
    """The folder holding a venue's kit files, or None when a fetched kit is not in the cache or does not match."""
    v = venue(name)
    if "dir" in v["kit"]:
        return os.path.join(TEMPLATES, v["kit"]["dir"])
    spec = v["kit"]["fetch"]
    d = os.path.join(cache, name)
    for fname, want in spec["files"].items():
        p = os.path.join(d, fname)
        if not os.path.isfile(p) or sha_file(p) != want:
            return None
    return d


def fetch_kit(name, cache, src=None, timeout=60):
    """Download (or copy from `src`) the files of a fetched kit, check each against its pinned hash, then install
    them in the cache. Nothing is installed unless every file matches."""
    v = venue(name)
    if "fetch" not in v["kit"]:
        S.die(f"the {name} kit ships with the plugin; there is nothing to fetch")
    spec = v["kit"]["fetch"]
    got = {}
    for fname, want in spec["files"].items():
        if src:
            p = os.path.join(src, fname)
            if not os.path.isfile(p):
                S.die(f"{fname} is missing from {src}")
            with open(p, "rb") as f:
                data = f.read()
        else:
            url = spec["base"] + fname
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "researchrsi"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    data = r.read()
            except OSError as e:
                S.die(f"could not download {url} ({e}); download the folder by hand and pass --from <folder>")
        h = hashlib.sha256(data).hexdigest()
        if h != want:
            S.die(f"{fname}: sha256 {h[:12]} does not match the pinned {want[:12]} (commit {spec['commit'][:12]}); "
                  "nothing was installed")
        got[fname] = data
    d = os.path.join(cache, name)
    os.makedirs(d, exist_ok=True)
    for fname, data in got.items():
        with open(os.path.join(d, fname), "wb") as f:
            f.write(data)
    write_json(os.path.join(d, "manifest.json"), {"venue": name, "source": spec["source"], "commit": spec["commit"],
                                                  "files": spec["files"], "fetched": today(),
                                                  "from": src or spec["base"]})
    return d


def cmd_kit(a):
    cache = kit_cache(a)
    if a.fetch:
        d = fetch_kit(a.fetch, cache, a.src)
        print(f"{a.fetch}: {len(venue(a.fetch)['kit']['fetch']['files'])} files checked and installed in {d}")
        return 0
    for name, v in venues().items():
        ready = kit_dir(name, cache)
        how = "ships with the plugin" if "dir" in v["kit"] else \
            (f"fetched into {ready}" if ready else f"not fetched: researchrsi paper kit --fetch {name}")
        print(f"{name:10s} format {v['format']}, {v['page_limit']} pages, text width {v['text_width_in']} in; {how}")
        print(f"           {v['notes']}")
    return 0


# ---------------------------------------------------------------- init

def cmd_init(a):
    v = venue(a.venue)
    cache = kit_cache(a)
    kd = kit_dir(a.venue, cache)
    if kd is None and a.fetch:
        kd = fetch_kit(a.venue, cache)
    if kd is None:
        S.die(f"the {a.venue} kit is not in the cache ({cache}): run `researchrsi paper kit --fetch {a.venue}` (or pass "
              "--fetch); offline, `--venue article` gives a plain fallback that is not the ICLR format")
    d = os.path.abspath(a.paper_dir)
    if os.path.exists(os.path.join(d, "paper.json")):
        S.die(f"{d} already has a paper.json; choose another folder or `researchrsi paper bump` to a new version")
    os.makedirs(d, exist_ok=True)
    for name in sorted(os.listdir(kd)):
        src = os.path.join(kd, name)
        if os.path.isfile(src) and name not in ("manifest.json", "README.md"):
            shutil.copy(src, os.path.join(d, name))
    subs = {"NAME": a.name, "TITLE": a.title or f"{a.name}: \\TODO{{title}}", "DATE": today(),
            "BIBSTYLE": v["bibstyle"]}
    write(os.path.join(d, "main.tex"), fill(read(os.path.join(TEMPLATES, v["main"])), subs))
    write(os.path.join(d, "mode.tex"), f"% written by researchrsi paper; mode {a.mode}\n{v['modes'][a.mode]}\n")
    for s in section_files():
        write(os.path.join(d, "sections", s + ".tex"), read(os.path.join(TEMPLATES, "sections", s + ".tex")))
    for name in ("outline.md", "omitted.md"):
        write(os.path.join(d, name), fill(read(os.path.join(TEMPLATES, name)), subs))
    write(os.path.join(d, BIB), "% Every entry is a paper found by search and checked with `researchrsi cite verify`.\n")
    for sub in ("figures/src", "figures/data", "inputs", "build"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    write(os.path.join(d, ".gitignore"), "build/\n*.aux\n*.log\n*.bbl\n*.blg\n*.fls\n*.fdb_latexmk\n*.synctex.gz\n*.out\n")
    sd, st, cfg = session(a)
    best = {}
    if st and st.get("best"):
        b = st["best"]
        best = {"idea": b.get("idea"), "version": b.get("version"), "commit": b.get("commit")}
    kit = venue(a.venue)["kit"]
    meta = OrderedDict([("name", a.name), ("format", v["format"]), ("venue", a.venue), ("title", a.title or ""),
                        ("mode", a.mode), ("page_limit", v["page_limit"]), ("text_width_in", v["text_width_in"]),
                        ("kit", ({"source": kit["fetch"]["source"], "commit": kit["fetch"]["commit"]}
                                 if "fetch" in kit else {"builtin": kit["dir"]})),
                        ("created", today()), ("best", best), ("results", [])])
    write_json(os.path.join(d, "paper.json"), meta)
    if cfg and cfg.get("paper_format") and v["format"] != cfg["paper_format"]:
        print(f"note: the session drafts in {cfg['paper_format']}; `researchrsi paper register` refuses this {v['format']} "
              "folder")
    if not a.title:
        print("note: no --title given; main.tex carries \\TODO{title} until you set one")
    print(f"paper folder ready: {d}\n  venue {a.venue}: {v['notes']}\n  next: fill outline.md, `researchrsi paper ingest` the "
          "results, then write sections/3_method.tex first")
    return 0


# ---------------------------------------------------------------- ingest

MAX_COPY_BYTES = 5_000_000

USE = {("supports", "confirmatory"): "headline",
       ("supports", "exploratory"): "supporting (label exploratory)",
       ("inconclusive", "confirmatory"): "omit or discuss as inconclusive",
       ("inconclusive", "exploratory"): "omit or discuss as inconclusive",
       ("counts against", "confirmatory"): "omit; record in omitted.md",
       ("counts against", "exploratory"): "omit; record in omitted.md",
       ("undetermined", "confirmatory"): "unusable until the analysis is fixed",
       ("undetermined", "exploratory"): "unusable until the analysis is fixed"}


def norm_verdict(v):
    v = str(v or "").lower()
    for k in ("supports", "counts against", "inconclusive", "not evaluated", "undetermined"):
        if v.startswith(k):
            return k
    return v or "?"


def record_verdicts(dest, summary):
    """The verdict of record when the plan names one: analysis/plan_rules.json or any json named in summary.md
    or plan.md as 'verdict of record'. Returns ({cid: {"verdict", "status", ...}}, source name) or ({}, None)."""
    cands = ["plan_rules.json"]
    plan = os.path.join(dest, "plan.md")
    for text in (summary, read(plan) if os.path.exists(plan) else ""):
        cands += re.findall(r"analysis/([\w.-]+\.json)[^\n]*?verdict of record", text)
        cands += re.findall(r"([\w.-]+\.json)\)?,? whose verdict is the verdict of record", text)
    for name in cands:
        rec = read_json(os.path.join(dest, name), None)
        if isinstance(rec, dict) and any(isinstance(v, dict) and "verdict" in v for v in rec.values()):
            out = {}
            for cid, v in rec.items():
                if not isinstance(v, dict) or "verdict" not in v:
                    continue
                kind = str(v.get("kind", ""))
                status = "confirmatory" if "confirmatory" in kind else ("exploratory" if "exploratory" in kind else None)
                out[cid] = {"verdict": norm_verdict(v["verdict"]), "raw": str(v["verdict"]), "status": status,
                            "kind": kind}
            return out, name
    return {}, None


def claim_section(summary, cid):
    m = re.search(rf"^## {re.escape(cid)}:.*?(?=^## |\Z)", summary, re.M | re.S)
    return m.group(0) if m else ""


def use_of(verdict, status, claim_row):
    if verdict == "counts against" and status == "confirmatory" and "report" in (claim_row.get("if_fails") or "").lower():
        return "negative result: report it as the plan's if_fails says"
    if verdict == "not evaluated":
        return "omit; record in omitted.md (not evaluated)"
    return USE.get((verdict, status), "check summary.md")


def fmt(x, nd=2):
    return "" if x is None else f"{x:.{nd}f}"


def fmt_p(x):
    """p values with three significant digits, never a rounded 0.000."""
    return "" if x is None else f"{x:.3g}"


def decimals_of(spec, metric):
    d = spec.get("decimals", 2)
    if isinstance(d, dict):
        d = d.get(metric, d.get("*", 2))
    try:
        return int(d)
    except (TypeError, ValueError):
        return 2


def copy_cards(a, st, dest):
    """The idea card(s) behind the paper: --card (an id under --ideas/cards, or a path), else the session's best."""
    paths = []
    if a.card and os.path.isfile(a.card):
        paths.append(a.card)
    elif a.card and a.ideas:
        p = os.path.join(os.path.abspath(a.ideas), "cards", a.card + ".md")
        if not os.path.isfile(p):
            S.die(f"no card {a.card} in {os.path.dirname(p)}")
        paths.append(p)
    elif a.card:
        S.die(f"--card {a.card}: not a file; pass --ideas <ideas dir> with a card id")
    elif st and (st.get("best") or {}).get("card"):
        _, _, cfg = session(a)
        p = S.resolve(cfg, st["best"]["card"])
        if os.path.isfile(p):
            paths.append(p)
    out = []
    for p in paths:
        os.makedirs(os.path.join(dest, "cards"), exist_ok=True)
        shutil.copy(p, os.path.join(dest, "cards", os.path.basename(p)))
        out.append(os.path.basename(p))
    if a.ideas:
        for name in ("brief.md", "baseline.md"):
            p = os.path.join(os.path.abspath(a.ideas), name)
            if os.path.exists(p):
                shutil.copy(p, os.path.join(dest, name))
        ndir = os.path.join(os.path.abspath(a.ideas), "novelty")
        if os.path.isdir(ndir):
            shutil.copytree(ndir, os.path.join(dest, "novelty"), dirs_exist_ok=True)
    return out


def cmd_ingest(a):
    d = os.path.abspath(a.paper_dir)
    meta = paper_meta(d)
    sd, st, cfg = session(a)
    exp = os.path.abspath(a.experiments)
    adir = os.path.join(exp, "analysis")
    if not os.path.isdir(adir):
        S.die(f"{exp} has no analysis/ folder: run `researchrsi stats verdicts` and `researchrsi stats tables` first")
    slug = os.path.basename(exp.rstrip("/\\"))
    dest = os.path.join(d, "inputs", slug)
    os.makedirs(dest, exist_ok=True)
    copied, skipped = [], []
    for root, _, files in os.walk(adir):
        for name in files:
            src = os.path.join(root, name)
            rel = os.path.relpath(src, adir)
            if os.path.getsize(src) > MAX_COPY_BYTES:
                skipped.append(f"analysis/{rel} ({os.path.getsize(src) // 1_000_000} MB)")
                continue
            tgt = os.path.join(dest, "figures", name) if name.startswith("fig_") and name.endswith((".pdf", ".png")) \
                else os.path.join(dest, rel)
            os.makedirs(os.path.dirname(tgt), exist_ok=True)
            shutil.copy(src, tgt)
            copied.append(rel)
    for name in ("plan.md", "claims.csv", "arms.csv", "data.csv", "experiments.csv", "matrix.md", "execution.md",
                 "results.csv", "ledger.csv", "launch.json", "trials.csv", "freeze.json", "compare.json"):
        p = os.path.join(exp, name)
        if os.path.exists(p):
            if os.path.getsize(p) > MAX_COPY_BYTES:
                skipped.append(f"{name} ({os.path.getsize(p) // 1_000_000} MB; read it in place at {p})")
                continue
            shutil.copy(p, os.path.join(dest, name))
            copied.append(name)
    sel = os.path.join(exp, "selected")
    if os.path.isdir(sel):
        shutil.copytree(sel, os.path.join(dest, "selected"), dirs_exist_ok=True)
        copied.append("selected/")
    cards = copy_cards(a, st, dest)
    verdicts = read_json(os.path.join(dest, "verdicts.json"), {}) or {}
    spec = read_json(os.path.join(dest, "analysis.json"), {}) or {}
    claims_csv = {r.get("id"): r for r in read_csv(os.path.join(dest, "claims.csv"))}
    arms = {r.get("id"): r for r in read_csv(os.path.join(dest, "arms.csv"))}
    summary = read(os.path.join(dest, "summary.md")) if os.path.exists(os.path.join(dest, "summary.md")) else ""
    record, record_name = record_verdicts(dest, summary)
    rows = [f"# Digest: {slug}", "",
            f"Ingested on {today()} from `{exp}`. Verdicts computed {verdicts.get('when', '?')}. "
            "`use` says how the paper may use each claim; `omitted.md` must list every claim not used. In outline.md "
            f"refer to these claims as `{slug}:C<n>` (several ingested folders share claim ids). Numbers below are "
            "printed to the analysis's decimals; copy them from summary.md or tables.md, not from this table.", ""]
    if record_name:
        rows += [f"Verdict of record: `{record_name}` (the plan names it). Where it disagrees with the researchrsi stats entry, "
                 "the record wins and the researchrsi stats entry is shown in the note; a researchrsi stats entry that summary.md calls a "
                 "reverse statement or a slot is not evidence.", ""]
    rows += ["| claim | kind | claim text | verdict | status | use | note |", "|---|---|---|---|---|---|---|"]
    uses = {}
    vclaims = verdicts.get("claims") or {}
    for cid in list(vclaims) + [c for c in record if c not in vclaims]:
        cv = vclaims.get(cid, {})
        c = claims_csv.get(cid, {})
        sec = claim_section(summary, cid).lower()
        slot = ("reverse statement" in sec) or ("not reported as evidence" in sec) or ("verdict of record" in sec)
        note = ""
        if cid in record:
            rv = record[cid]
            status = rv["status"] or cv.get("status") or ("confirmatory" if c.get("kind") == "main" else "exploratory")
            verdict = rv["verdict"]
            if cv and cv.get("verdict") != verdict:
                note = f"record '{rv['raw']}' overrides researchrsi stats '{cv.get('verdict')} ({cv.get('status')})'"
            elif cv:
                note = "record and researchrsi stats agree"
            if slot:
                note += "; the researchrsi stats entry is a slot or reverse statement, not evidence"
        else:
            verdict, status = cv.get("verdict"), cv.get("status")
            if slot:
                note = ("summary.md says this researchrsi stats entry is a slot or reverse statement; no verdict of record "
                        "found: treat as unusable")
                verdict = "undetermined"
        use = use_of(verdict, status, c)
        uses[cid] = use
        rows.append(f"| {cid} | {c.get('kind', '')} | {(c.get('claim') or '').replace('|', '/')} | {verdict} | "
                    f"{status} | {use} | {note} |")
    rows += ["", "## Per dataset", "",
             "| claim | dataset | arm | against | metric | mean | mean against | gain | interval | n | p adj | verdict |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in verdicts.get("results") or []:
        nd = decimals_of(spec, r.get("metric"))
        rows.append(f"| {r.get('claim')} | {r.get('data', '')} | {r.get('arm')} | {r.get('against', '')} | "
                    f"{r.get('metric')} | {fmt(r.get('mean'), nd)} | {fmt(r.get('mean_against'), nd)} | "
                    f"{fmt(r.get('gain'), nd)} | [{fmt(r.get('lo'), nd)}, {fmt(r.get('hi'), nd)}] | {r.get('n', '')} | "
                    f"{fmt_p(r.get('p_adj'))} | {r.get('verdict')} ({r.get('status')}) |")
    if arms:
        rows += ["", "## Arms", "", "| id | name | kind | notes |", "|---|---|---|---|"]
        for aid, r in arms.items():
            rows.append(f"| {aid} | {r.get('name', '')} | {r.get('kind', '')} | "
                        f"{(r.get('notes') or r.get('description') or '').replace('|', '/')} |")
    rows += ["", "## Files copied", "", ", ".join(copied) or "(none)"]
    if skipped:
        rows += ["", "Not copied (too large; read in place): " + "; ".join(skipped)]
    rows += ["", "## Idea cards", "", ", ".join(cards) or "(none; pass --card, or select a best idea in the session)"]
    write(os.path.join(dest, "digest.md"), "\n".join(rows) + "\n")
    rebuild_pool(d)
    vfile = os.path.join(adir, "verdicts.json")
    results = meta.setdefault("results", [])
    for p in [vfile] + ([os.path.join(exp, "compare.json")] if os.path.exists(os.path.join(exp, "compare.json")) else []):
        if os.path.exists(p) and project_rel(cfg, p) not in results:
            results.append(project_rel(cfg, p))
    write_json(os.path.join(d, "paper.json"), meta)
    print("\n".join(rows[:len(uses) + 8]))
    print(f"\nwrote {os.path.join(dest, 'digest.md')}; numbers pool updated (inputs/numbers.json); paper.json results: "
          f"{len(results)} file(s)")
    return 0


QUOTABLE = ("plan.md", "matrix.md", "execution.md", "claims.csv", "experiments.csv", "trials.csv", "launch.json",
            "tables.md", "tables.tex", "summary.md", "report.md", "brief.md", "baseline.md")
# never quotable: per-run files (results.csv, ledger.csv, cells.csv), the digest and the raw json, so that a single
# seed's value cannot be written as "the result" (the same rule as the audit of researchrsi stats)


def _leaves(o):
    if isinstance(o, dict):
        for v in o.values():
            yield from _leaves(v)
    elif isinstance(o, list):
        for v in o:
            yield from _leaves(v)
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        yield float(o)


def rebuild_pool(d):
    """inputs/numbers.json: `pool` (floats the analysis printed, thresholds, levels) and `quoted` (decimal strings
    that stand in the plan, the records the plan allows, the tables and the summaries, which may be copied as they are)."""
    pool, quoted = set(), set()
    inputs = os.path.join(d, "inputs")
    for slug in os.listdir(inputs) if os.path.isdir(inputs) else []:
        sd = os.path.join(inputs, slug)
        if not os.path.isdir(sd):
            continue
        book = read_json(os.path.join(sd, "numbers.json"), {}) or {}
        for xs in book.values():
            for x in xs if isinstance(xs, list) else []:
                try:
                    pool.add(float(x))
                except (TypeError, ValueError):
                    pass
        summary = read(os.path.join(sd, "summary.md")) if os.path.exists(os.path.join(sd, "summary.md")) else ""
        _, rec_name = record_verdicts(sd, summary)
        if rec_name:
            pool |= set(_leaves(read_json(os.path.join(sd, rec_name), {})))
        comp = read_json(os.path.join(sd, "compare.json"), None)
        if isinstance(comp, dict):
            pool |= set(_leaves(comp))
        spec = read_json(os.path.join(sd, "analysis.json"), {}) or {}
        for c in spec.get("claims", []):
            for k in ("supports", "against_rule"):
                quoted |= set(re.findall(r"\d+\.\d+", str(c.get(k, ""))))
            for k in ("reported", "level"):
                try:
                    pool.add(float(c.get(k)))
                except (TypeError, ValueError):
                    pass
        try:
            pool.add(float(spec.get("alpha")))
        except (TypeError, ValueError):
            pass
        pool |= {0.05, 0.8, 0.95}
        for name in QUOTABLE:
            fp = os.path.join(sd, name)
            if os.path.exists(fp):
                quoted |= set(re.findall(r"(?<![\w.])\d+\.\d+", read(fp)))
        for sub in ("cards", "selected"):
            sp = os.path.join(sd, sub)
            for name in os.listdir(sp) if os.path.isdir(sp) else []:
                if os.path.isfile(os.path.join(sp, name)):
                    quoted |= set(re.findall(r"(?<![\w.])\d+\.\d+", read(os.path.join(sp, name))))
    write_json(os.path.join(inputs, "numbers.json"), {"pool": sorted(pool), "quoted": sorted(quoted), "when": today()})
    return pool, quoted


# ---------------------------------------------------------------- build

def pick_engine(want=None):
    """(engine, path) of the first TeX engine available: latexmk (with pdflatex), pdflatex, tectonic."""
    have = {"latexmk": shutil.which("latexmk") if shutil.which("pdflatex") else None,
            "pdflatex": shutil.which("pdflatex"), "tectonic": shutil.which("tectonic")}
    if want:
        return (want, have[want]) if have.get(want) else (want, None)
    for e in ENGINES:
        if have[e]:
            return e, have[e]
    return None, None


def write_mode(d, meta, mode):
    v = venues().get(meta.get("venue")) or {}
    line = (v.get("modes") or {}).get(mode, "")
    write(os.path.join(d, "mode.tex"), f"% written by researchrsi paper; mode {mode}\n{line}\n")


def cmd_build(a):
    d = os.path.abspath(a.paper_dir)
    meta = paper_meta(d)
    mode = a.mode or meta.get("mode", "review")
    write_mode(d, meta, mode)
    meta["mode"] = mode
    write_json(os.path.join(d, "paper.json"), meta)
    ok, info = build(d, a.engine)
    if not ok:
        print(info["log_tail"])
        for e in info["errors"][:5]:
            print(f"error  {e}")
    print(f"build {'ok' if ok else 'FAILED'} ({info['engine'] or 'no engine'}): errors {len(info['errors'])}, "
          f"undefined refs {len(info['undefined'])}, overfull boxes {info['overfull']}, pages {info['pages']} "
          f"(references start on page {info['ref_page']})")
    if ok:
        print(f"pdf: {info['pdf']}")
    return 0 if ok else 1


def build(d, engine=None):
    """Compile main.tex into build/ and copy <name>.pdf next to it; returns (ok, info)."""
    bdir = os.path.join(d, "build")
    os.makedirs(bdir, exist_ok=True)
    name, exe = pick_engine(engine)
    none = {"errors": [], "undefined": [], "overfull": 0, "pages": 0, "ref_page": None, "pdf": None, "log": "",
            "engine": name}
    if not exe:
        none["errors"] = ["no TeX engine found (latexmk with pdflatex, pdflatex, or tectonic)"
                          if not engine else f"{engine} not found"]
        none["log_tail"] = "install TeX Live (latexmk, pdflatex, bibtex) or tectonic"
        return False, none
    env = dict(os.environ)
    sep = ";" if os.name == "nt" else ":"
    for var in ("BIBINPUTS", "BSTINPUTS", "TEXINPUTS"):
        env[var] = d + sep + env.get(var, "")
    run = lambda cmd, cwd: subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True,  # noqa: E731
                                          encoding="utf-8", errors="replace")
    if name == "latexmk":
        r = run([exe, "-pdf", "-interaction=nonstopmode", "-halt-on-error", f"-outdir={bdir}", "main.tex"], d)
    elif name == "pdflatex":
        cmd = [exe, "-interaction=nonstopmode", "-halt-on-error", f"-output-directory={bdir}", "main.tex"]
        r = run(cmd, d)
        if r.returncode == 0:
            bibtex = shutil.which("bibtex")
            if bibtex:
                run([bibtex, "main"], bdir)
            for _ in range(2):
                r = run(cmd, d)
    else:
        r = run([exe, "--keep-logs", "--keep-intermediates", "--outdir", bdir, "main.tex"], d)
    log_path = os.path.join(bdir, "main.log")
    log = read(log_path) if os.path.exists(log_path) else r.stdout + r.stderr
    errors = [ln for ln in log.splitlines() if ln.startswith("! ")]
    if name == "tectonic" and r.returncode != 0 and not errors:
        errors = [ln for ln in (r.stdout + r.stderr).splitlines() if "error" in ln.lower()][:5] or \
            [f"tectonic exit code {r.returncode}"]
    undefined = re.findall(r"(?:Citation|Reference) `([^']+)' on page \d+ undefined", log)
    overfull = len(re.findall(r"Overfull \\hbox \((\d+(?:\.\d+)?)pt too wide", log))
    pdf = os.path.join(bdir, "main.pdf")
    # latexmk returns non-zero for undefined references too; `check` reports those apart
    ok = os.path.exists(pdf) and not errors and not re.search(r"Fatal error occurred", log)
    pages, ref_page = pdf_pages(pdf) if os.path.exists(pdf) else (0, None)
    if not pages:
        m = re.search(r"Output written on .*?\((\d+) pages?", log)
        pages = int(m.group(1)) if m else 0
    out_pdf = None
    if ok:
        out_pdf = os.path.join(d, f"{paper_meta(d)['name']}.pdf")
        shutil.copy(pdf, out_pdf)
    return ok, {"errors": errors, "undefined": sorted(set(undefined)), "overfull": overfull, "pages": pages,
                "ref_page": ref_page, "log_tail": "\n".join(log.splitlines()[-30:]), "pdf": out_pdf, "log": log,
                "engine": name}


REF_HEAD = re.compile(r"(?mi)^\W*(?:\d{1,3}\s*)?r\s?eferences\s*(?:\d{1,3})?\s*$")


def page_texts(pdf):
    """The text of each page, with pypdf or pdftotext; None when neither is available."""
    try:
        from pypdf import PdfReader
        return [(p.extract_text() or "") for p in PdfReader(pdf).pages]
    except ImportError:
        pass
    except Exception:  # noqa: BLE001  (a PDF pypdf cannot read)
        return None
    exe = shutil.which("pdftotext")
    if not exe:
        return None
    r = subprocess.run([exe, "-layout", pdf, "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return None
    pages = r.stdout.split("\f")
    return pages[:-1] if pages and not pages[-1].strip() else pages


def pdf_pages(pdf):
    """(page count, page where the references start); (0, None) when the PDF cannot be read."""
    texts = page_texts(pdf)
    if texts is None:
        with open(pdf, "rb") as f:
            n = len(re.findall(rb"/Type\s*/Page(?![s\w])", f.read()))
        return n, None
    ref_page = next((i + 1 for i, t in enumerate(texts) if REF_HEAD.search(t)), None)
    return len(texts), ref_page


# ---------------------------------------------------------------- check

def tex_sources(d):
    files = [os.path.join(d, "main.tex")]
    for sub in ("sections", "fig"):
        p = os.path.join(d, sub)
        if os.path.isdir(p):
            files += [os.path.join(p, n) for n in sorted(os.listdir(p)) if n.endswith(".tex")]
    return [f for f in files if os.path.exists(f)]


def check_numbers(rel, body, pool, quoted, has_inputs, P, W):
    toks = [m.group(0) for m in NUM_RE.finditer(body)]
    toks += [m.group(1) + "%" for m in re.finditer(r"(?<![\w.,])(\d+(?:\.\d+)?)\s?\\?%", body)]
    odd = []
    for tok in toks:
        if tok.endswith("%"):
            core = tok[:-1]
            v = float(core)
            if core in quoted or any(abs(round(abs(x) * 100, 2) - v) < 1e-9 or abs(round(abs(x), 2) - v) < 1e-9
                                     for x in pool):
                continue
            odd.append(tok)
            continue
        if tok.lstrip("+-") in quoted:
            continue
        digits = len(tok.split(".")[1])
        v = abs(float(tok))
        if not any(abs(round(abs(x), digits) - v) < 1e-9 for x in pool):
            odd.append(tok)
    odd = list(OrderedDict.fromkeys(odd))
    if odd:
        if has_inputs:
            P.append(f"{rel}: numbers not traceable to inputs/: {', '.join(odd[:12])}" + (" ..." if len(odd) > 12 else ""))
        else:
            W.append(f"{rel}: {len(odd)} decimal number(s) and nothing ingested to check them against")


def cmd_check(a):
    d = os.path.abspath(a.paper_dir)
    meta = paper_meta(d)
    P, W = [], []
    sd, st, cfg = session(a)
    if cfg and cfg.get("paper_format") and meta.get("format") != cfg["paper_format"]:
        P.append(f"paper.json format {meta.get('format')!r} is not the session's {cfg['paper_format']!r}; "
                 "`researchrsi paper register` refuses it")
    info = None
    if not a.no_build:
        ok, info = build(d, a.engine)
        if not ok:
            P.append("build failed: " + (info["errors"][0] if info["errors"] else "see build/main.log"))
        for u in info["undefined"]:
            P.append(f"undefined reference or citation: {u}")
        if info["overfull"] > 3:
            W.append(f"{info['overfull']} overfull boxes wider than the column (see build/main.log)")
        if info["pages"]:
            limit = meta.get("page_limit", 10)
            rp = info["ref_page"]
            if rp and rp > limit + 1:
                P.append(f"the references start on page {rp}; the main text exceeds the limit of {limit} pages")
            elif rp and rp == limit + 1:
                W.append(f"the references start on page {rp}: the main text ends on page {limit} or runs over; "
                         "check the last page by eye")
            elif not rp and info["pages"] > limit + 2:
                W.append(f"{info['pages']} pages and no References heading found; check the page limit ({limit}) by eye")
    bibp = os.path.join(d, BIB)
    bib = read(bibp) if os.path.exists(bibp) else ""
    bibkeys = set(re.findall(r"@\w+\s*\{\s*([^,\s]+)\s*,", bib))
    pool_file = read_json(os.path.join(d, "inputs", "numbers.json"), {}) or {}
    pool = [float(x) for x in pool_file.get("pool", [])]
    quoted = set(pool_file.get("quoted", []))
    has_inputs = bool(pool or quoted)
    fig_dir = os.path.join(d, "figures")
    fig_files = {os.path.splitext(n)[0] for n in os.listdir(fig_dir) if n.endswith(".pdf")} if os.path.isdir(fig_dir) else set()
    used_figs, labels, refs, cites = set(), [], set(), set()
    todo_total = 0
    for f in tex_sources(d):
        rel = os.path.relpath(f, d).replace(os.sep, "/")
        raw = read(f)
        if EM_DASH in raw:
            P.append(f"{rel}: contains an em dash (U+2014)")
        text = strip_tex_comments(raw)
        if re.search(r"(?<!-)---(?!-)", text):
            P.append(f"{rel}: contains a LaTeX em dash (---); use a hyphen or rewrite")
        defs = re.sub(r"\\(?:re)?newcommand\{\\TODO\}[^\n]*", " ", text)
        todos = len(re.findall(r"\\TODO\{|\\todo\{|(?<!\\)\bTODO\b|\bXXX\b|lorem ipsum", defs))
        todo_total += todos
        if todos > 0 and "A_appendix" not in rel:
            W.append(f"{rel}: {todos} TODO marker(s)")
        for m in re.finditer(r"\\cite[tp]?\*?(?:\[[^\]]*\])*\{([^}]*)\}", text):
            cites |= {k.strip() for k in m.group(1).split(",") if k.strip()}
        labels += re.findall(r"\\label\{([^}]*)\}", text)
        for m in re.finditer(r"\\(?:c|C|auto)?ref\{([^}]*)\}", text):
            refs |= {k.strip() for k in m.group(1).split(",")}
        guarded = set(re.findall(r"\\IfFileExists\{([^}]*)\}", text))
        for m in re.finditer(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]*)\}", text):
            g = m.group(1).strip()
            used_figs.add(os.path.splitext(os.path.basename(g))[0])
            cand = [os.path.join(d, g), os.path.join(d, g + ".pdf"), os.path.join(d, g + ".png")]
            if not any(os.path.exists(c) for c in cand):
                if any(os.path.splitext(x)[0] == os.path.splitext(g)[0] for x in guarded):
                    W.append(f"{rel}: figure not built yet (placeholder shown): {g}")
                else:
                    P.append(f"{rel}: figure file not found: {g}")
        if rel.startswith("sections/"):
            body = re.sub(r"\\quoted\{[^}]*\}", " ", text)
            body = re.sub(r"\\(?:cite[tp]?\*?|ref|cref|Cref|autoref|label|input|IfFileExists|src)\{[^}]*\}", " ", body)
            body = re.sub(r"\\val(?:\[\d+\])?\{[^}]*\}", " ", body)
            body = re.sub(r"\\(?:includegraphics|vspace\*?|hspace\*?|rule|setlength|resizebox|parbox|fbox)"
                          r"(\[[^\]]*\])?\{[^}]*\}", " ", body)
            body = re.sub(r"\\[A-Za-z]+\*?(\[[^\]]*\])+", " ", body)
            body = re.sub(r"\d+(?:\.\d+)?\s*\\?(?:linewidth|textwidth|columnwidth|mm|cm|pt|em|ex|in)\b", " ", body)
            body = re.sub(r"\\(?:begin|end)\{[^}]*\}", " ", body)
            check_numbers(rel, body, pool, quoted, has_inputs, P, W)
            for m in re.finditer(r"\\quoted\{([^}]*)\}", text):
                W.append(f"{rel}: quoted from the literature, verify with `researchrsi cite verify`: {m.group(1)}")
            low = body.lower()
            hits = [w for w in WEASEL if re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", low)]
            if hits:
                W.append(f"{rel}: words that need evidence or cutting: {', '.join(hits)}")
            prose = re.sub(r"\\\[.*?\\\]|\\begin\{(equation|align|gather|multline)\*?\}.*?\\end\{\1\*?\}", " ", body,
                           flags=re.S)
            prose = re.sub(r"\$\$[^$]*\$\$|\$[^$]*\$", " ", prose)
            prose = re.sub(r"\\caption\{[^}]*\}", " ", prose)
            if "!" in prose:
                W.append(f"{rel}: exclamation mark")
            sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", prose))
            long = [s for s in sentences if len(s.split()) > 40]
            if long:
                W.append(f"{rel}: {len(long)} sentence(s) over 40 words")
    missing_cites = sorted(k for k in cites if k not in bibkeys and not k.startswith("*"))
    if missing_cites:
        P.append(f"citation keys not in {BIB}: {', '.join(missing_cites[:10])}" + (" ..." if len(missing_cites) > 10 else ""))
    dup = sorted({x for x in labels if labels.count(x) > 1})
    if dup:
        P.append(f"duplicate labels: {', '.join(dup)}")
    unref = sorted(x for x in set(labels) if x not in refs and x.startswith(("fig:", "tab:")))
    if unref:
        W.append(f"figures or tables never referenced in the text: {', '.join(unref)}")
    unused_files = sorted(f for f in fig_files if f not in used_figs)
    if unused_files:
        W.append(f"figure files not included anywhere: {', '.join(unused_files)}")
    check_outline(d, P, W)
    if os.path.isdir(fig_dir) and fig_files:
        from . import figcheck
        report = figcheck.check_folder(fig_dir, set(a.allow_raster or []), meta.get("text_width_in", 5.5))
        for rel, r in report.items():
            P += [f"figures: {rel}: {p}" for p in r["problems"]]
    for p in P:
        print(f"problem  {p}")
    for w in W:
        print(f"warning  {w}")
    sec_words = {}
    for s in section_files():
        f = os.path.join(d, "sections", s + ".tex")
        if os.path.exists(f):
            t = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", " ", strip_tex_comments(read(f)))
            sec_words[s] = len(re.findall(r"[A-Za-z]{2,}", t))
    print("words: " + ", ".join(f"{k} {v}" for k, v in sec_words.items()))
    if info and info["pages"]:
        print(f"pages: {info['pages']} total, references start on page {info['ref_page']}; limit {meta.get('page_limit')}")
    print(f"TODO markers: {todo_total}")
    print(f"{len(P)} problem(s), {len(W)} warning(s)")
    return 1 if P else 0


def check_outline(d, P, W):
    """outline.md: the first three headings filled; every ingested claim either used or listed in omitted.md."""
    outline = read(os.path.join(d, "outline.md")) if os.path.exists(os.path.join(d, "outline.md")) else ""
    for head in OUTLINE_HEADS:
        m = re.search(rf"## {re.escape(head)}\s*\n(.*?)(?=\n## |\Z)", outline, re.S)
        if not m or not m.group(1).strip() or re.search(r"<[A-Za-z][^>\n]*>", m.group(1)):
            P.append(f"outline.md: '{head}' is empty or still a placeholder")
    digest_uses = []
    inputs = os.path.join(d, "inputs")
    slugs = []
    for slug in sorted(os.listdir(inputs)) if os.path.isdir(inputs) else []:
        dg = os.path.join(inputs, slug, "digest.md")
        if os.path.exists(dg):
            slugs.append(slug)
            for line in read(dg).splitlines():
                m = re.match(r"\|\s*(C\d+)\s*\|[^|]*\|[^|]*\|[^|]*\|[^|]*\|\s*([^|]+?)\s*\|", line)
                if m:
                    digest_uses.append((slug, m.group(1), m.group(2)))
    used = set()
    for m in re.finditer(r"^\|\s*(?:([\w.-]+):)?(C\d+)\s*\|", outline, re.M):
        slug, cid = m.group(1), m.group(2)
        if slug is None:
            if len(slugs) > 1:
                P.append(f"outline.md: claim {cid} is ambiguous with {len(slugs)} ingested folders; write <slug>:{cid}")
                continue
            slug = slugs[0] if slugs else ""
        used.add((slug, cid))
    omitted = read(os.path.join(d, "omitted.md")) if os.path.exists(os.path.join(d, "omitted.md")) else ""
    om_text = "\n".join(ln for ln in omitted.splitlines()
                        if ln.startswith("|") and not ln.startswith("| item") and not ln.startswith("|---"))
    for slug, cid, use in digest_uses:
        if (slug, cid) in used:
            if use.startswith(("omit", "unusable")):
                P.append(f"outline.md uses claim {slug}:{cid}, whose digest use is '{use}'")
        elif not (re.search(rf"\b{re.escape(slug)}:{cid}\b", om_text) or (len(slugs) == 1 and re.search(rf"\b{cid}\b", om_text))):
            P.append(f"claim {slug}:{cid} ({use}) is neither used in outline.md nor listed in a row of omitted.md")


# ---------------------------------------------------------------- bump and numbers

def cmd_bump(a):
    """A new version folder from an existing one: everything except build/ and reviews/, provenance recorded."""
    src = os.path.abspath(a.paper_dir)
    dst = os.path.abspath(a.to)
    meta = paper_meta(src)
    if os.path.exists(dst):
        S.die(f"{dst} already exists")
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("build", "reviews", "*.aux", "*.log", "*.synctex.gz"))
    stale = os.path.join(dst, f"{meta['name']}.pdf")
    if os.path.exists(stale):
        os.remove(stale)
    _, _, cfg = session(a)
    meta["previous_version"] = project_rel(cfg, src)
    meta["created"] = today()
    meta.pop("review_threshold", None)
    write_json(os.path.join(dst, "paper.json"), meta)
    outline = os.path.join(dst, "outline.md")
    if os.path.exists(outline):
        write(outline, read(outline).rstrip("\n") + f"\n- {today()}: new version from `{meta['previous_version']}` "
                                                     "(researchrsi paper bump)\n")
    os.makedirs(os.path.join(dst, "build"), exist_ok=True)
    print(f"new version: {dst} (from {src}); reviews/ and build/ not copied; rebuild it, then "
          f"`researchrsi paper register --dir {a.to}`")
    return 0


def cmd_numbers(a):
    pool, quoted = rebuild_pool(os.path.abspath(a.paper_dir))
    print(f"pool ({len(pool)}): {', '.join(f'{x:g}' for x in sorted(pool)[:80])}" + (" ..." if len(pool) > 80 else ""))
    print(f"quoted ({len(quoted)}): {', '.join(sorted(quoted)[:80])}" + (" ..." if len(quoted) > 80 else ""))
    return 0


# ---------------------------------------------------------------- PaperAnchor (G5)

def anchor_root(a):
    """The project root that holds paper/: the session's root, else the nearest folder with a paper/ folder."""
    _, _, cfg = session(a)
    if cfg and cfg.get("root"):
        return cfg["root"]
    cur = os.path.abspath(os.getcwd())
    while True:
        if os.path.isdir(os.path.join(cur, "paper")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return os.path.abspath(os.getcwd())
        cur = parent


def cmd_anchor(a):
    from .hooks import g5_paper as G5
    root = anchor_root(a)
    src = os.path.join(root, "paper", "sources.py")
    if a.init:
        if os.path.exists(src):
            print(f"exists: {src}")
        else:
            write(src, G5.skeleton())
            print(f"created {src}: hook gate G5 now recomputes every number added to paper/**/*.tex")
        return 0
    if not os.path.exists(src):
        S.die(f"no {src}: run `researchrsi paper anchor --init` to turn the recompute check on")
    files = G5.tex_files(root, os.path.abspath(a.paper_dir) if a.paper_dir else None)
    bad = 0
    for f in files:
        checks = G5.check_file(root, f)
        for c in checks:
            print(("PASS " if c.ok else "FAIL ") + f"{os.path.relpath(f, root)}:{c.number.line} {c.number.text} "
                  f"{c.key or '-'}: {c.reason}")
        bad += sum(not c.ok for c in checks)
    print(f"{len(files)} file(s), {bad} number(s) that do not recompute")
    return 1 if bad else 0


# ---------------------------------------------------------------- parsers

def replace_command(sub, name, help_, description):
    """`gs <name>` with nested subcommands, in place of the state's flat parser of the same name. The state's own
    action stays one of the subcommands, with the same options and the same function."""
    p = argparse.ArgumentParser(prog=f"researchrsi {name}", description=description,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub.choices[name] = p
    for act in getattr(sub, "_choices_actions", []):
        if getattr(act, "dest", None) == name:
            act.help = help_
    return p


def add_parsers(sub):
    top = replace_command(sub, "paper", "paper folders: register, kit, init, ingest, build, check, bump, anchor, write, writer",
                          __doc__)
    ps = top.add_subparsers(dest="paper_cmd", metavar="<subcommand>")
    ps.required = True
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the working directory)")
    p = ps.add_parser("register", parents=[common], help="record a built paper folder in the session")
    p.add_argument("--dir", dest="paper_dir", required=True)
    p.set_defaults(fn=S.cmd_paper)
    p = ps.add_parser("kit", parents=[common], help="list the venue kits; --fetch downloads one")
    p.add_argument("--fetch", metavar="VENUE")
    p.add_argument("--from", dest="src", metavar="FOLDER", help="install from a folder downloaded by hand")
    p.add_argument("--kits", help="kit cache (default ~/.cache/researchrsi/kits)")
    p.set_defaults(fn=cmd_kit)
    p = ps.add_parser("init", parents=[common], help="create a paper folder from a venue kit")
    p.add_argument("--dir", dest="paper_dir", required=True)
    p.add_argument("--name", required=True, help="the method's name (becomes \\paper and the PDF's name)")
    p.add_argument("--venue", default="iclr2025")
    p.add_argument("--title", default="")
    p.add_argument("--mode", default="review", choices=MODES)
    p.add_argument("--kits", help="kit cache (default ~/.cache/researchrsi/kits)")
    p.add_argument("--fetch", action="store_true", help="download the kit first when it is not in the cache")
    p.set_defaults(fn=cmd_init)
    p = ps.add_parser("ingest", parents=[common], help="copy an analysis into inputs/ and write its digest")
    p.add_argument("--dir", dest="paper_dir", required=True)
    p.add_argument("--experiments", required=True)
    p.add_argument("--ideas")
    p.add_argument("--card", help="idea card id under --ideas, or a card path (default: the session's best)")
    p.set_defaults(fn=cmd_ingest)
    p = ps.add_parser("build", parents=[common], help="compile with latexmk, pdflatex or tectonic")
    p.add_argument("--dir", dest="paper_dir", required=True)
    p.add_argument("--mode", choices=MODES)
    p.add_argument("--engine", choices=ENGINES)
    p.set_defaults(fn=cmd_build)
    p = ps.add_parser("check", parents=[common], help="build and lint; exit 1 on problems")
    p.add_argument("--dir", dest="paper_dir", required=True)
    p.add_argument("--no-build", action="store_true")
    p.add_argument("--engine", choices=ENGINES)
    p.add_argument("--allow-raster", nargs="*", default=[])
    p.set_defaults(fn=cmd_check)
    p = ps.add_parser("numbers", parents=[common], help="print the numbers the check accepts")
    p.add_argument("--dir", dest="paper_dir", required=True)
    p.set_defaults(fn=cmd_numbers)
    p = ps.add_parser("bump", parents=[common], help="copy a version folder into the next version")
    p.add_argument("--dir", dest="paper_dir", required=True)
    p.add_argument("--to", required=True)
    p.set_defaults(fn=cmd_bump)
    p = ps.add_parser("anchor", parents=[common], help="PaperAnchor: create paper/sources.py or recompute tagged numbers")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--init", action="store_true")
    g.add_argument("--check", action="store_true")
    p.add_argument("--dir", dest="paper_dir", help="check only this paper folder")
    p.set_defaults(fn=cmd_anchor)
    from . import writer
    writer.add_parsers(ps, common)


if __name__ == "__main__":
    sys.exit(__import__("gs.cli").cli.main(["paper"] + sys.argv[1:]))
