"""State machine of the research loop, after ScientistTwo (arXiv 2609.19644): Sec. 3.1 to 3.6, the configuration of
Appendix A.2, and the CoE integrity audit of Sec. 4.2.

Standard library only. Keeps one state file per session, enforces the gates between stages, and says what to do
next. It never runs an experiment, writes a paper or judges a result itself: every verdict is recorded together with
the file that carries its evidence, and numbers such as a gain or a novelty score are read from files that scripts or
agents wrote, never typed on the command line.

The session folder defaults to `.researchrsi/` in the project, or `.labcrew/` or `.gs/` in a project made under an
earlier name (found by walking up from the working directory, gs/sessiondir.py); pass `--session <dir>` to use
another. Relative paths are resolved against the project root recorded at `researchrsi init`.

The loop (every stage follows Listing 1: a candidate, a critic, a refinement, a maximum number of rounds)
  framing      the task card from G (paper, code, benchmark)
  limitations  Limitation Extractor and Verifier, until sufficient or max_limitation_rounds        (3.1)
  seeds        initial idea h0, then the Idea Generator to n_seed ideas, each with a novelty score  (3.1)
  baseline     Baseline Coding Agent on the subset (E_base, C_base) and the original SOTA result     (3.2)
  evaluate     A_Coder per idea of round k: subset (Good / Bad / Engineer, N_eng), then full set     (3.2)
  refine       N_k evolved ideas; advance adds N_e unevaluated seeds. Stop at S successes, or after
               round K (zero successes then stops the run)                                          (3.3)
  select       Selector over the full-set Good ideas                                                (3.3)
  ablate       plans, runs, critic Good / Refine; Refine: h_new kept only if strictly superior      (3.4)
  draft        Initial Drafter (paper_format)                                                       (3.5)
  review       Peer Reviewer; below the threshold: rebuttal plan, runs, enhanced paper, re-review   (3.5)
  meta         Accept or Refine; Refine: h_new kept only if strictly superior, then ablate again    (3.6)
  audit        I1 score, I2 spec, I3 references, I4 method-code; the validation filter on every run  (4.2)

Commands
  init --problem "<text>" [--pack <name|dir>] [--<default> N ...]   (flags for every A.2 default)
  status | check | next [--json] | advance
  limitations extract --file <limitations/round-N.json|evidence.csv|limitations.json>
  limitations verify --evidence <limitations.csv|verify.json> [--verdict sufficient|insufficient]
  idea add <id> --card <path> --source initial|seed|evolved [--novelty <novelty.json>]   (else the card's
             novelty_score and novelty_report, as `researchrsi novelty apply` writes them)
  idea label <id> --phase subset|full --label Good|Bad|Engineer --reason "..." --experiments <path>
             [--evidence <compare.json>]
  idea drop <id> --reason "..."
  baseline --experiments <path> --sota <sota.json>
  validate --experiments <path> --status pass|fail --evidence <validation.json>
  select <id> --evidence <selection.json> [--commit <sha>]
  ablation plan --file <plans.json> | ablation label --label Good|Refine --reason "..." --experiments <path>
  refine --experiments <path> --evidence <compare.json> --card <path> [--commit <sha>] [--reason "..."]
  paper register --dir <paper dir>
  review record --round N --paper <paper dir>
  meta --evidence <meta_review.json> [--verdict Accept|Refine] [--reason "..."]
  audit --item score|spec|references|method-code --status pass|fail --evidence <file.json>
  budget --add-h X | --from-ledger <experiments dir>
  log "<text>"
  stop --reason "..."
"""
import argparse
import csv
import datetime
import hashlib
import json
import math
import os
import re
import tempfile

from . import stages as S
from . import debate as D
from . import sessiondir as SD

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES = os.path.join(PLUGIN_ROOT, "templates")
PACKS = os.path.join(PLUGIN_ROOT, "packs")
SESSION_DIRNAME = SD.NAME   # new sessions; an older project keeps .labcrew/ or .gs/ (gs/sessiondir.py)
CARD = "task_card.md"
SCHEMA = 1

GENERIC_SECTIONS = ("Problem", "Data and splits", "Primary metric and why", "Baseline", "Budget", "Risks")
LABELS = ("Good", "Bad", "Engineer")                      # Sec. 3.2: the Subset and Full-Set Critics' decisions
ABLATION_LABELS = ("Good", "Refine")                      # Sec. 3.4: d_abl
VERDICTS = ("Accept", "Refine")                           # Sec. 3.6: d_meta
LIMITATION_VERDICTS = ("sufficient", "insufficient")      # Sec. 3.1: the Limitation Verifier
IDEA_SOURCES = ("initial", "seed", "evolved", "synthesis")  # Sec. 3.1 (h0 and the Idea Generator), Sec. 3.3 (evolver);
                                                             # synthesis: a referee's merge of two debated ideas (v5)
POOL_SOURCES = ("initial", "seed", "synthesis")           # the seed pool H0 (synthesis only in scientist mode)
MODES = ("scientist", "scientisttwo")
PHASES = ("subset", "full")
# Sec. 4.2: the four checks of the CoE Integrity Audit (Meng et al., 2026).
AUDIT_ITEMS = ("score", "spec", "references", "method-code")
AUDIT_NAMES = {"score": "I1 score verification",
               "spec": "I2 specification compliance and protocol immutability",
               "references": "I3 reference verification",
               "method-code": "I4 method-code alignment"}
COMPARE_KEYS = ("metric", "baseline_runs", "candidate_runs", "gain", "ci")
PLACEHOLDER = re.compile(r"<[A-Za-z][^>\n]*>")       # the templates' <...> placeholders, not "p < 0.05"
PROBLEM_PLACEHOLDER = "<One paragraph: the task, why it matters, and what \"better\" means.>"
SEALED_LINE = re.compile(r"^\s*[-*]\s*Sealed test[^:\n]*:[ \t]*(\S[^\n]*)$", re.M | re.I)
GAIN_TOL = 1e-4

# The loop's numbers. Each entry is (config key, default, source); the source is the comment that names where the
# number comes from, and `researchrsi init` writes it to config.json under "sources". Every default is the paper's unless the
# source says it is not stated there.
PAPER_DEFAULTS = (
    ("max_limitation_rounds", 16, "A.2: 'We extract limitations for a maximum of 16 rounds.'"),
    ("novelty_refs", 2, "A.2: 'To evaluate novelty, ScientistTwo retrieves two reference papers'"),
    ("n0", 2, "A.2: 'In each idea experimentation round, we evaluate two candidates'; Sec. 3.3: round 0 runs the "
              "top-N0 seeds"),
    ("n_evolved", 1, "A.2: 'the other an evolved idea' (N_k, Sec. 3.3)"),
    ("n_explore", 1, "A.2: 'one selected from the seed ideas' (N_e, Sec. 3.3)"),
    ("max_rounds", 3, "A.2: 'We run this experimentation loop for up to four rounds', read as four rounds in total: "
                      "round 0 plus refinement rounds 1..K (Sec. 3.3), so K = 3"),
    ("target_successes", 4, "A.2: 'terminating early once four successful ideas are obtained' (S, Sec. 3.3)"),
    ("engineer_budget", 2, "A.2: 'we apply engineering techniques for at most two rounds' (N_eng, Sec. 3.2)"),
    ("n_ablation_plans", 5, "not stated in A.2; App. B, Table 15: '5-6 ablations per paper' (N_p, Sec. 3.4)"),
    ("max_ablation_refines", 1, "A.2: 'we refine the idea at most once' (N_abl, Sec. 3.4)"),
    ("max_review_rounds", 2, "A.2: 'the peer-review simulation runs for at most two rounds' (N_peer, Sec. 3.5)"),
    ("review_threshold", 8, "A.2: 'terminates early if the ScholarPeer review score reaches 8'; Sec. 3.5"),
    ("max_meta_refines", 1, "A.2: 'review-based refinement conducted at most once' (N_meta, Sec. 3.6)"),
    ("paper_format", "iclr2025", "A.2: 'We use the ICLR 2025 format for drafting, following the PaperOrchestra.'"),
    ("n_seed", None, "not stated in the paper; default N0 + K * N_e (5 with the defaults above), the fewest seeds "
                     "that never run out"),
    ("budget_h", 60.0, "not a parameter of the loop; Fig. 10(a): 2.5 days per task on average"),
)
DEFAULT_KEYS = tuple(k for k, _, _ in PAPER_DEFAULTS)

# The research team layered on the loop (plan v5). `mode` scientist turns on stance proposers, the idea debate,
# hypotheses with predictions, the hypothesis gate and the lab notebook; scientisttwo keeps the faithful v4 loop.
TEAM_DEFAULTS = (
    ("mode", "scientist", "plan v5: scientist adds the debate, hypotheses and notebook; scientisttwo is the faithful "
                          "ScientistTwo loop"),
    ("debate_rounds", 3, "plan v5: Swiss rounds of the idea tournament (scientist mode)"),
    ("seed_order", "elo", "plan v5: the seed pool is run in Elo order after the debate (novelty: by novelty score)"),
    ("elo_k", 32, "plan v5: Elo K factor"),
    ("elo_start", 1200, "plan v5: Elo rating of a new idea"),
    ("max_synthesis", 2, "plan v5: synthesis ideas a referee may add to the pool"),
)
TEAM_KEYS = tuple(k for k, _, _ in TEAM_DEFAULTS)


def mode(cfg):
    """scientist or scientisttwo; sessions made before v5 have no key and keep the faithful loop."""
    return cfg.get("mode") or "scientisttwo"


def team(cfg):
    return mode(cfg) == "scientist"


class StateError(Exception):
    """A refused command or an unreadable session; the CLI prints it and exits 1."""


def die(msg):
    raise StateError(msg)


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def read(p):
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read()


def write(p, s):
    """Write then rename, so a hook reading the file never sees half of it."""
    d = os.path.dirname(os.path.abspath(p))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=os.path.basename(p))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(s)
        os.replace(tmp, p)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def read_json(p, default=None):
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def write_json(p, obj):
    write(p, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def item(id_, text, fix=None):
    return {"id": id_, "text": text, "fix": fix}


# ---------------------------------------------------------------- session and paths

def find_session(session=None, start=None):
    """The session folder: `session` if given, else the nearest `.researchrsi/` (or an older `.labcrew/` or `.gs/`) with a
    state.json above `start`."""
    if session:
        return os.path.abspath(session)
    first = os.path.abspath(start or os.getcwd())
    _, cand = SD.holding(first, "state.json")
    return cand or SD.path(first)


def load(session=None):
    d = find_session(session)
    try:
        st = read_json(os.path.join(d, "state.json"))
        cfg = read_json(os.path.join(d, "config.json"))
    except ValueError as e:
        die(f"{d}: unreadable state ({e})")
    if not st or not cfg:
        die(f"{d} is not a researchrsi session: run `researchrsi init`")
    if cfg.get("root"):
        cfg["root"] = SD.root_of(d, cfg["root"])
    return d, st, cfg


def save(d, st):
    write_json(os.path.join(d, "state.json"), st)


def tick(st):
    """Next sequence number: records are ordered by it, not by timestamps (which tie within a second)."""
    st["seq"] = st.get("seq", 0) + 1
    return st["seq"]


def log(d, st, text):
    st.setdefault("log", []).append({"when": now(), "stage": st["stage"], "text": text})
    with open(os.path.join(d, "log.md"), "a", encoding="utf-8", newline="\n") as f:
        f.write(f"- {now()} [{st['stage']}] {text}\n")


def resolve(cfg, p):
    if p is None:
        return None
    return p if os.path.isabs(p) else os.path.abspath(os.path.join(cfg.get("root", os.getcwd()), p))


def real(cfg, p):
    return os.path.normcase(os.path.realpath(resolve(cfg, p)))


def inside(cfg, path, folder):
    """True when `path` is `folder` or lies under it."""
    a, b = real(cfg, path), real(cfg, folder)
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def gs(d, cfg, cmd):
    """A `researchrsi` command line for this session; names the session only when it is not the project's default
    session folder (.researchrsi/, or an older .labcrew/ or .gs/)."""
    root = cfg.get("root", "")
    if any(os.path.normcase(os.path.abspath(d)) == os.path.normcase(os.path.join(root, n)) for n in SD.NAMES):
        return f"researchrsi {cmd}"
    try:
        rel = os.path.relpath(d, root)
    except ValueError:
        rel = d
    rel = rel.replace("\\", "/")
    return f"researchrsi {cmd} --session {rel}"


# ---------------------------------------------------------------- task card and packs

def load_pack(spec):
    """A domain pack: a built-in name under packs/ or a folder with a pack.json."""
    if not spec:
        return None
    if os.path.isdir(spec):
        pdir = os.path.abspath(spec)
    elif re.fullmatch(r"[a-z0-9][a-z0-9_-]*", spec):
        pdir = os.path.join(PACKS, spec)
    else:
        die(f"unknown pack {spec!r}: give a built-in pack name or a folder with a pack.json")
    pj = os.path.join(pdir, "pack.json")
    if not os.path.isfile(pj):
        die(f"unknown pack {spec!r}: no pack.json in {pdir}")
    try:
        p = read_json(pj)
    except ValueError as e:
        die(f"{pj} is not valid JSON ({e})")
    for key in ("required_sections", "reviewer_personas"):
        v = p.get(key, [])
        if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
            die(f"{pj}: '{key}' must be a list of strings")
    p.setdefault("name", os.path.basename(pdir))
    p["dir"] = pdir
    return p


def section_body(text, head):
    m = re.search(rf"^##[ \t]+{re.escape(head)}(?:[ \t]*\(required\))?[ \t]*\n(.*?)(?=^##[ \t]|\Z)", text, re.S | re.M)
    return m.group(1) if m else None


def sealed_test_paths(session=None):
    """The paths on the task card's 'Sealed test' line (backticked, or separated by commas or semicolons)."""
    d = find_session(session)
    p = os.path.join(d, CARD)
    body = section_body(read(p), "Data and splits") if os.path.exists(p) else None
    m = SEALED_LINE.search(body or "")
    if not m or PLACEHOLDER.search(m.group(1)):
        return []
    ticks = re.findall(r"`([^`]+)`", m.group(1))
    return ticks or [x.strip() for x in re.split(r"[;,]", m.group(1)) if x.strip()]


def card_locked(cfg):
    """True once `researchrsi exp seal` has moved the test split out and locked the hooks' card (<root>/.researchrsi/task_card.json)."""
    try:
        c = read_json(SD.path(cfg.get("root", ""), "task_card.json"), None)
    except ValueError:
        return False
    return isinstance(c, dict) and bool(c.get("locked")) and bool(c.get("sealed"))


def final_records(cfg):
    """The sealed-split evaluations `researchrsi exp final` wrote to the registry (<root>/.researchrsi/final.jsonl by default)."""
    root = cfg.get("root", "")
    try:
        c = read_json(SD.path(root, "task_card.json"), None) or {}
    except ValueError:
        c = {}
    p = os.path.join(root, c.get("registry") or f"{SD.at(root)}/final.jsonl")
    if not os.path.isfile(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def final_items(cfg, st):
    """Before drafting, the baseline and C_best are each scored once on the sealed split, so the paper reports test
    numbers. A failed evaluation still counts (the split was opened); the paper reports it as failed."""
    if not card_locked(cfg) or not st.get("best"):
        return [], []
    recs = final_records(cfg)
    G, W = [], []
    for idea, exps in (("baseline", st["baseline"].get("experiments")), (st["best"]["idea"], st["best"]["experiments"])):
        mine = [r for r in recs if r.get("idea") == idea and (idea == "baseline" or real(cfg, r.get("experiments") or "")
                                                               == real(cfg, exps or ""))]
        if any(r.get("status") == "ok" for r in mine):
            continue
        if mine:
            W.append(item(f"draft.final.{idea}", f"the sealed-split evaluation of {idea} failed "
                          f"({mine[-1].get('out')}); the paper reports it as failed"))
        else:
            G.append(item(f"draft.final.{idea}", f"{idea} ({exps}) is not scored on the sealed test split yet; the "
                          "paper reports this test score", f"researchrsi exp final {idea}"))
    return G, W


def card_problems(d, cfg):
    path = os.path.join(d, cfg.get("task_card", {}).get("file", CARD))
    text = read(path) if os.path.exists(path) else ""
    try:
        shown = os.path.relpath(path, cfg.get("root", d)).replace(os.sep, "/")
    except ValueError:
        shown = path
    fix = f"edit {shown}" if text else f"recreate {shown} (researchrsi init)"
    out = []
    for head in cfg.get("task_card", {}).get("required_sections", GENERIC_SECTIONS):
        body = section_body(text, head)
        slug = re.sub(r"[^a-z0-9]+", "-", head.lower()).strip("-")
        if body is None:
            out.append(item(f"card.{slug}", f"task card: section '{head}' is missing", f"{fix}: add '## {head}'"))
        elif not body.strip() or PLACEHOLDER.search(body):
            out.append(item(f"card.{slug}", f"task card: '{head}' has placeholders or is empty",
                            f"{fix}: fill '## {head}'"))
        elif head == "Data and splits" and not SEALED_LINE.search(body):
            out.append(item("card.sealed-test", "task card: 'Data and splits' does not name the sealed test paths",
                            f"{fix}: add a line '- Sealed test: <paths>'"))
    return out


# ---------------------------------------------------------------- evidence

def has_verdicts(path):
    return os.path.exists(os.path.join(path, "analysis", "verdicts.json"))


def verdict_summary(path):
    v = read_json(os.path.join(path, "analysis", "verdicts.json"), {}) or {}
    claims = v.get("claims") or {}
    sup = [c for c, x in claims.items() if x.get("verdict") == "supports"]
    conf = [c for c in sup if claims[c].get("status") == "confirmatory"]
    return {"claims": len(claims), "supports": sup, "confirmatory": conf}


def gates_state(exp_dir):
    """(all gates passed or overridden, details) from the gates/<experiment>.json histories: the last record of each
    file is in force and its `result` is pass, fail or override."""
    g = os.path.join(exp_dir, "gates")
    if not os.path.isdir(g):
        return False, ["no gates/ folder (no sanity or reproduction gate recorded)"]
    details, ok = [], True
    files = [n for n in os.listdir(g) if n.endswith(".json")]
    if not files:
        return False, ["gates/ is empty"]
    for name in sorted(files):
        try:
            hist = read_json(os.path.join(g, name), None)
        except ValueError:
            hist = None
        if isinstance(hist, dict):
            hist = [hist]
        last = hist[-1] if isinstance(hist, list) and hist and isinstance(hist[-1], dict) else {}
        result = str(last.get("result", "")).lower()
        if result not in ("pass", "override"):
            ok = False
        details.append(f"{name[:-5]}: {result or 'no result'}")
    return ok, details


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _run_metric(cfg, run, metric):
    p = resolve(cfg, run)
    f = os.path.join(p, "metrics.json") if os.path.isdir(p) else p
    if not os.path.isfile(f):
        die(f"compare run {run}: no metrics.json")
    try:
        m = read_json(f)
    except ValueError:
        die(f"compare run {run}: {f} is not JSON")
    v = m.get(metric) if isinstance(m, dict) else None
    if v is None and isinstance(m, dict) and isinstance(m.get("metrics"), dict):
        v = m["metrics"].get(metric)
    if not _number(v):
        die(f"compare run {run}: metric '{metric}' not found in {f}")
    return float(v)


def read_compare(cfg, path):
    """The compare JSON the comparison script writes: {metric, baseline_runs, candidate_runs, gain, ci} and an optional
    higher_is_better (default true). The gain must match the runs' own metrics.json files."""
    p = resolve(cfg, path)
    if not os.path.isfile(p):
        die(f"compare file not found: {path}")
    try:
        c = read_json(p)
    except ValueError as e:
        die(f"{path} is not JSON ({e}); --evidence must be the compare.json a comparison script wrote")
    if not isinstance(c, dict):
        die(f"{path}: expected a JSON object with {', '.join(COMPARE_KEYS)}")
    missing = [k for k in COMPARE_KEYS if k not in c]
    if missing:
        die(f"{path}: missing {', '.join(missing)} (schema: {', '.join(COMPARE_KEYS)})")
    if not isinstance(c["metric"], str) or not c["metric"].strip():
        die(f"{path}: 'metric' must name the metric")
    for k in ("baseline_runs", "candidate_runs"):
        if not isinstance(c[k], list) or not c[k] or not all(isinstance(x, str) and x for x in c[k]):
            die(f"{path}: '{k}' must be a non-empty list of run paths")
    if not _number(c["gain"]):
        die(f"{path}: 'gain' must be a number")
    ci = c["ci"]
    if not (isinstance(ci, list) and len(ci) == 2 and all(_number(x) for x in ci) and ci[0] <= ci[1]):
        die(f"{path}: 'ci' must be [low, high]")
    hib = c.get("higher_is_better", True)
    base = [_run_metric(cfg, r, c["metric"]) for r in c["baseline_runs"]]
    cand = [_run_metric(cfg, r, c["metric"]) for r in c["candidate_runs"]]
    diff = sum(cand) / len(cand) - sum(base) / len(base)
    expected = diff if hib else -diff
    if abs(c["gain"] - expected) > GAIN_TOL * max(1.0, abs(expected)):
        die(f"{path}: gain {c['gain']} does not match the runs' metrics.json ({expected:.6g}); rerun the comparison script")
    if "strictly_superior" in c and c["strictly_superior"] is not (c["gain"] > 0):
        die(f"{path}: strictly_superior is {c['strictly_superior']} but the gain is {c['gain']}; rerun the comparison script")
    return c


def check_compare_runs(cfg, comp, path, references, candidate, ref_name):
    """The compare must set the candidate's runs against the right reference: Sec. 3.2 compares the subset runs with
    the reproduced baseline E_base and the full-set runs with the original SOTA result; Sec. 3.4 and 3.6 compare
    h_new with the current best."""
    for r in comp["baseline_runs"]:
        if not any(inside(cfg, r, ref) for ref in references):
            die(f"{path}: baseline run {r} is not from {ref_name} ({', '.join(references)})")
    for r in comp["candidate_runs"]:
        if not inside(cfg, r, candidate):
            die(f"{path}: candidate run {r} is not under {candidate}")


def beat_reported_sota(cfg, st, comp, path):
    """If sota.json gives the compared metric for the split the candidate ran on, the candidate's mean must exceed it.
    sota.json: {"<metric>": value, "split": "val"|"test"|..., "source": "<where in G>"}."""
    sp = st["baseline"].get("sota")
    if not sp:
        return
    try:
        rec = read_json(resolve(cfg, sp))
    except (OSError, ValueError):
        return
    metric = comp.get("metric")
    ref = rec.get(metric)
    split = rec.get("split")
    cand = comp.get("candidate_mean")
    if cand is None and comp.get("per_run"):
        vals = [v for k, v in comp["per_run"].items() if k in map(str, comp["candidate_runs"])]
        cand = sum(vals) / len(vals) if vals else None
    if not isinstance(ref, (int, float)) or cand is None or split in (None, "", "test"):
        return
    if comp.get("split") not in (None, split):
        return
    better = cand > ref if comp.get("higher_is_better", True) else cand < ref
    if not better:
        die(f"{path}: the candidate's {metric} {cand:.4g} does not beat the original SOTA result {ref:.4g} "
            f"({sp}, split {split})")


def evidence_json(cfg, path, what):
    p = resolve(cfg, path)
    if not p or not os.path.isfile(p):
        die(f"evidence not found: {path}")
    try:
        rec = read_json(p)
    except ValueError:
        die(f"{what} needs a JSON evidence file; {path} is not JSON")
    if not isinstance(rec, dict):
        die(f"{what}: {path} must hold a JSON object")
    return rec


def nonempty(x):
    return (isinstance(x, str) and x.strip()) or (isinstance(x, list) and len(x) > 0)


# ---------------------------------------------------------------- ideas

def live_ideas(st):
    return {i: x for i, x in st["ideas"].items() if not x.get("dropped")}


def successes(st):
    """Ideas whose terminal decision d_h is Good: Good on the full set (Sec. 3.2 and 3.3)."""
    return [i for i, x in live_ideas(st).items() if x.get("label_full") == "Good"]


def seeds_ranked(st):
    """H0 sorted by novelty score, highest first (Sec. 3.1); ties keep the order of registration. After the debate
    stage with seed_order elo (scientist mode), sorted by tournament rating first."""
    seeds = [(i, x) for i, x in live_ideas(st).items() if x["source"] in POOL_SOURCES]
    if st.get("seed_rank") == "elo":
        r = (st.get("tournament") or {}).get("ratings") or {}
        return [i for i, x in sorted(seeds, key=lambda kv: (-r.get(kv[0], 0.0), -(kv[1].get("novelty_score") or 0),
                                                             kv[1]["seq"]))]
    return [i for i, x in sorted(seeds, key=lambda kv: (-(kv[1].get("novelty_score") or 0), kv[1]["seq"]))]


def seed_count(st):
    """Seeds that count against n_seed: h0 and the generated seeds (synthesis ideas have their own cap)."""
    return len([i for i, x in live_ideas(st).items() if x["source"] in ("initial", "seed")])


def unevaluated_seeds(st):
    return [i for i in seeds_ranked(st) if st["ideas"][i]["round"] is None]


def round_ideas(st, k):
    ids = [(i, x) for i, x in live_ideas(st).items() if x["round"] == k]
    return [i for i, x in sorted(ids, key=lambda kv: (kv[1].get("scheduled_seq") or kv[1]["seq"], kv[0]))]


def pending(st):
    """Ideas of the current round that still need a critic label (subset, or full after a subset Good), in order."""
    out = []
    for i in round_ideas(st, st["round"]):
        x = st["ideas"][i]
        if x.get("label_subset") in (None, "Engineer"):
            out.append((i, "subset"))
        elif x.get("label_subset") == "Good" and x.get("label_full") in (None, "Engineer"):
            out.append((i, "full"))
    return out


def schedule(st, ids, k):
    for i in ids:
        st["ideas"][i]["round"] = k
        st["ideas"][i]["scheduled_seq"] = tick(st)


def front_matter(path):
    """The `key: value` lines between the card's opening '---' lines."""
    m = re.match(r"\ufeff?---\s*\n(.*?)\n---", read(path), re.S)
    out = {}
    for line in (m.group(1).splitlines() if m else []):
        if ":" in line and not line.startswith((" ", "\t")):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def card_novelty(cfg, card, idea_id):
    """The Novelty Checker's score as `researchrsi novelty apply` writes it into the card: novelty_score (1 to 5), the
    verdict in novelty, and novelty_report, the report of the check. None when the card has no score."""
    fm = front_matter(resolve(cfg, card))
    status = fm.get("novelty", "unchecked")
    if status == "already-done":
        die(f"{card}: novelty is already-done. \"Is it novel?\" no: generate a more novel idea (Table 1)")
    raw = fm.get("novelty_score")
    if not raw:
        return None
    try:
        score = float(raw)
    except ValueError:
        die(f"{card}: novelty_score {raw!r} is not a number")
    report = fm.get("novelty_report")
    if not report or not os.path.exists(resolve(cfg, report)):
        die(f"{card}: novelty_score needs the novelty_report of the check that produced it (researchrsi novelty apply)")
    return {"score": score, "file": report, "references": None, "status": status}


def read_novelty(cfg, path, idea_id):
    """A novelty JSON: a score and at least novelty_refs reference papers (A.2)."""
    rec = evidence_json(cfg, path, "a novelty score")
    score = rec.get("score", rec.get("novelty_score"))
    if not _number(score):
        die(f"{path}: no numeric 'score' (the Novelty Checker's novelty score)")
    refs = rec.get("references", rec.get("refs", rec.get("papers")))
    if not isinstance(refs, list) or len(refs) < cfg["novelty_refs"]:
        die(f"{path}: the novelty check needs at least {cfg['novelty_refs']} reference papers in "
            "'references' (A.2)")
    if rec.get("idea") not in (None, idea_id):
        die(f"{path} scores idea {rec.get('idea')}, not {idea_id}")
    if rec.get("novel") is False or str(rec.get("verdict", "")).lower() in ("not-novel", "already-done"):
        die(f"{path}: \"Is it novel?\" no. Generate a more novel idea instead (Table 1: add more novel ideas)")
    return {"score": float(score), "file": path, "references": len(refs)}


def final_label(x):
    """An idea's terminal decision d_h, or None while it is unfinished."""
    if x.get("label_full") in ("Good", "Bad"):
        return x["label_full"]
    return "Bad" if x.get("label_subset") == "Bad" else None


def check_traces(cfg, st, card, idea_id):
    """An evolved card cites the execution traces it learns from (Sec. 3.3) as `evolved_from: H2=Good; H5=Bad`,
    and each label must be the one the state recorded."""
    raw = front_matter(resolve(cfg, card)).get("evolved_from", "")
    pairs = [x.strip() for x in re.split(r"[;,]", raw) if x.strip()]
    if not pairs:
        die(f"{card}: an evolved idea names its traces in the front matter: evolved_from: <id>=Good|Bad; ...")
    for pair in pairs:
        tid, _, label = (t.strip() for t in pair.partition("="))
        x = st["ideas"].get(tid)
        if not x:
            die(f"{card}: evolved_from cites {tid}, which is not a recorded idea")
        if final_label(x) is None or final_label(x) != label:
            die(f"{card}: evolved_from says {tid}={label}, but the recorded trace is {final_label(x) or 'unfinished'}")
    return pairs


def validation(st, cfg, path):
    return st["validations"].get(real(cfg, path)) if path else None


# ---------------------------------------------------------------- the status of the stages with inner loops

def limitations_status(st, cfg):
    R = st["limitations"]["rounds"]
    if not R:
        return "extract"
    last = R[-1]
    if not last.get("verify"):
        return "verify"
    if last["verify"]["verdict"] == "sufficient":
        return "done"
    if len(R) >= cfg["max_limitation_rounds"]:
        return "exhausted"
    return "extract"


def ablate_status(st, cfg):
    """(status, detail) of the current ablation pass (Sec. 3.4): plan, label, refine or done."""
    ab = st["ablation"]
    best = st["best"] or {}
    marker = max(ab.get("pass_seq", 0), best.get("seq", 0))
    plans = [p for p in ab["plans"] if p["seq"] > marker]
    if not plans:
        return "plan", None
    plan = plans[-1]
    labels = [x for x in ab["labels"] if x["seq"] > plan["seq"]]
    if not labels:
        return "label", plan
    lab = labels[-1]
    if lab["label"] == "Good":
        return "done", "Good"
    used = [r for r in st["refines"] if r["stage"] == "ablate" and r["seq"] > ab.get("pass_seq", 0)]
    if [r for r in used if r["seq"] > lab["seq"]]:
        return "done", "discarded"                   # a kept h_new moves the marker and asks for new plans
    if len(used) >= cfg["max_ablation_refines"]:
        return "done", "refines exhausted"
    return "refine", lab


def rebuttal_plan(cfg, st):
    """(ok, text) for reviews/round-N/rebuttal-plan.json of the last reviewed paper: every task done with results.

    Sec. 3.5: the Rebuttal Planner forms N_t supplementary experimental tasks, and N_t may be zero when every
    weakness is about the writing. A plan with no task then needs writing rows whose plans are filled in; the
    paper enhancer still registers a new paper version before the next review round (review_status)."""
    r = st["review"]
    n = len(r["scores"])
    reviewed = r["review_papers"][-1]
    rel = f"reviews/round-{n}/rebuttal-plan.json"
    p = os.path.join(resolve(cfg, reviewed), *rel.split("/"))
    try:
        rec = read_json(p, None)
    except ValueError:
        rec = None
    if not isinstance(rec, dict) or not isinstance(rec.get("tasks"), list):
        return False, f"no rebuttal plan with tasks or writing rows at {reviewed}/{rel}"
    if not rec["tasks"]:
        writing = rec.get("writing") if isinstance(rec.get("writing"), list) else []
        if not writing:
            return False, f"no rebuttal plan with tasks or writing rows at {reviewed}/{rel}"
        unfilled = [str(w.get("id", k)) if isinstance(w, dict) else str(k) for k, w in enumerate(writing)
                    if not isinstance(w, dict) or not nonempty(w.get("plan"))
                    or PLACEHOLDER.search(str(w.get("plan")))]
        if unfilled:
            return False, f"rebuttal plan {reviewed}/{rel}: no experiment task, and writing row(s) " \
                          f"{', '.join(unfilled)} have no filled plan"
        return True, f"no experiment task; {len(writing)} writing row(s) for the paper enhancer"
    open_ = [t.get("id", str(k)) for k, t in enumerate(rec["tasks"])
             if not isinstance(t, dict) or t.get("status") != "done" or not nonempty(t.get("results"))
             or not os.path.exists(resolve(cfg, t["results"]))]
    if open_:
        return False, f"rebuttal plan {reviewed}/{rel}: {len(rec['tasks']) - len(open_)}/{len(rec['tasks'])} tasks done " \
                      f"with results (open: {', '.join(map(str, open_))})"
    return True, f"{len(rec['tasks'])} rebuttal tasks done"


def review_status(st, cfg):
    """(status, round) of the review-rebuttal cycle (Sec. 3.5): review, rebuttal, enhance, done or exhausted."""
    r = st["review"]
    n = len(r["scores"])
    if n == 0:
        return "review", 1
    if r["scores"][-1] >= cfg["review_threshold"]:
        return "done", n
    if n >= cfg["max_review_rounds"]:
        return "exhausted", n
    ok, _ = rebuttal_plan(cfg, st)
    if not ok:
        return "rebuttal", n
    if r["paper_seq"] < r["recorded_seq"][-1]:
        return "enhance", n
    return "review", n + 1


def meta_status(st, cfg):
    """verdict, accept, refine, kept, discarded or exhausted (Sec. 3.6)."""
    r = st["review"]
    last_review = r["recorded_seq"][-1] if r["recorded_seq"] else 0
    vs = [v for v in st["meta"]["verdicts"] if v["seq"] > last_review]
    if not vs:
        return "verdict"
    v = vs[-1]
    if v["verdict"] == "Accept":
        return "accept"
    recs = [x for x in st["refines"] if x["stage"] == "meta" and x["seq"] > v["seq"]]
    if recs:
        return recs[-1]["outcome"]
    if len([x for x in st["refines"] if x["stage"] == "meta"]) >= cfg["max_meta_refines"]:
        return "exhausted"
    return "refine"


def refine_pending(st, cfg):
    if st["stage"] == "ablate" and ablate_status(st, cfg)[0] == "refine":
        return "ablate"
    if st["stage"] == "meta" and meta_status(st, cfg) == "refine":
        return "meta"
    return None


def solution_folders(st):
    """Every experiments folder that carried a solution: idea runs (subset, full) and every h_new."""
    out = []
    for x in st["ideas"].values():
        for ph in PHASES:
            out += [h["experiments"] for h in x["labels"][ph]]
    out += [r["experiments"] for r in st["refines"]]
    return out


def step_of(st, cfg):
    s = st["stage"]
    if s == "limitations":
        return limitations_status(st, cfg)
    if s == "seeds":
        return f"{seed_count(st)}/{cfg['n_seed']} seeds"
    if s == "debate":
        return D.status(st, cfg)
    if s == "evaluate":
        p = pending(st)
        return f"{p[0][0]} {p[0][1]}" if p and len(successes(st)) < cfg["target_successes"] else "round complete"
    if s == "ablate":
        return ablate_status(st, cfg)[0]
    if s == "review":
        a, n = review_status(st, cfg)
        return f"{a} (round {n})"
    if s == "meta":
        return meta_status(st, cfg)
    return s


# ---------------------------------------------------------------- gates

def problems_for(d, st, cfg):
    """(problems, gate items, warnings): structural problems always block; gate items block `advance` only."""
    P, G, W = [], [], []
    stage = st["stage"]
    c = lambda cmd: gs(d, cfg, cmd)    # noqa: E731
    b = st["budget"]
    if b["used_h"] > cfg["budget_h"]:
        msg = f"compute budget exceeded: {b['used_h']:.1f} of {cfg['budget_h']} h"
        if stage in S.RUN_STAGES:
            P.append(item("budget.exceeded", msg + " (no more runs)", c('stop --reason "compute budget exhausted"')))
        else:
            W.append(item("budget.exceeded", msg + " (no more runs; finish with what exists)"))
    cards = card_problems(d, cfg)
    for x in cards:
        (G if stage == "framing" else P).append(x)
    if stage == "framing" and not cards and not card_locked(cfg):
        tests = " ".join(f"--test {x}" for x in sealed_test_paths(d)) or "--test <paths>"
        G.append(item("framing.seal", "the test split is not sealed and the task card is not locked",
                      c(f"exp seal {tests} --final-cmd '<evaluation command template>'")))
    live = live_ideas(st)
    for i, x in live.items():
        if not os.path.exists(resolve(cfg, x["card"])):
            P.append(item(f"idea.{i}.card", f"{i}: card not found: {x['card']}", c(f'idea drop {i} --reason "card lost"')))
    nseeds = seed_count(st)
    if nseeds > cfg["n_seed"]:
        P.append(item("seeds.cap", f"{nseeds} seeds, more than n_seed {cfg['n_seed']}: drop the least novel",
                      c('idea drop <id> --reason "ranked out"')))

    if stage == "limitations":
        status = limitations_status(st, cfg)
        n = len(st["limitations"]["rounds"])
        if status == "extract":
            G.append(item(f"limitations.extract{n + 1}", f"limitation round {n + 1}: the limitation-extractor "
                          + ("adds the missing limitations" if n else "extracts the limitations of G"),
                          c(f"limitations extract --file {cfg['paths']['ideas']}/limitations/round-{n + 1}.json")))
        elif status == "verify":
            G.append(item(f"limitations.verify{n}", f"limitation round {n}: the limitation-verifier's verdict "
                          "(\"Can guide novel improvement?\") is not recorded",
                          c(f"limitations verify --evidence {cfg['paths']['ideas']}/limitations/verify-{n}.json")))
    if stage == "seeds":
        ranked = seeds_ranked(st)
        init = [i for i in ranked if st["ideas"][i]["source"] == "initial"]
        if not init:
            G.append(item("seeds.initial", "the initial idea h0 is not registered",
                          c("idea add h0 --card <path> --source initial --novelty <novelty.json>")))
        elif seed_count(st) < cfg["n_seed"]:
            G.append(item("seeds.count", f"{seed_count(st)} of {cfg['n_seed']} seed ideas registered (n_seed)",
                          c("idea add <id> --card <path> --source seed --novelty <novelty.json>")))
        if init:
            s0 = st["ideas"][init[0]]["novelty_score"]
            low = [i for i in ranked if st["ideas"][i]["source"] == "seed" and st["ideas"][i]["novelty_score"] < s0]
            if low:
                W.append(item("seeds.lower", f"seeds {', '.join(low)} score below h0 ({s0}); Sec. 3.1 expands the pool "
                              "with higher-novelty ideas"))
    if stage == "debate":
        ds = D.status(st, cfg)
        if ds == "skip":
            W.append(item("debate.skip", "fewer than two ideas in the pool: no debate"))
        elif ds == "pair":
            n = len(D.tour(st)["rounds"]) + 1
            G.append(item(f"debate.pair{n}", f"debate round {n} of {cfg.get('debate_rounds', 3)} is not paired",
                          c("tourney pair")))
        elif ds == "debate":
            for did, rnd, x, y in D.open_debates(st):
                G.append(item(f"debate.{did}", f"debate {did} ({x} vs {y}): no referee verdict recorded",
                              c(f"debate record --file {D.folder(cfg, did)}/verdict.json")))
        for rec in D.tour(st)["debates"]:
            if rec.get("proposed_synthesis") and not rec.get("synthesis"):
                W.append(item(f"debate.synthesis.{rec['id']}", f"the referee of {rec['id']} proposed a synthesis "
                              f"({rec['proposed_synthesis'].get('title')}); a proposer may write and register it"))
    if stage == "baseline":
        bl = st["baseline"]
        if not bl["experiments"]:
            G.append(item("baseline.missing", "no baseline experiment folder recorded",
                          c("baseline --experiments <path> --sota <sota.json>")))
        else:
            e = resolve(cfg, bl["experiments"])
            if not os.path.isdir(e):
                P.append(item("baseline.folder", f"baseline experiments folder not found: {e}",
                              c("baseline --experiments <path> --sota <sota.json>")))
            else:
                ok, details = gates_state(e)
                if not ok:
                    G.append(item("baseline.gates", f"the gates of {bl['experiments']} are not all passed or overridden "
                                  f"({'; '.join(details)})", "researchrsi exp gate, then "
                                  + c(f"baseline --experiments {bl['experiments']} --sota <sota.json>")))
        if not bl.get("sota"):
            G.append(item("baseline.sota", "the original SOTA result of G is not recorded (the full-set critic compares "
                          "against it)", c("baseline --experiments <path> --sota <sota.json>")))
    if stage == "evaluate" and len(successes(st)) < cfg["target_successes"]:
        for i, phase in pending(st):
            G.append(item(f"evaluate.{i}.{phase}", f"{i}: {phase} label pending ({S.QUESTIONS[phase]})",
                          c(f'idea label {i} --phase {phase} --label Good|Bad|Engineer --reason "..." '
                            f'--experiments <path> --evidence <compare.json>')))
    if stage == "refine":
        nxt = [i for i, x in live.items() if x["round"] == st["round"] + 1 and x["source"] == "evolved"]
        if len(nxt) < cfg["n_evolved"]:
            G.append(item("refine.evolved", f"{len(nxt)} of {cfg['n_evolved']} evolved idea(s) for round "
                          f"{st['round'] + 1}", c("idea add <id> --card <path> --source evolved")))
        if not unevaluated_seeds(st):
            W.append(item("refine.seeds", "no unevaluated seed is left; the round runs the evolved ideas only"))
    if stage == "select":
        if not st["best"]:
            G.append(item("select.best", "the selector's choice is not recorded",
                          c("select <id> --evidence <selection.json> --commit <sha>")))
        elif st["best"]["idea"] not in successes(st):
            P.append(item("select.not-success", f"best {st['best']['idea']} is not a full-set Good idea",
                          c("select <full-set Good id> --evidence <selection.json>")))
    if stage in ("ablate", "draft", "review", "meta", "audit") and not st["best"]:
        P.append(item("best.missing", "no best idea recorded", c("select <id> --evidence <selection.json>")))
    elif stage == "ablate":
        status, detail = ablate_status(st, cfg)
        if status == "plan":
            G.append(item("ablate.plan", f"no ablation plan for the current best (version {st['best']['version']})",
                          c("ablation plan --file <plans.json>")))
        elif status == "label":
            if detail["count"] < cfg["n_ablation_plans"]:
                W.append(item("ablate.plans", f"{detail['count']} ablation plans, fewer than n_ablation_plans "
                              f"{cfg['n_ablation_plans']}"))
            G.append(item("ablate.label", "run the ablation plans and record the ablation-critic's label (\"Is the "
                          "component breakdown clean?\")",
                          c('ablation label --label Good|Refine --reason "..." --experiments <path>')))
        elif status == "refine":
            G.append(item("ablate.refine", "ablation Refine: the fullset-engineer builds h_new, the validation filter "
                          "checks it, and the result-comparison agent records it",
                          c("refine --experiments <path> --evidence <compare.json> --card <path> --commit <sha>")))
    if stage == "draft":
        g, w = final_items(cfg, st)
        G += g
        W += w
    if stage == "draft" and st["review"]["paper_seq"] <= st.get("draft_seq", 0):
        G.append(item("draft.paper", "no paper registered for this draft", c("paper register --dir <paper dir>")))
    if stage == "review":
        status, n = review_status(st, cfg)
        r = st["review"]
        if status == "review":
            G.append(item(f"review.round{n}", f"review round {n} not recorded",
                          c(f"review record --round {n} --paper {r['paper'] or '<paper dir>'}")))
        elif status == "rebuttal":
            _, text = rebuttal_plan(cfg, st)
            G.append(item(f"review.rebuttal{n}", text + f" (rating {r['scores'][-1]} is below "
                          f"{cfg['review_threshold']})", f"write and finish "
                          f"{r['review_papers'][-1]}/reviews/round-{n}/rebuttal-plan.json"))
        elif status == "enhance":
            G.append(item(f"review.enhance{n}", "register the paper-enhancer's revised paper made after review "
                          f"round {n}", c("paper register --dir <new paper dir>")))
    if stage == "meta":
        status = meta_status(st, cfg)
        if status == "verdict":
            G.append(item("meta.verdict", "meta-review verdict for the current paper not recorded",
                          c("meta --evidence <meta_review.json>")))
        elif status == "refine":
            G.append(item("meta.refine", "meta-review Refine: the fullset-engineer builds h_new from the meta-critique, "
                          "the validation filter checks it, and the result-comparison agent records it",
                          c("refine --experiments <path> --evidence <compare.json> --card <path> --commit <sha>")))
    if stage == "audit":
        for it in AUDIT_ITEMS:
            rec = st["audit"].get(it)
            fix = c(f"audit --item {it} --status pass --evidence <{it}.json>")
            if not rec:
                G.append(item(f"audit.{it}", f"{AUDIT_NAMES[it]} ('{it}') not recorded", fix))
            elif rec["status"] != "pass":
                G.append(item(f"audit.{it}", f"{AUDIT_NAMES[it]} ('{it}') failed: {rec.get('evidence')}", fix))
            elif rec["seq"] < st["review"]["paper_seq"]:
                G.append(item(f"audit.{it}", f"{AUDIT_NAMES[it]} ('{it}') predates the current paper; check again", fix))
        for f in sorted(set(solution_folders(st))):
            if not validation(st, cfg, f):
                G.append(item(f"audit.validation.{f}", f"{f} has no validation filter record",
                              c(f"validate --experiments {f} --status pass|fail --evidence <validation.json>")))
    return P, G, W


# ---------------------------------------------------------------- next

def next_data(d, st, cfg):
    P, G, W = problems_for(d, st, cfg)
    stage = st["stage"]
    spec = S.SPEC[stage]
    pack = cfg.get("pack") or {}
    extra = [h for h in cfg.get("task_card", {}).get("required_sections", []) if h not in GENERIC_SECTIONS]
    personas = pack.get("reviewer_personas") or []
    fmt = dict({k: cfg[k] for k in DEFAULT_KEYS}, ideas=cfg["paths"]["ideas"],
               **{k: cfg.get(k, v) for k, v, _ in TEAM_DEFAULTS})
    do = spec["do"].format(pack=(", plus the pack's sections (" + ", ".join(extra) + ")") if extra else "",
                           personas=(f" with the personas {', '.join(personas)}") if personas else "", **fmt)
    commands = list(spec["commands"])
    must = list(spec["must_produce"])
    from . import writer as WR
    writer, notice = WR.resolve(cfg)
    if stage in S.SCIENTISTCREW and writer == "scientistcrew":
        sc = S.SCIENTISTCREW[stage]
        wfmt = dict(fmt, ws=WR.writer_root(cfg) + "/v1")
        do = sc["do"].format(**wfmt) if sc.get("replace") else do + " " + sc["do"].format(**wfmt)
        commands = list(sc["commands"]) if sc.get("replace") else commands + [x for x in sc["commands"]
                                                                              if x not in commands]
        commands = [x.format(**wfmt) for x in commands]
        if sc.get("must_produce"):
            must = list(sc["must_produce"])
    if stage == "draft" and notice:
        W.append(item("writer", notice))
    pend = []
    if stage == "evaluate":
        for i, phase in pending(st):
            x = st["ideas"][i]
            pend.append({"id": i, "phase": phase, "source": x["source"], "novelty_score": x.get("novelty_score"),
                         "question": S.QUESTIONS[phase], "engineer_attempts": x["engineer_attempts"][phase],
                         "engineer_budget": cfg["engineer_budget"], "card": x["card"],
                         "elo": ((st.get("tournament") or {}).get("ratings") or {}).get(i),
                         "hypotheses": [{"id": h["id"], "status": h["status"]} for h in x.get("hypotheses") or []]})
    agents = list(spec["agents"])
    extra = S.TEAM.get(stage) if team(cfg) else None
    if extra:
        agents += [x for x in extra["agents"] if x not in agents]
        do = do + " " + extra["do"].format(notebook=cfg["paths"].get("notebook") or "research/notebook.md", **fmt)
        commands += [x for x in extra["commands"] if x not in commands]
    debates = []
    if stage == "debate":
        for did, rnd, x, y in D.open_debates(st):
            debates.append({"id": did, "round": rnd, "a": x, "b": y, "folder": D.folder(cfg, did),
                            "cards": {x: st["ideas"][x]["card"], y: st["ideas"][y]["card"]}})
    from . import notebook as NB
    from . import hyp as HY
    if mode(cfg) == "scientist" and stage not in S.TERMINAL:
        for iid, x in st["ideas"].items():
            if not x.get("dropped") and not HY.tested(x) and HY.card_differs(cfg, x):
                G.append(item("hyp.sync", f"{iid}: its card was revised after registration and states other "
                              "hypotheses than the ledger", f"researchrsi hyp sync {iid}"))
    protocol = [] if stage in S.TERMINAL else NB.open_protocol(d)
    for q in protocol:
        G.append(item("protocol", f"protocol question [{q['seq']}] waits for a person: {q['text']}",
                      f"stop the session; a person answers with `researchrsi note answer {q['seq']} --text \"...\"`"))
    return {
        "schema": SCHEMA,
        "session": d,
        "stage": stage,
        "step": step_of(st, cfg),
        "question": spec["question"],
        "round": st["round"],
        "max_rounds": cfg["max_rounds"],
        "successes": {"count": len(successes(st)), "target": cfg["target_successes"]},
        "mode": mode(cfg),
        "orchestrator": S.qualified(S.ORCHESTRATOR),
        "allowed_agents": [S.qualified(a) for a in agents
                           if S.figure_team_on(cfg) or a not in S.FIGURE_TEAM],
        "reviewer_personas": personas,
        "instructions": do,
        "commands": [gs(d, cfg, x[len("researchrsi "):].format(**fmt)) if x.startswith("researchrsi ") else x
                     for x in commands],
        "pending": pend,
        "debates": debates,
        "must_produce": [m.format(**fmt) for m in must],
        "writer": writer,
        "gate_open": G,
        "problems": P,
        "warnings": W,
        "budget": {"used_h": round(st["budget"]["used_h"], 4), "cap_h": cfg["budget_h"]},
        "can_advance": stage not in S.TERMINAL and not P and not G and not S.until_reached(stage),
        "stop_allowed": stage in S.TERMINAL or S.until_reached(stage) or bool(protocol),
        "until": S.until_stage(),
        "protocol_questions": [q["seq"] for q in protocol],
    }


def next_json(root=None):
    """`researchrsi next --json` as a dict, for hooks. `root` is the project root or the session folder; None if no session."""
    root = os.path.abspath(root or os.getcwd())
    d = root if os.path.isfile(os.path.join(root, "state.json")) else find_session(start=root)
    if not os.path.isfile(os.path.join(d, "state.json")):
        return None
    d, st, cfg = load(d)
    return next_data(d, st, cfg)


def render_next(n):
    s = n["successes"]
    L = [f"stage: {n['stage']} ({n['step']}; round {n['round']}/{n['max_rounds']}, successes {s['count']}/{s['target']}; "
         f"mode {n.get('mode', 'scientisttwo')})",
         f"agents: {', '.join(n['allowed_agents']) or 'none (the scientist works alone)'}",
         f"critic: {n['question']}",
         f"do:     {n['instructions']}"]
    if n["commands"]:
        L.append("commands:")
        L += [f"  {x}" for x in n["commands"]]
    if n["must_produce"]:
        L.append("must produce:")
        L += [f"  {x}" for x in n["must_produce"]]
    for p in n["pending"]:
        hy = ", ".join(f"{h['id']} {h['status']}" for h in p.get("hypotheses") or [])
        L.append(f"  pending: {p['id']} ({p['phase']}; {p['source']}; novelty score "
                 f"{p['novelty_score'] if p['novelty_score'] is not None else '-'}; engineer attempts "
                 f"{p['engineer_attempts']}/{p['engineer_budget']}; card {p['card']}"
                 + (f"; hypotheses {hy}" if hy else "") + ")")
    for x in n.get("debates") or []:
        L.append(f"  debate: {x['id']} ({x['a']} vs {x['b']}) in {x['folder']}/")
    L += [f"warning: {w['text']}" for w in n["warnings"]]
    for title, items in (("problems to fix first:", n["problems"]), ("gate:", n["gate_open"])):
        if items:
            L.append(title)
            for x in items:
                L.append(f"  {x['text']}")
                if x["fix"]:
                    L.append(f"    fix: {x['fix']}")
    b = n["budget"]
    L.append(f"budget: {b['used_h']:.1f}/{b['cap_h']} h")
    if n.get("protocol_questions"):
        L.append("a protocol question waits for a person: stop the session now and do not work around it")
    if n.get("until") and n["stage"] not in S.TERMINAL and S.until_reached(n["stage"], n["until"]):
        L.append(f"this run ends at stage {n['until']}: it is reached, so stop here and do not start its work")
    L.append(f"can advance: {'yes' if n['can_advance'] else 'no'}; stop allowed: {'yes' if n['stop_allowed'] else 'no'}")
    return "\n".join(L)


# ---------------------------------------------------------------- commands

def need_stage(st, *stages):
    if st["stage"] not in stages:
        die(f"this is recorded in the {' or '.join(stages)} stage; the session is in {st['stage']} (`researchrsi next`)")


def cmd_init(a):
    d = find_session(a.session) if a.session else SD.path(os.getcwd())
    if os.path.exists(os.path.join(d, "state.json")):
        die(f"{d} already holds a session")
    root = os.getcwd()
    slug = a.slug or os.path.basename((root if SD.is_name(os.path.basename(d)) else d).rstrip("/\\"))
    pack = load_pack(a.pack)
    sections = list(GENERIC_SECTIONS) + [h for h in (pack or {}).get("required_sections", []) if h not in GENERIC_SECTIONS]
    loop = {}
    for key, default, _ in PAPER_DEFAULTS:
        v = getattr(a, key)
        loop[key] = default if v is None else v
    for key, default, _ in TEAM_DEFAULTS:
        v = getattr(a, key, None)
        loop[key] = default if v is None else v
    if loop["mode"] not in MODES:
        die(f"--mode must be one of {', '.join(MODES)}")
    if loop["seed_order"] not in ("elo", "novelty"):
        die("--seed-order must be elo or novelty")
    if loop["debate_rounds"] < 1 or loop["elo_k"] <= 0 or loop["max_synthesis"] < 0:
        die("--debate-rounds and --elo-k must be positive, --max-synthesis at least 0")
    if loop["n_seed"] is None:
        # scientist mode adds one seed beyond what the rounds can run, so the debate ranks at least one idea out
        loop["n_seed"] = loop["n0"] + loop["max_rounds"] * loop["n_explore"] + (1 if loop["mode"] == "scientist" else 0)
    may_be_zero = ("max_ablation_refines", "max_meta_refines", "novelty_refs", "max_rounds", "n_evolved", "n_explore",
                   "n_ablation_plans")
    for key in DEFAULT_KEYS:
        if key != "paper_format" and loop[key] < (0 if key in may_be_zero else 1):
            die(f"--{key.replace('_', '-')} {loop[key]} is out of range")
    os.makedirs(d, exist_ok=True)
    cfg = {"schema": SCHEMA, "root": root, **loop,
           "sources": dict({k: s for k, _, s in PAPER_DEFAULTS}, **{k: s for k, _, s in TEAM_DEFAULTS}),
           "writer": getattr(a, "writer", None) or "auto",
           "paths": {"ideas": a.ideas or f"research/ideas/{slug}", "experiments_root": a.experiments_root,
                     "paper_root": a.paper_root, "code": a.code or "", "notebook": "research/notebook.md",
                     "writer_root": "writer"},
           "pack": ({"name": pack["name"], "dir": pack["dir"], "reviewer_personas": pack.get("reviewer_personas", [])}
                    if pack else None),
           "task_card": {"file": CARD, "required_sections": sections}}
    write_json(os.path.join(d, "config.json"), cfg)
    st = {"schema": SCHEMA, "slug": slug, "stage": "framing", "round": 0, "created": now(), "problem": a.problem,
          "seq": 0,
          "limitations": {"rounds": []},
          "baseline": {"experiments": None, "sota": None, "reproduced": False, "gates": []},
          "ideas": {}, "seed_order": [], "validations": {},
          "tournament": {"ratings": {}, "rounds": [], "debates": []},
          "best": None, "best_history": [], "refines": [],
          "ablation": {"pass_seq": 0, "passes": 0, "plans": [], "labels": []},
          "draft_seq": 0,
          "review": {"paper": None, "paper_seq": 0, "papers": [], "scores": [], "recorded_seq": [],
                     "review_papers": [], "cycle": 1},
          "review_history": [],
          "meta": {"verdicts": []}, "audit": {}, "budget": {"used_h": 0.0, "ledgers": {}, "manual": 0.0},
          "log": []}
    card = (read(os.path.join(TEMPLATES, "task_card.md")).replace("@@SLUG@@", slug).replace("@@DATE@@", now()[:10])
            .replace("@@BUDGET@@", f"{loop['budget_h']:g}").replace(PROBLEM_PLACEHOLDER, a.problem))
    if pack:
        extra = os.path.join(pack["dir"], pack.get("task_card", "task_card.md"))
        if os.path.isfile(extra):
            card = card.rstrip("\n") + "\n\n" + read(extra).strip() + "\n"
    write(os.path.join(d, CARD), card)
    write(os.path.join(d, "log.md"), f"# Log: {slug}\n\n")
    log(d, st, "initialized" + (f" with pack {pack['name']}" if pack else "") + f" (mode {loop['mode']})")
    save(d, st)
    print(f"initialized {d} (project root {root})\n  fill {CARD}, then `researchrsi check` and `researchrsi advance`")


def cmd_status(a):
    d, st, cfg = load(a.session)
    print(f"{st['slug']}: stage {st['stage']} ({step_of(st, cfg)}), mode {mode(cfg)}, round {st['round']}/{cfg['max_rounds']}, "
          f"compute h {st['budget']['used_h']:.1f}/{cfg['budget_h']}")
    R = st["limitations"]["rounds"]
    if R:
        last = R[-1]
        print(f"limitations: {len(R)} round(s), {last['count']} limitations, "
              f"verifier {(last.get('verify') or {}).get('verdict', '-')}")
    b = st["baseline"]
    print(f"baseline: {b['experiments'] or '-'} {'reproduced' if b['reproduced'] else 'not reproduced'}; "
          f"SOTA {b.get('sota') or '-'}")
    rating = ((st.get("tournament") or {}).get("ratings")) or {}
    if st["ideas"]:
        print("ideas:")
        rank = {i: k for k, i in enumerate(st["seed_order"] or seeds_ranked(st))}
        for i, x in sorted(st["ideas"].items(), key=lambda kv: (kv[1]["round"] is None, kv[1]["round"] or 0,
                                                                 rank.get(kv[0], 99), kv[1]["seq"])):
            tag = "dropped " if x.get("dropped") else ""
            rnd = "-" if x["round"] is None else x["round"]
            nov = "-" if x.get("novelty_score") is None else f"{x['novelty_score']:g}"
            eng = x["engineer_attempts"]
            elo = f"  elo {rating[i]:.0f}" if i in rating else ""
            print(f"  {i:<6} {x['source']:<9} round {rnd}  nov {nov}{elo}  subset {x.get('label_subset') or '-':<9} "
                  f"full {x.get('label_full') or '-':<9} eng {eng['subset']}/{eng['full']}  {tag}{x.get('reason', '')[:60]}")
            if x.get("hypotheses"):
                from . import hyp as H
                print(f"         hypotheses: {H.summary(x)}")
    t = st.get("tournament") or {}
    if t.get("debates"):
        print(f"tournament: {len(t.get('rounds') or [])} round(s), {len(t['debates'])} debate(s); "
              f"seed order {'Elo' if st.get('seed_rank') == 'elo' else 'novelty'}")
    from . import notebook as NB
    notes = NB.read_notes(d)
    if notes:
        print(f"notebook: {len(notes)} note(s) in {cfg['paths'].get('notebook') or NB.DEFAULT_MD}")
    print(f"successes: {len(successes(st))}/{cfg['target_successes']}")
    if st["best"]:
        bb = st["best"]
        print(f"best: {bb['idea']} v{bb['version']} ({bb['experiments']}, commit {bb.get('commit') or '?'})")
    if st["refines"]:
        print("refinements: " + ", ".join(f"{r['stage']} {r['outcome']}" for r in st["refines"]))
    ab = st["ablation"]
    if ab["labels"]:
        print(f"ablation: labels {[x['label'] for x in ab['labels']]}, plans {[x['file'] for x in ab['plans']]}")
    r = st["review"]
    if r["paper"]:
        print(f"paper: {r['paper']}")
    if r["scores"]:
        print(f"review: {r['scores']} (threshold {cfg['review_threshold']}, at most {cfg['max_review_rounds']} rounds)")
    if st["meta"]["verdicts"]:
        print(f"meta: {[v['verdict'] for v in st['meta']['verdicts']]}")
    if st["audit"]:
        print("audit: " + ", ".join(f"{k} {v['status']}" for k, v in st["audit"].items()))
    return 0


def cmd_check(a):
    d, st, cfg = load(a.session)
    P, G, W = problems_for(d, st, cfg)
    for x in P:
        print(f"problem  {x['text']}")
    for x in W:
        print(f"warning  {x['text']}")
    for x in G:
        print(f"gate     {x['text']}")
    print(f"stage {st['stage']}: {len(P)} problem(s), {len(W)} warning(s), {len(G)} gate item(s) open")
    return 1 if P else 0


def cmd_next(a):
    d, st, cfg = load(a.session)
    n = next_data(d, st, cfg)
    print(json.dumps(n, indent=2, ensure_ascii=False) if a.json else render_next(n))
    return 0


def enter_draft(st):
    """A new draft starts a new review cycle; the previous cycle's reviews are kept in review_history."""
    r = st["review"]
    if r["scores"]:
        st["review_history"].append({"cycle": r["cycle"], "scores": r["scores"], "review_papers": r["review_papers"],
                                     "recorded_seq": r["recorded_seq"]})
        r.update(scores=[], recorded_seq=[], review_papers=[], cycle=r["cycle"] + 1)
    st["draft_seq"] = tick(st)


def enter_ablate(st):
    st["ablation"]["pass_seq"] = tick(st)
    st["ablation"]["passes"] += 1


def cmd_advance(a):
    d, st, cfg = load(a.session)
    if st["stage"] not in S.TERMINAL and S.until_reached(st["stage"]):
        print(f"this run ends at stage {S.until_stage()} (researchrsi run --until); not advancing from {st['stage']}. "
              "Stop here.")
        return 0
    from . import notebook as NB
    open_q = [] if st["stage"] in S.TERMINAL else NB.open_protocol(d)
    if open_q:
        die("protocol question(s) " + ", ".join(f"[{q['seq']}]" for q in open_q) + " wait for a person "
            "(`researchrsi note list --kind protocol`); the loop does not advance until each is answered")
    P, G, W = problems_for(d, st, cfg)
    if P:
        print("problems:\n  " + "\n  ".join(x["text"] for x in P))
        return 1
    s = st["stage"]
    if s in S.TERMINAL:
        print(f"nothing to advance from {s}")
        return 0
    if G:
        print("gate:\n  " + "\n  ".join(x["text"] for x in G))
        return 1
    nxt = None
    if s == "framing":
        nxt = "limitations"
    elif s == "limitations":
        if limitations_status(st, cfg) == "exhausted":
            log(d, st, f"limitation verifier not satisfied after {cfg['max_limitation_rounds']} rounds; the set stands")
        nxt = "seeds"
    elif s == "seeds":
        st["seed_order"] = seeds_ranked(st)
        log(d, st, "seeds sorted by novelty: " + ", ".join(
            f"{i} ({st['ideas'][i]['novelty_score']:g})" for i in st["seed_order"]))
        if team(cfg):
            D.ensure_ratings(st, cfg)
            nxt = "debate"
        else:
            nxt = "baseline"
    elif s == "debate":
        why = D.status(st, cfg)
        if cfg.get("seed_order", "elo") == "elo":
            st["seed_rank"] = "elo"
        st["seed_order"] = seeds_ranked(st)
        r = D.tour(st)["ratings"]
        log(d, st, ("debate skipped (fewer than two ideas); " if why == "skip" else "")
            + f"seed pool ranked by {'Elo' if st.get('seed_rank') == 'elo' else 'novelty'}: "
            + ", ".join(f"{i} ({r.get(i, 0):.0f})" for i in st["seed_order"]))
        nxt = "baseline"
    elif s == "baseline":
        st["round"] = 0
        top = unevaluated_seeds(st)[:cfg["n0"]]
        schedule(st, top, 0)
        log(d, st, f"round 0: the top {cfg['n0']} seeds by novelty: {', '.join(top)}")
        nxt = "evaluate"
    elif s == "evaluate":
        n = len(successes(st))
        if n >= cfg["target_successes"]:
            left = [i for i, _ in pending(st)]
            log(d, st, f"{n} successful ideas reach S = {cfg['target_successes']}; refinement ends"
                + (f" ({', '.join(left)} left unfinished)" if left else ""))
            nxt = "select"
        elif st["round"] >= cfg["max_rounds"]:
            nxt = "select" if n else "stopped"
            log(d, st, f"round K = {cfg['max_rounds']} reached with {n} successful idea(s)"
                + ("" if n else ": ScientistTwo terminates the entire process (Sec. 3.3)"))
        else:
            nxt = "refine"
    elif s == "refine":
        st["round"] += 1
        seeds = unevaluated_seeds(st)[:cfg["n_explore"]]
        schedule(st, seeds, st["round"])
        evolved = [i for i in round_ideas(st, st["round"]) if st["ideas"][i]["source"] == "evolved"]
        log(d, st, f"round {st['round']}: evolved {', '.join(evolved) or '-'}; seeds {', '.join(seeds) or '-'}")
        nxt = "evaluate"
    elif s == "select":
        enter_ablate(st)
        nxt = "ablate"
    elif s == "ablate":
        _, why = ablate_status(st, cfg)
        log(d, st, f"ablation finished ({why}); best {st['best']['idea']} v{st['best']['version']}")
        enter_draft(st)
        nxt = "draft"
    elif s == "draft":
        nxt = "review"
    elif s == "review":
        status, n = review_status(st, cfg)
        if status == "exhausted":
            log(d, st, f"review rounds exhausted (N_peer = {cfg['max_review_rounds']}) at rating "
                       f"{st['review']['scores'][-1]}; the current paper goes to the meta-review")
        nxt = "meta"
    elif s == "meta":
        m = meta_status(st, cfg)
        if m == "accept":
            nxt = "audit"
        elif m == "kept":
            log(d, st, "meta-review refinement kept (strictly superior): ablation, drafting and review run again")
            enter_ablate(st)
            nxt = "ablate"
        elif m == "discarded":
            log(d, st, "meta-review refinement discarded: the previous paper and code stand (P+ <- P_new, C+ <- C_best)")
            nxt = "audit"
        else:
            log(d, st, f"meta-review Refine with no refinement left (N_meta = {cfg['max_meta_refines']}); the current "
                       "outputs stand")
            nxt = "audit"
    elif s == "audit":
        nxt = "done"
    log(d, st, f"advance {s} -> {nxt}")
    st["stage"] = nxt
    save(d, st)
    print(f"{s} -> {nxt}")
    return 0


def read_csv_rows(cfg, path):
    p = resolve(cfg, path)
    if not os.path.isfile(p):
        die(f"evidence not found: {path}")
    with open(p, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def limitation_set(cfg, path, rnd, prev):
    """(size of the set after round rnd, limitations added in round rnd). Two forms: the evidence.csv of
    `researchrsi ideas limitations add` (rows carry the round that added them) or a JSON {"limitations": [...]}."""
    if path.lower().endswith(".csv"):
        rows = read_csv_rows(cfg, path)
        rounds = [(r.get("round") or "").strip() for r in rows]
        added = sum(1 for x in rounds if x == str(rnd))
        return sum(1 for x in rounds if x.isdigit() and int(x) <= rnd), added
    rec = evidence_json(cfg, path, "limitations")
    lims = rec.get("limitations")
    if not isinstance(lims, list) or not lims:
        die(f"{path}: 'limitations' must be a non-empty list")
    return len(lims), len(lims) - prev


def limitation_verdict(cfg, path, rnd):
    """(verdict, what is missing) for round rnd. Two forms: the limitations.csv of `researchrsi ideas limitations verify`
    (round, sufficient yes|no, reason, missing) or a JSON {"round", "verdict", "feedback"}."""
    if path.lower().endswith(".csv"):
        rows = [r for r in read_csv_rows(cfg, path) if (r.get("round") or "").strip() == str(rnd)]
        if not rows:
            die(f"{path} has no verdict for round {rnd}")
        r = rows[-1]
        suff = (r.get("sufficient") or "").strip().lower()
        if suff not in ("yes", "no") or not (r.get("reason") or "").strip():
            die(f"{path} round {rnd}: 'sufficient' must be yes or no, with the verifier's reason")
        return ("sufficient" if suff == "yes" else "insufficient"), (r.get("missing") or "").strip()
    rec = evidence_json(cfg, path, "limitations verify")
    if rec.get("round") != rnd:
        die(f"{path} must name \"round\": {rnd}")
    if rec.get("verdict") not in LIMITATION_VERDICTS:
        die(f"{path}: \"verdict\" must be one of {', '.join(LIMITATION_VERDICTS)}")
    fb = rec.get("feedback")
    return rec["verdict"], (", ".join(map(str, fb)) if isinstance(fb, list) else (fb or "")).strip()


def cmd_limitations(a):
    d, st, cfg = load(a.session)
    need_stage(st, "limitations")
    R = st["limitations"]["rounds"]
    status = limitations_status(st, cfg)
    if a.action == "extract":
        if status != "extract":
            die({"verify": f"round {len(R)} needs the verifier's verdict first",
                 "done": "the verifier found the set sufficient; `researchrsi advance`",
                 "exhausted": f"max_limitation_rounds ({cfg['max_limitation_rounds']}) reached; `researchrsi advance`"}[status])
        if not a.file:
            die("--file is required")
        n = len(R) + 1
        size, added = limitation_set(cfg, a.file, n, R[-1]["count"] if R else 0)
        if added <= 0:
            die(f"{a.file} adds no limitation in round {n}: the extractor "
                + ("adds the missing limitations to the set (Sec. 3.1)" if R else "extracts the limitations of G"))
        R.append({"round": n, "file": a.file, "count": size, "added": added, "verify": None, "seq": tick(st)})
        log(d, st, f"limitations round {n}: {added} added, {size} in the set ({a.file})")
    else:
        if status != "verify":
            die("no unverified limitation round" if R else "no limitation round to verify")
        if not a.evidence:
            die("--evidence <limitations.csv or verify.json> is required")
        verdict, missing = limitation_verdict(cfg, a.evidence, len(R))
        if a.verdict and a.verdict != verdict:
            die(f"{a.evidence} says {verdict}, not {a.verdict}")
        if verdict == "insufficient" and not missing:
            die(f"{a.evidence}: an insufficient verdict says what is missing (feedback, or the missing column)")
        R[-1]["verify"] = {"verdict": verdict, "missing": missing, "evidence": a.evidence, "seq": tick(st)}
        log(d, st, f"limitations round {len(R)} verified: {verdict}" + (f"; missing {missing}" if missing else ""))
    save(d, st)
    print("recorded")
    return 0


def cmd_baseline(a):
    d, st, cfg = load(a.session)
    need_stage(st, "baseline")
    e = resolve(cfg, a.experiments)
    if not os.path.isdir(e):
        die(f"not a folder: {e}")
    if a.sota:
        rec = evidence_json(cfg, a.sota, "the SOTA result")
        if not any(_number(v) for v in rec.values()):
            die(f"{a.sota}: no number; write {{\"<metric>\": value, \"source\": \"<where in G>\"}}")
    ok, details = gates_state(e)
    st["baseline"].update({"experiments": a.experiments, "sota": a.sota or st["baseline"].get("sota"),
                           "reproduced": ok, "gates": details})
    log(d, st, f"baseline experiments {a.experiments}; SOTA {a.sota}; gates {'; '.join(details)}")
    save(d, st)
    print(f"baseline recorded; gates: {'; '.join(details)} -> {'all passed or overridden' if ok else 'NOT passed (researchrsi exp gate)'}")
    return 0


def cmd_validate(a):
    """The validation filter of Sec. 4.2: right after an experiment, a coding agent checks the solution against the
    task rules; a rule-violating solution is discarded."""
    d, st, cfg = load(a.session)
    e = resolve(cfg, a.experiments)
    if not os.path.isdir(e):
        die(f"experiments folder not found: {e}")
    rec = evidence_json(cfg, a.evidence, "validate")
    if not isinstance(rec.get("experiments"), str) or real(cfg, rec["experiments"]) != real(cfg, a.experiments):
        die(f"{a.evidence} does not name the experiments folder {a.experiments} (\"experiments\": \"{a.experiments}\")")
    if rec.get("status") != a.status:
        die(f"{a.evidence} records status {rec.get('status')}, not {a.status}")
    if a.status == "pass" and not nonempty(rec.get("checks")):
        die(f"{a.evidence}: a pass lists the rules it checked in \"checks\"")
    if a.status == "fail" and not nonempty(rec.get("violations")):
        die(f"{a.evidence}: a fail names the violated rules in \"violations\"")
    st["validations"][real(cfg, a.experiments)] = {"experiments": a.experiments, "status": a.status,
                                                   "evidence": a.evidence, "seq": tick(st)}
    log(d, st, f"validation filter {a.experiments}: {a.status} ({a.evidence})")
    save(d, st)
    print(f"validation {a.status}" + ("; the solution is discarded (label Bad)" if a.status == "fail" else ""))
    return 0


def cmd_idea(a):
    d, st, cfg = load(a.session)
    if a.novelty_score is not None:
        die("a typed --novelty-score is refused: the score is read from --novelty <novelty.json>, which the "
            "novelty-checker's `researchrsi novelty report` writes")
    if a.action == "add":
        return idea_add(a, d, st, cfg)
    x = st["ideas"].get(a.id)
    if not x:
        die(f"unknown idea {a.id}")
    if a.action == "drop":
        if not a.reason:
            die("--reason is required")
        if st["best"] and st["best"]["idea"] == a.id:
            die(f"{a.id} is the current best; it cannot be dropped")
        x["dropped"] = {"reason": a.reason, "when": now(), "seq": tick(st)}
        log(d, st, f"idea {a.id} dropped: {a.reason}")
        save(d, st)
        print(f"{a.id} dropped (its trace is kept)")
        return 0
    return idea_label(a, d, st, cfg, x)


def idea_add(a, d, st, cfg):
    if a.id in st["ideas"]:
        die(f"{a.id} already registered")
    if not a.card:
        die("--card is required")
    if not os.path.exists(resolve(cfg, a.card)):
        die(f"card not found: {a.card}")
    nov = None
    syn = None
    hyps = None
    if team(cfg):
        from . import hyp as H
        hyps, bad = H.from_card(resolve(cfg, a.card))
        if bad:
            die(f"{a.card}: " + "; ".join(bad) + " (scientist mode: every card states its hypotheses before any code "
                "runs; `researchrsi ideas card-template` shows the section)")
    elif a.source == "synthesis":
        die("synthesis ideas come from the debate, which runs in scientist mode only")
    if a.source == "synthesis":
        need_stage(st, "debate")
        syn = D.synthesis_parent(st, cfg, a.debate, a.id)
        traces = None
        nov = read_novelty(cfg, a.novelty, a.id) if a.novelty else card_novelty(cfg, a.card, a.id)
        if not nov:
            die(f"{a.id} has no novelty score: run the novelty check first (--novelty <novelty.json>)")
        rnd = None
    elif a.source == "evolved":
        need_stage(st, "refine")
        rnd = st["round"] + 1
        n = [i for i, x in live_ideas(st).items() if x["source"] == "evolved" and x["round"] == rnd]
        if len(n) >= cfg["n_evolved"]:
            die(f"round {rnd} already has {len(n)} evolved idea(s) (N_k = {cfg['n_evolved']})")
        traces = check_traces(cfg, st, a.card, a.id)
        nov = read_novelty(cfg, a.novelty, a.id) if a.novelty else card_novelty(cfg, a.card, a.id)
    else:
        need_stage(st, "seeds")
        traces = None
        nov = read_novelty(cfg, a.novelty, a.id) if a.novelty else card_novelty(cfg, a.card, a.id)
        if not nov:
            die(f"{a.id} has no novelty score: run the novelty check (`researchrsi novelty report` writes novelty.json, `researchrsi novelty "
                "apply` writes novelty_score into the card) or pass --novelty <novelty.json>")
        has_initial = any(x["source"] == "initial" for x in live_ideas(st).values())
        if a.source == "initial" and has_initial:
            die("the initial idea h0 is already registered")
        if a.source == "seed" and not has_initial:
            die("register the initial idea h0 first (--source initial; Sec. 3.1)")
        if seed_count(st) >= cfg["n_seed"]:
            die(f"the seed pool already has n_seed = {cfg['n_seed']} ideas")
        rnd = None
    st["ideas"][a.id] = {"card": a.card, "source": a.source, "round": rnd,
                         "novelty_score": nov["score"] if nov else None, "novelty": nov, "evolved_from": traces,
                         "labels": {"subset": [], "full": []}, "label_subset": None, "label_full": None,
                         "engineer_attempts": {"subset": 0, "full": 0}, "reason": "", "added": now(), "seq": tick(st)}
    if hyps is not None:
        from . import hyp as H
        st["ideas"][a.id]["hypotheses"] = H.ledger(hyps)
    if syn is not None:
        st["ideas"][a.id]["synthesized_from"] = {"debate": syn["id"], "ideas": [syn["a"], syn["b"]]}
        D.admit_synthesis(st, syn, a.id)
    elif st["stage"] == "debate" and a.source in POOL_SOURCES:
        D.ensure_ratings(st, cfg)
    if rnd is not None:
        st["ideas"][a.id]["scheduled_seq"] = st["ideas"][a.id]["seq"]
    log(d, st, f"idea {a.id} added ({a.source}" + (f", round {rnd}" if rnd is not None else "")
        + (f", novelty {nov['score']:g} from {nov['file']}" if nov else "")
        + (f", {len(hyps)} hypotheses" if hyps else "")
        + (f", from debate {syn['id']}" if syn else "") + ")")
    save(d, st)
    print(f"{a.id} registered" + (f" for round {rnd}" if rnd is not None else " in the seed pool")
          + (f" (novelty score {nov['score']:g})" if nov else ""))
    return 0


def idea_label(a, d, st, cfg, x):
    need_stage(st, "evaluate")
    if x.get("dropped"):
        die(f"{a.id} was dropped")
    if x["round"] != st["round"]:
        die(f"{a.id} is not in round {st['round']}")
    want = dict(pending(st)).get(a.id)
    if want is None:
        die(f"{a.id} has no label pending")
    if a.phase != want:
        die(f"{a.id} needs a {want} label next")
    if a.label not in LABELS:
        die(f"label must be one of {', '.join(LABELS)}")
    if not a.experiments:
        die("a label needs --experiments, the folder whose results the critic read")
    if not os.path.isdir(resolve(cfg, a.experiments)):
        die(f"experiments folder not found: {a.experiments}")
    val = validation(st, cfg, a.experiments)
    if not val:
        die(f"run the validation filter on {a.experiments} first: "
            + gs(d, cfg, f"validate --experiments {a.experiments} --status pass|fail --evidence <validation.json>"))
    hist = x["labels"][a.phase]
    used = {real(cfg, h["experiments"]) for ph in PHASES for h in x["labels"][ph]}
    if real(cfg, a.experiments) in used and (not hist or hist[-1]["label"] == "Engineer"):
        die(f"{a.experiments} was already labelled for {a.id}: "
            + ("the engineer's refined run goes to a new folder" if hist else "the full-set run goes to its own folder"))
    label, reason, comp = a.label, a.reason, None
    if team(cfg) and val["status"] != "fail":
        from . import hyp as H
        left = H.stale(x)
        if left:
            die(f"{a.id}: hypotheses {', '.join(left)} have no status recorded since the previous label: the analyst "
                "marks each supported, refuted or open with its evidence first ("
                + gs(d, cfg, f"hyp set {a.id} --file {a.experiments}/analysis/hypotheses.json") + ")")
    if val["status"] == "fail" and label != "Bad":
        die(f"the validation filter found a rule violation in {a.experiments} ({val['evidence']}): the solution is "
            "discarded, label Bad")
    if label == "Good":
        e = resolve(cfg, a.experiments)
        if not has_verdicts(e):
            die(f"Good needs analysis verdicts in {a.experiments}/analysis/verdicts.json (researchrsi stats verdicts)")
        vs = verdict_summary(e)
        if not vs["supports"]:
            die(f"Good refused: no claim in {a.experiments} has verdict 'supports' ({vs['claims']} claims). "
                "Label Bad or Engineer.")
        if not a.evidence:
            die("Good needs --evidence <compare.json> from researchrsi stats compare: "
                + ("the idea's subset runs against the reproduced baseline E_base" if a.phase == "subset"
                   else "the idea's full-set runs against the original SOTA result"))
        comp = read_compare(cfg, a.evidence)
        if a.phase == "subset":
            check_compare_runs(cfg, comp, a.evidence, [st["baseline"]["experiments"]], a.experiments,
                               "the reproduced baseline")
        else:
            # Sec. 3.2: the full-set critic asks "Is it better than the original SOTA result?". With the test split
            # sealed, the comparable reference is the unmodified baseline run on the full set, as a baseline arm in
            # the idea's full-set folder (the baseline stage ran the subset only). When sota.json states the same
            # metric for the same split, the candidate must also beat that reported number.
            refs = [r for r in (st["baseline"].get("sota"), a.experiments) if r]
            check_compare_runs(cfg, comp, a.evidence, refs, a.experiments,
                               "the original SOTA result or a baseline arm run on the full set in the idea's folder")
            if set(map(str, comp["baseline_runs"])) & set(map(str, comp["candidate_runs"])):
                die(f"{a.evidence}: the same run is on both sides of the comparison")
            beat_reported_sota(cfg, st, comp, a.evidence)
        if comp["gain"] <= 0:
            die(f"Good refused: the compared gain {comp['gain']} is not positive ({S.QUESTIONS[a.phase]})")
    if label == "Engineer":
        x["engineer_attempts"][a.phase] += 1
        if x["engineer_attempts"][a.phase] > cfg["engineer_budget"]:
            label = "Bad"
            reason = f"engineering budget exhausted (N_eng = {cfg['engineer_budget']}); " + reason
    hist.append({"label": label, "critic": a.label, "reason": reason, "experiments": a.experiments,
                 "evidence": a.evidence, "gain": comp["gain"] if comp else None, "when": now(), "seq": tick(st)})
    x["label_subset" if a.phase == "subset" else "label_full"] = label
    x["reason"] = reason
    log(d, st, f"idea {a.id} {a.phase} -> {label}: {reason}")
    save(d, st)
    print(f"{a.id} {a.phase} = {label}" + (" (budget exhausted)" if label != a.label else ""))
    return 0


def cmd_select(a):
    d, st, cfg = load(a.session)
    need_stage(st, "select")
    if a.id not in successes(st):
        die(f"{a.id} is not a full-set Good idea; the selector chooses among {', '.join(successes(st)) or 'none'}")
    if not a.evidence:
        die("select needs --evidence <selection.json> from the selector")
    rec = evidence_json(cfg, a.evidence, "select")
    if rec.get("best") != a.id:
        die(f"{a.evidence} selects {rec.get('best')}, not {a.id}")
    cands = rec.get("candidates")
    missing = sorted(set(successes(st)) - set(cands if isinstance(cands, list) else []))
    if missing:
        die(f"{a.evidence} must compare every full-set Good idea in \"candidates\"; missing {', '.join(missing)}")
    x = st["ideas"][a.id]
    exp = x["labels"]["full"][-1]["experiments"]
    st["best"] = {"idea": a.id, "version": 0, "experiments": exp, "card": x["card"], "commit": a.commit,
                  "evidence": a.evidence, "gain_over_previous": None, "ci": None, "metric": None,
                  "source": "select", "when": now(), "seq": tick(st)}
    log(d, st, f"selector: best <- {a.id} ({exp}, commit {a.commit}) from {a.evidence}")
    save(d, st)
    print(f"best is now {a.id} ({exp})")
    return 0


def cmd_ablation(a):
    d, st, cfg = load(a.session)
    need_stage(st, "ablate")
    ab = st["ablation"]
    status, _ = ablate_status(st, cfg)
    if a.action == "plan":
        if status not in ("plan", "label"):
            die("the current ablation pass is past planning (" + status + "): " + gs(d, cfg, "next"))
        if not a.file:
            die("--file is required")
        rec = evidence_json(cfg, a.file, "ablation plan")
        plans = rec.get("plans")
        if not isinstance(plans, list) or not plans:
            die(f"{a.file}: 'plans' must be a non-empty list (N_p ablation plans)")
        ab["plans"].append({"file": a.file, "count": len(plans), "best_version": st["best"]["version"],
                            "when": now(), "seq": tick(st)})
        log(d, st, f"ablation plans {a.file} ({len(plans)} plans) for best v{st['best']['version']}")
    else:
        if status != "label":
            die({"plan": "record the ablation plans for the current best first (researchrsi ablation plan)",
                 "refine": "a refinement is pending: researchrsi refine",
                 "done": "the ablation pass is finished: researchrsi advance"}[status])
        if a.label not in ABLATION_LABELS:
            die("label must be Good or Refine")
        if not a.experiments:
            die("an ablation label needs --experiments (the folder with the ablation results)")
        if not has_verdicts(resolve(cfg, a.experiments)):
            die("the ablation experiments need analysis verdicts (researchrsi stats verdicts)")
        ab["labels"].append({"label": a.label, "reason": a.reason, "experiments": a.experiments,
                             "best_version": st["best"]["version"], "when": now(), "seq": tick(st)})
        log(d, st, f"ablation critic -> {a.label}: {a.reason}")
        if a.label == "Refine" and ablate_status(st, cfg)[0] == "done":
            log(d, st, f"ablation refinements exhausted (N_abl = {cfg['max_ablation_refines']}); the best stands")
    save(d, st)
    print("recorded")
    return 0


def cmd_refine(a):
    """Result Comparison (Sec. 3.4, 3.6): h_new replaces the best only if its results are strictly superior. The
    outcome is computed from compare.json; it is never typed."""
    d, st, cfg = load(a.session)
    if a.gain is not None:
        die("a typed --gain is refused: the gain is read from --evidence <compare.json>, which the comparison "
            "script writes (researchrsi stats compare)")
    if a.outcome is not None:
        die("a typed --outcome is refused: kept or discarded follows from the compared gain in --evidence")
    need_stage(st, "ablate", "meta")
    where = refine_pending(st, cfg)
    if not where:
        die("no refinement is pending: an ablation Refine with refinements left, or a meta-review Refine")
    if not os.path.isdir(resolve(cfg, a.experiments)):
        die(f"experiments folder not found: {a.experiments}")
    if not a.card or not os.path.exists(resolve(cfg, a.card)):
        die("--card must name the refined idea h_new's card")
    val = validation(st, cfg, a.experiments)
    if not val:
        die(f"run the validation filter on {a.experiments} first: "
            + gs(d, cfg, f"validate --experiments {a.experiments} --status pass|fail --evidence <validation.json>"))
    best = st["best"]
    comp = None
    if val["status"] == "fail":
        outcome = "discarded"
        why = f"the validation filter found a rule violation ({val['evidence']})"
    else:
        if not a.evidence:
            die("Result Comparison needs --evidence <compare.json> from researchrsi stats compare: h_new's runs against the "
                f"current best's runs in {best['experiments']}")
        comp = read_compare(cfg, a.evidence)
        check_compare_runs(cfg, comp, a.evidence, [best["experiments"]], a.experiments, "the current best")
        outcome = "kept" if comp["gain"] > 0 else "discarded"
        why = f"compared gain {comp['gain']:.6g} on {comp['metric']}" + ("" if outcome == "kept" else ", not strictly superior")
    rec = {"stage": where, "experiments": a.experiments, "card": a.card, "commit": a.commit, "evidence": a.evidence,
           "gain": comp["gain"] if comp else None, "ci": comp["ci"] if comp else None,
           "metric": comp["metric"] if comp else None, "outcome": outcome, "reason": a.reason, "why": why,
           "when": now(), "seq": tick(st)}
    st["refines"].append(rec)
    if outcome == "kept":
        st["best_history"].append(best)
        st["best"] = dict(best, version=best["version"] + 1, experiments=a.experiments, card=a.card, commit=a.commit,
                          evidence=a.evidence, gain_over_previous=comp["gain"], ci=comp["ci"], metric=comp["metric"],
                          source=where, when=now(), seq=rec["seq"])
    log(d, st, f"result comparison ({where}): h_new {a.experiments} {outcome}: {why}")
    save(d, st)
    print(f"{outcome}: {why}" + (f"; best is now v{st['best']['version']}" if outcome == "kept" else
                                 "; the previous best stands"))
    return 0


def cmd_paper(a):
    d, st, cfg = load(a.session)
    need_stage(st, "draft", "review", "audit")
    p = resolve(cfg, a.paper_dir)
    try:
        meta = read_json(os.path.join(p, "paper.json"))
    except ValueError:
        meta = None
    if not isinstance(meta, dict):
        die(f"{p} has no readable paper.json")
    if meta.get("format") != cfg["paper_format"]:
        die(f"{a.paper_dir}/paper.json: \"format\" is {meta.get('format')!r}, not {cfg['paper_format']!r} (A.2)")
    pdf = os.path.join(p, f"{meta.get('name')}.pdf")
    if not os.path.exists(pdf):
        die(f"no built PDF at {pdf}")
    from . import writer as WR
    if WR.is_scientistcrew_paper(meta):
        # ScientistCrew's figure critic and page inspector judged this paper; PaperAnchor rechecks its numbers here
        sc_problems = WR.gate_problems(p, cfg, d)
        if sc_problems:
            die(f"{a.paper_dir}: the ScientistCrew paper does not pass its checks:\n  " + "\n  ".join(sc_problems))
    else:
        from . import figteam    # scientist mode: every planned figure passed the visual critic (gs/figteam.py)
        fig_problems = figteam.gate_problems(p, cfg, cfg.get("root"))
        if fig_problems:
            die(f"{a.paper_dir}: the figure team is not done (`researchrsi fig gate --dir {a.paper_dir}`):\n  "
                + "\n  ".join(fig_problems))
    meta["review_threshold"] = cfg["review_threshold"]
    write_json(os.path.join(p, "paper.json"), meta)
    r = st["review"]
    r["paper"] = a.paper_dir
    r["paper_seq"] = tick(st)
    if a.paper_dir not in r["papers"]:
        r["papers"].append(a.paper_dir)
    log(d, st, f"paper registered: {a.paper_dir} ({pdf})")
    save(d, st)
    print(f"paper registered: {a.paper_dir}; review threshold {cfg['review_threshold']} written to its paper.json")
    return 0


def cmd_review(a):
    d, st, cfg = load(a.session)
    need_stage(st, "review")
    r = st["review"]
    if a.paper not in r["papers"]:
        die(f"{a.paper} is not a registered paper folder (`researchrsi paper register --dir`)")
    status, n = review_status(st, cfg)
    if status != "review":
        die({"done": "the rating met the threshold: researchrsi advance",
             "exhausted": f"N_peer = {cfg['max_review_rounds']} review rounds are used: researchrsi advance",
             "rebuttal": "finish the rebuttal plan of the last round first",
             "enhance": "register the enhanced paper first"}[status])
    if a.round != n:
        die(f"review round {a.round} is out of order; the next round to record is {n}")
    if a.paper != r["paper"]:
        die(f"round {n} reviews the current paper {r['paper']}, not {a.paper}")
    try:
        rec = read_json(os.path.join(resolve(cfg, a.paper), "reviews", f"round-{a.round}", "review.json"))
    except ValueError:
        rec = None
    if not isinstance(rec, dict) or not _number(rec.get("rating")):
        die(f"no checked review with a rating at {a.paper}/reviews/round-{a.round}/review.json")
    if not 1 <= rec["rating"] <= 10:
        die(f"rating {rec['rating']} is outside the ICLR scale 1 to 10")
    missing = [k for k in ("strengths", "weaknesses", "questions") if not isinstance(rec.get(k), list)]
    if missing:
        die(f"the review lists strengths, weaknesses and questions (Sec. 3.5); missing {', '.join(missing)}")
    r["scores"].append(rec["rating"])
    r["recorded_seq"].append(tick(st))
    r["review_papers"].append(a.paper)
    log(d, st, f"review round {a.round}: {rec['rating']}/10, {len(rec['weaknesses'])} weaknesses ({a.paper})")
    save(d, st)
    met = rec["rating"] >= cfg["review_threshold"]
    print(f"round {a.round}: rating {rec['rating']} (threshold {cfg['review_threshold']}): {'met' if met else 'not met'}")
    return 0


def cmd_meta(a):
    d, st, cfg = load(a.session)
    need_stage(st, "meta")
    if not a.evidence:
        die("meta needs --evidence <meta_review.json> with the verdict and the review rounds it read")
    if meta_status(st, cfg) != "verdict":
        die("the meta-review of the current paper is already recorded: researchrsi next")
    rec = evidence_json(cfg, a.evidence, "meta")
    verdict = a.verdict or rec.get("verdict")
    if verdict not in VERDICTS:
        die(f"verdict must be one of {', '.join(VERDICTS)}")
    if rec.get("verdict") not in (None, verdict):
        die(f"{a.evidence} says {rec.get('verdict')}, not {verdict}")
    rounds = rec.get("review_rounds")
    if not isinstance(rounds, list) or not rounds or not all(isinstance(x, int) and not isinstance(x, bool) for x in rounds):
        die(f"{a.evidence} must cite at least one review round in \"review_rounds\"")
    unknown = [x for x in rounds if not 1 <= x <= len(st["review"]["scores"])]
    if unknown:
        die(f"{a.evidence} cites review round(s) {unknown} that were never recorded")
    reason = a.reason or rec.get("reason", "")
    if verdict == "Refine" and not nonempty(rec.get("critique") or reason):
        die(f"{a.evidence}: a Refine carries the meta-critique r_meta in \"critique\"")
    st["meta"]["verdicts"].append({"verdict": verdict, "reason": reason, "evidence": a.evidence, "rounds": rounds,
                                   "when": now(), "seq": tick(st), "paper": st["review"]["paper"]})
    log(d, st, f"meta-review {verdict} (rounds {rounds}): {reason}")
    save(d, st)
    print("recorded")
    return 0


def cmd_audit(a):
    d, st, cfg = load(a.session)
    need_stage(st, "audit")
    if a.item not in AUDIT_ITEMS:
        die(f"item must be one of {', '.join(AUDIT_ITEMS)}")
    if a.status == "pass":
        rec = evidence_json(cfg, a.evidence, "audit pass")
        names = [rec["item"]] if isinstance(rec.get("item"), str) else rec.get("items")
        if not isinstance(names, list) or a.item not in names:
            die(f"{a.evidence} does not name the audit item '{a.item}' (expected \"item\": \"{a.item}\")")
        if isinstance(rec.get("status"), str) and rec["status"] != "pass":
            die(f"{a.evidence} records status {rec['status']}, not pass")
        if str(rec.get("tool", "")).startswith(("researchrsi integrity", "rsi integrity", "labcrew integrity", "gs integrity")):  # older names too
            p = resolve(cfg, a.evidence)
            rel = os.path.relpath(os.path.abspath(p), cfg.get("root") or os.getcwd())
            with open(p, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
            if (st.get("evidence_sha") or {}).get(rel) != digest:
                die(f"{a.evidence} is not the file `{rec['tool']}` wrote (it was edited afterwards, or written by "
                    "something else). Rerun the tool; an auditor's judgment goes into the checklist that "
                    f"`researchrsi integrity close {a.item}` reads, never into the status field")
            failed = [c.get("check") for c in rec.get("checks") or [] if isinstance(c, dict) and c.get("ok") is False]
            if failed:
                die(f"{a.evidence} has {len(failed)} failed check(s), so it cannot pass: {', '.join(failed[:5])}")
    elif not os.path.isfile(resolve(cfg, a.evidence)):
        die(f"evidence not found: {a.evidence}")
    st["audit"][a.item] = {"status": a.status, "evidence": a.evidence, "when": now(), "seq": tick(st)}
    log(d, st, f"audit {AUDIT_NAMES[a.item]}: {a.status} ({a.evidence})")
    save(d, st)
    print("recorded")
    return 0


def ledger_hours(path):
    total = 0.0
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            try:
                total += float(row.get("cost") or row.get("hours") or 0)
            except ValueError:
                pass
    return total


def cmd_budget(a):
    d, st, cfg = load(a.session)
    b = st["budget"]
    if a.from_ledger:
        led = os.path.join(resolve(cfg, a.from_ledger), "ledger.csv")
        if not os.path.exists(led):
            die(f"no ledger.csv in {a.from_ledger}")
        b.setdefault("ledgers", {})[a.from_ledger] = ledger_hours(led)
        b["used_h"] = sum(b["ledgers"].values()) + b.get("manual", 0.0)
        log(d, st, f"budget from {a.from_ledger}: {b['ledgers'][a.from_ledger]:.2f} h; total "
                   f"{b['used_h']:.1f}/{cfg['budget_h']}")
    else:
        if a.add_h < 0:
            die("--add-h must not be negative")
        b["manual"] = b.get("manual", 0.0) + a.add_h
        b["used_h"] = sum(b.get("ledgers", {}).values()) + b["manual"]
        log(d, st, f"budget +{a.add_h} h -> {b['used_h']:.1f}/{cfg['budget_h']}")
    save(d, st)
    if b["used_h"] > cfg["budget_h"]:
        print("warning  compute budget exceeded; no more runs may be launched")
    print(f"compute h {b['used_h']:.1f}/{cfg['budget_h']}")
    return 0


def cmd_log(a):
    d, st, cfg = load(a.session)
    log(d, st, a.text)
    save(d, st)
    return 0


def cmd_stop(a):
    d, st, cfg = load(a.session)
    log(d, st, f"stopped: {a.reason}")
    if st["stage"] not in S.TERMINAL:
        st["stopped_from"] = st["stage"]
    st["stage"] = "stopped"
    save(d, st)
    print("stopped")
    return 0


def stopped_from(st):
    """The stage a stopped session was in: recorded by `researchrsi stop`, else the stage of the last stop line."""
    if st.get("stopped_from"):
        return st["stopped_from"]
    for e in reversed(st.get("log", [])):
        if str(e.get("text", "")).startswith("stopped:") and e.get("stage") not in S.TERMINAL:
            return e.get("stage")
    return None


def cmd_resume(a):
    d, st, cfg = load(a.session)
    if st["stage"] != "stopped":
        die(f"the session is at {st['stage']}, not stopped")
    if not a.reason.strip():
        die("--reason is required: what changed since the stop")
    back = stopped_from(st)
    if back not in S.STAGES or back in S.TERMINAL:
        die("cannot tell which stage the session stopped in")
    st["stage"] = back
    st.pop("stopped_from", None)
    log(d, st, f"resumed at {back}: {a.reason.strip()}")
    save(d, st)
    print(f"resumed at {back}")
    return 0


# ---------------------------------------------------------------- parsers

def add_parsers(sub):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the working directory)")

    def add(name, fn, help_):
        p = sub.add_parser(name, parents=[common], help=help_)
        p.set_defaults(fn=fn)
        return p

    p = add("init", cmd_init, "start a session: config, task card, state and log")
    p.add_argument("--problem", required=True)
    p.add_argument("--pack", help="domain pack: a name under packs/ or a folder with a pack.json")
    p.add_argument("--slug")
    for key, default, source in PAPER_DEFAULTS:
        typ = str if isinstance(default, str) else (float if isinstance(default, float) else int)
        p.add_argument("--" + key.replace("_", "-"), dest=key, type=typ, default=None,
                       help=f"default {default if default is not None else 'N0 + K * N_e'}: {source}".replace("%", "%%"))
    p.add_argument("--mode", choices=MODES, default=None, help="scientist (default): the research team with the idea "
                   "debate, hypotheses and the lab notebook; scientisttwo: the faithful ScientistTwo loop")
    p.add_argument("--debate-rounds", dest="debate_rounds", type=int, default=None, help="default 3: Swiss rounds")
    p.add_argument("--seed-order", dest="seed_order", choices=("elo", "novelty"), default=None,
                   help="default elo: run the seed pool in tournament order (scientist mode)")
    p.add_argument("--elo-k", dest="elo_k", type=float, default=None, help="default 32")
    p.add_argument("--elo-start", dest="elo_start", type=float, default=None, help="default 1200")
    p.add_argument("--max-synthesis", dest="max_synthesis", type=int, default=None, help="default 2")
    p.add_argument("--writer", choices=("auto", "scientistcrew", "builtin"), default=None,
                   help="who writes the paper: auto (default) is ScientistCrew when the scientistcrew command is on "
                        "PATH, else the built-in drafter")
    p.add_argument("--ideas")
    p.add_argument("--experiments-root", default="research/experiments")
    p.add_argument("--paper-root", default="paper")
    p.add_argument("--code")
    add("status", cmd_status, "the session in one screen")
    add("check", cmd_check, "problems and the open gate items; exit 1 on problems")
    p = add("next", cmd_next, "what to do now")
    p.add_argument("--json", action="store_true", help="machine-readable output (schema 1)")
    add("advance", cmd_advance, "move to the next stage when its gate holds")
    p = add("limitations", cmd_limitations, "record a limitation extraction round or the verifier's verdict")
    p.add_argument("action", choices=["extract", "verify"])
    p.add_argument("--file")
    p.add_argument("--verdict", choices=LIMITATION_VERDICTS)
    p.add_argument("--evidence")
    p = add("baseline", cmd_baseline, "record the baseline reproduction folder and the original SOTA result")
    p.add_argument("--experiments", required=True)
    p.add_argument("--sota", help="sota.json: the original SOTA result reported in G")
    p = add("validate", cmd_validate, "record the validation filter's check of an experiments folder")
    p.add_argument("--experiments", required=True)
    p.add_argument("--status", required=True, choices=["pass", "fail"])
    p.add_argument("--evidence", required=True)
    p = add("idea", cmd_idea, "add, label or drop an idea")
    p.add_argument("action", choices=["add", "label", "drop"])
    p.add_argument("id")
    p.add_argument("--card")
    p.add_argument("--source", choices=IDEA_SOURCES, default="seed")
    p.add_argument("--novelty", help="novelty.json from the novelty-checker")
    p.add_argument("--debate", help="synthesis ideas: the debate whose referee proposed it")
    p.add_argument("--novelty-score", help=argparse.SUPPRESS)
    p.add_argument("--phase", choices=PHASES, default="subset")
    p.add_argument("--label")
    p.add_argument("--reason", default="")
    p.add_argument("--experiments")
    p.add_argument("--evidence", help="compare.json written by researchrsi stats compare (required for Good)")
    p = add("select", cmd_select, "record the selector's best idea among the full-set Good ideas")
    p.add_argument("id")
    p.add_argument("--evidence")
    p.add_argument("--commit")
    p = add("ablation", cmd_ablation, "record ablation plans and the ablation critic's label")
    p.add_argument("action", choices=["plan", "label"])
    p.add_argument("--file")
    p.add_argument("--label")
    p.add_argument("--reason", default="")
    p.add_argument("--experiments")
    p = add("refine", cmd_refine, "Result Comparison: record h_new; kept only if strictly superior")
    p.add_argument("--experiments", required=True)
    p.add_argument("--evidence", help="compare.json written by researchrsi stats compare")
    p.add_argument("--card")
    p.add_argument("--commit")
    p.add_argument("--reason", default="")
    p.add_argument("--gain", help=argparse.SUPPRESS)
    p.add_argument("--outcome", help=argparse.SUPPRESS)
    p = add("paper", cmd_paper, "register a built paper folder")
    p.add_argument("action", choices=["register"])
    p.add_argument("--dir", dest="paper_dir", required=True)
    p = add("review", cmd_review, "record a review round of a registered paper")
    p.add_argument("action", choices=["record"])
    p.add_argument("--round", type=int, required=True)
    p.add_argument("--paper", required=True)
    p = add("meta", cmd_meta, "record the meta-review from meta_review.json")
    p.add_argument("--verdict", choices=VERDICTS)
    p.add_argument("--reason", default="")
    p.add_argument("--evidence")
    p = add("audit", cmd_audit, "record a CoE audit item with its evidence")
    p.add_argument("--item", required=True)
    p.add_argument("--status", required=True, choices=["pass", "fail"])
    p.add_argument("--evidence", required=True)
    p = add("budget", cmd_budget, "add compute hours, or read them from an experiment ledger")
    p.add_argument("--add-h", type=float, default=0.0)
    p.add_argument("--from-ledger")
    p = add("log", cmd_log, "append a line to the log")
    p.add_argument("text")
    p = add("stop", cmd_stop, "end the session with a reason")
    p.add_argument("--reason", required=True)
    p = add("resume", cmd_resume, "reopen a stopped session at the stage it stopped in, once the cause is fixed")
    p.add_argument("--reason", required=True)
