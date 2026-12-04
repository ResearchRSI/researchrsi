"""The figure team's records: the figure plan, the visual critic's verdicts, and the gate that `researchrsi paper register`
applies in scientist mode. Standard library only.

  researchrsi fig kit --dir <paper dir>                       figures/src, figures/critique, gs-tables.sty, a plan skeleton
  researchrsi fig style [--json]                              the house palette, fonts and sizes (gs/style)
  researchrsi fig plan check --dir <paper dir>                validate figures/plan.json
  researchrsi fig plot <script.py> [--python EXE]             run a figure script with gs.style importable
  researchrsi fig critique record --dir <paper dir> --fig <id> --file <critique.json>
  researchrsi fig critique status --dir <paper dir>           every planned figure: rounds, last verdict, stale or current
  researchrsi fig gate --dir <paper dir>                      what `researchrsi paper register` checks; exit 1 on problems

The plan (figures/plan.json) names every figure and table the paper shows, each with its one-sentence message:

  {"venue": "iclr2025", "figures": [
    {"id": "fig_teaser", "role": "teaser", "kind": "diagram", "owner": "diagrammer",
     "message": "...", "form": "...", "sources": [], "source_file": "figures/src/fig_teaser.tex",
     "output": "figures/fig_teaser.pdf", "placement": "figure*"}, ...]}

Roles: teaser, method, main_result, ablation, diagnostic, qualitative, other. A plan holds at least the teaser, the
method figure, the main result, the ablation, and a diagnostic or qualitative figure. Kinds and owners: diagram
(diagrammer, TikZ .tex), plot (plotter, .py), image (plotter, .py, may hold raster images), table (table-setter,
.py that writes tables/<id>.tex).

A critique (figures/critique/<id>.json, by the visual critic) scores a rendered figure from 1 to 5 on message,
legibility, layout, contrast, style and honesty, lists issues with a severity and a fix, and gives pass or fail. Pass needs
every score at least 4 and no major issue. `record` stores it with the SHA-256 of the figure it judged, so a figure
edited after its pass needs a new critique. A figure gets at most three rounds per plan entry; after a third fail
the planner changes the entry (its form or message), which starts the count again. The id `pages` is the critique
of the rendered paper pages (float placement, overflow, figures next to their text), judged against the paper PDF.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

from . import state as S

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.dirname(HERE)
FIG_TEMPLATES = os.path.join(PLUGIN_ROOT, "templates", "paper", "fig")

ROLES = ("teaser", "method", "main_result", "ablation", "diagnostic", "qualitative", "other")
REQUIRED_ROLES = ("teaser", "method", "main_result", "ablation")
ONE_OF_ROLES = ("diagnostic", "qualitative")
KINDS = {"diagram": ("diagrammer", ".tex", ".pdf"), "plot": ("plotter", ".py", ".pdf"),
         "image": ("plotter", ".py", ".pdf"), "table": ("table-setter", ".py", ".tex")}
SCORES = ("message", "legibility", "layout", "contrast", "style", "honesty")
PASS_SCORE = 4
MAX_ROUNDS = 3
PAGES = "pages"
ID_RE = re.compile(r"^(fig|tab)_[a-z0-9_]+$")
PLACEMENTS = ("figure", "figure*", "table", "table*", "wrapfigure")


# ---------------------------------------------------------------- helpers

def read_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def plan_path(paper):
    return os.path.join(paper, "figures", "plan.json")


def critique_dir(paper):
    return os.path.join(paper, "figures", "critique")


def record_path(paper):
    return os.path.join(critique_dir(paper), "record.jsonl")


def entry_digest(e):
    """Digest of the parts of a plan entry that define the figure; a change to them starts the rounds again."""
    key = {k: e.get(k) for k in ("id", "role", "kind", "message", "form")}
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:16]


def session_root(start=None):
    """The project root of the nearest session above `start` (or the working directory), or None."""
    d = S.find_session(None, start)
    if not os.path.isfile(os.path.join(d, "config.json")):
        return None
    try:
        cfg = read_json(os.path.join(d, "config.json"))
    except (OSError, ValueError):
        return os.path.dirname(d)
    return cfg.get("root") or os.path.dirname(d)


def resolve_source(paper, src, root=None):
    """A source file named in the plan: relative to the project root, the paper folder or the working directory."""
    if os.path.isabs(src):
        return src if os.path.exists(src) else None
    for base in (root, paper, os.getcwd()):
        if base and os.path.exists(os.path.join(base, src)):
            return os.path.join(base, src)
    return None


def figure_team_on(cfg):
    from .stages import figure_team_on as on
    return on(cfg)


# ---------------------------------------------------------------- plan

def check_plan(paper, root=None):
    """(plan or None, problems, warnings) for figures/plan.json of a paper folder."""
    P, W = [], []
    p = plan_path(paper)
    if not os.path.exists(p):
        return None, [f"no figure plan at {p} (the figure-planner writes it; `researchrsi fig kit` makes a skeleton)"], W
    try:
        plan = read_json(p)
    except ValueError as e:
        return None, [f"{p}: not valid JSON ({e})"], W
    figs = plan.get("figures") if isinstance(plan, dict) else None
    if not isinstance(figs, list) or not figs:
        return None, [f"{p}: \"figures\" must be a non-empty list"], W
    seen = set()
    roles = []
    for i, e in enumerate(figs):
        where = f"figures[{i}]"
        if not isinstance(e, dict):
            P.append(f"{where}: not an object")
            continue
        fid = e.get("id", "")
        where = fid or where
        if not ID_RE.match(str(fid)):
            P.append(f"{where}: id must look like fig_<name> or tab_<name> in lower case")
        if fid in seen:
            P.append(f"{where}: duplicate id")
        seen.add(fid)
        role, kind = e.get("role"), e.get("kind")
        if role not in ROLES:
            P.append(f"{where}: role {role!r} is not one of {', '.join(ROLES)}")
        roles.append(role)
        if kind not in KINDS:
            P.append(f"{where}: kind {kind!r} is not one of {', '.join(KINDS)}")
            continue
        owner, src_ext, out_ext = KINDS[kind]
        if e.get("owner") != owner:
            P.append(f"{where}: a {kind} is made by the {owner}, not {e.get('owner')!r}")
        if kind == "table" and not str(fid).startswith("tab_"):
            P.append(f"{where}: a table's id starts with tab_")
        if kind != "table" and not str(fid).startswith("fig_"):
            P.append(f"{where}: a figure's id starts with fig_")
        msg = str(e.get("message", "")).strip()
        if not msg:
            P.append(f"{where}: no message (the one sentence a reader should take away)")
        else:
            words = len(msg.split())
            sentences = len([s for s in re.split(r"(?<=[.!?])\s+", msg) if s.strip()])
            if words > 40:
                P.append(f"{where}: the message has {words} words; one sentence of at most 40")
            if sentences > 1:
                P.append(f"{where}: the message is {sentences} sentences; one")
        if not str(e.get("form", "")).strip():
            P.append(f"{where}: no form (e.g. grouped bars with sd and seed dots, method diagram, box plot)")
        srcs = e.get("sources", [])
        if not isinstance(srcs, list):
            P.append(f"{where}: sources must be a list of result files")
            srcs = []
        if kind in ("plot", "table", "image") and not srcs:
            P.append(f"{where}: a {kind} names the result files it reads (sources)")
        for s in srcs:
            if not resolve_source(paper, s, root):
                P.append(f"{where}: source {s} not found")
        sf, out = e.get("source_file", ""), e.get("output", "")
        if not str(sf).endswith(src_ext):
            P.append(f"{where}: source_file must be a {src_ext} file (got {sf!r})")
        if not str(out).endswith(out_ext):
            P.append(f"{where}: output must be a {out_ext} file (got {out!r})")
        if out and (os.path.isabs(out) or out.startswith("..")):
            P.append(f"{where}: output is a path inside the paper folder")
        if e.get("placement") and e["placement"] not in PLACEMENTS:
            W.append(f"{where}: placement {e['placement']!r} is unusual")
    for r in REQUIRED_ROLES:
        if r not in roles:
            P.append(f"the plan has no {r} figure")
    if not any(r in roles for r in ONE_OF_ROLES):
        P.append("the plan has no diagnostic or qualitative figure")
    return plan, P, W


def cmd_plan_check(a):
    plan, P, W = check_plan(a.paper_dir, session_root())
    for w in W:
        print(f"warning: {w}")
    for p in P:
        print(f"problem: {p}")
    if not P:
        print(f"plan ok: {len(plan['figures'])} item(s)")
    return 1 if P else 0


# ---------------------------------------------------------------- critiques

def validate_critique(c, fig):
    """Problems with a critique record."""
    P = []
    if not isinstance(c, dict):
        return ["the critique is not a JSON object"]
    if c.get("fig") != fig:
        P.append(f"\"fig\" is {c.get('fig')!r}, not {fig!r}")
    v = c.get("verdict")
    if v not in ("pass", "fail"):
        P.append("\"verdict\" must be pass or fail")
    scores = c.get("scores")
    if not isinstance(scores, dict):
        P.append("\"scores\" must map " + ", ".join(SCORES) + " to 1..5")
        scores = {}
    for k in SCORES:
        s = scores.get(k)
        if not isinstance(s, (int, float)) or isinstance(s, bool) or not 1 <= s <= 5:
            P.append(f"scores.{k} must be a number from 1 to 5")
    issues = c.get("issues", [])
    if not isinstance(issues, list):
        P.append("\"issues\" must be a list")
        issues = []
    for i, it in enumerate(issues):
        if not isinstance(it, dict) or it.get("severity") not in ("major", "minor") or not it.get("what"):
            P.append(f"issues[{i}] needs severity (major or minor) and what")
        elif not it.get("fix"):
            P.append(f"issues[{i}] needs a fix")
    if not c.get("png") and fig != PAGES:
        P.append("\"png\" names the rendered image the critic looked at")
    if v == "pass" and not P:
        low = [k for k in SCORES if scores.get(k, 0) < PASS_SCORE]
        major = [it for it in issues if it.get("severity") == "major"]
        if low:
            P.append(f"a pass needs every score >= {PASS_SCORE}; low: {', '.join(low)}")
        if major:
            P.append(f"a pass cannot carry a major issue ({len(major)} listed)")
    if v == "fail" and not issues:
        P.append("a fail lists the issues and their fixes")
    return P


def records(paper):
    p = record_path(paper)
    out = []
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    return out


def paper_pdf(paper):
    try:
        meta = read_json(os.path.join(paper, "paper.json"))
    except (OSError, ValueError):
        return None
    name = meta.get("name") if isinstance(meta, dict) else None
    return os.path.join(paper, f"{name}.pdf") if name else None


def target_of(paper, plan, fig):
    """(path the critique judges, plan entry or None)."""
    if fig == PAGES:
        return paper_pdf(paper), None
    for e in (plan or {}).get("figures", []):
        if e.get("id") == fig:
            return os.path.join(paper, e.get("output", "")), e
    return None, None


def cmd_critique_record(a):
    paper = a.paper_dir
    plan, P, _ = check_plan(paper, session_root())
    if P:
        S.die("the figure plan has problems; `researchrsi fig plan check --dir " + paper + "`:\n  " + "\n  ".join(P))
    target, entry = target_of(paper, plan, a.fig)
    if a.fig != PAGES and entry is None:
        S.die(f"{a.fig} is not in figures/plan.json")
    if not target or not os.path.exists(target):
        S.die(f"nothing to judge: {target or 'the paper PDF (paper.json names it)'} does not exist")
    try:
        c = read_json(a.file)
    except (OSError, ValueError) as e:
        S.die(f"{a.file}: unreadable ({e})")
    probs = validate_critique(c, a.fig)
    if probs:
        S.die(f"{a.file}:\n  " + "\n  ".join(probs))
    digest = entry_digest(entry) if entry else "pages"
    prev = [r for r in records(paper) if r.get("fig") == a.fig and r.get("plan_digest") == digest]
    tail = prev[-MAX_ROUNDS:]
    if len(tail) == MAX_ROUNDS and all(r.get("verdict") == "fail" for r in tail):
        S.die(f"{a.fig} failed {MAX_ROUNDS} critiques in a row under this plan entry: the figure-planner changes its "
              "form or message (or replaces it, keeping the required roles) before another round")
    rnd = len(prev) + 1
    rec = {"fig": a.fig, "round": rnd, "verdict": c["verdict"], "scores": c.get("scores"),
           "major": sum(1 for it in c.get("issues", []) if it.get("severity") == "major"),
           "target": os.path.relpath(target, paper).replace(os.sep, "/"), "sha256": sha256(target),
           "file": os.path.relpath(os.path.abspath(a.file), os.path.abspath(paper)).replace(os.sep, "/"),
           "plan_digest": digest, "when": S.now()}
    os.makedirs(critique_dir(paper), exist_ok=True)
    with open(record_path(paper), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec) + "\n")
    fails = 0
    for r in reversed(prev + [rec]):
        if r.get("verdict") != "fail":
            break
        fails += 1
    print(f"{a.fig}: round {rnd}, {c['verdict']}" +
          ("" if c["verdict"] == "pass" else f"; {MAX_ROUNDS - fails} round(s) left under this plan entry"))
    return 0


def latest(paper, fig, digest=None):
    rs = [r for r in records(paper) if r.get("fig") == fig and (digest is None or r.get("plan_digest") == digest)]
    return rs[-1] if rs else None


def figure_status(paper, plan):
    """[(id, rounds, verdict or None, state)] where state is current, stale, missing output or no critique."""
    out = []
    items = [(e.get("id"), e) for e in (plan or {}).get("figures", [])] + [(PAGES, None)]
    for fid, e in items:
        target, _ = target_of(paper, plan, fid)
        digest = entry_digest(e) if e else "pages"
        rs = [r for r in records(paper) if r.get("fig") == fid and r.get("plan_digest") == digest]
        last = rs[-1] if rs else None
        if not target or not os.path.exists(target):
            state = "missing output"
        elif not last:
            state = "no critique"
        elif last.get("sha256") != sha256(target):
            state = "stale (changed after its critique)"
        else:
            state = "current"
        out.append((fid, len(rs), last.get("verdict") if last else None, state))
    return out


def cmd_critique_status(a):
    plan, P, _ = check_plan(a.paper_dir, session_root())
    if plan is None:
        S.die("\n".join(P))
    for fid, n, v, state in figure_status(a.paper_dir, plan):
        print(f"{fid:28s} rounds {n}  {v or '-':5s}  {state}")
    return 0


# ---------------------------------------------------------------- gate

def gate_problems(paper, cfg=None, root=None):
    """What `researchrsi paper register` refuses in scientist mode: a figure plan with problems, a planned figure without a
    current passing critique, no passing critique of the paper pages, or a figure PDF that fails `researchrsi fig check`."""
    if not figure_team_on(cfg):
        return []
    plan, P, _ = check_plan(paper, root)
    if plan is None or P:
        return P
    for fid, n, v, state in figure_status(paper, plan):
        if state == "missing output":
            P.append(f"{fid}: the planned output does not exist")
        elif state == "no critique":
            P.append(f"{fid}: no critique by the visual-critic (`researchrsi fig critique record --fig {fid}`)")
        elif state.startswith("stale"):
            P.append(f"{fid}: changed after its last critique; the visual-critic judges it again")
        elif v != "pass":
            P.append(f"{fid}: the last critique is a fail (round {n} of {MAX_ROUNDS})")
    from . import figcheck
    from .style import TEXT_WIDTH
    venue = plan.get("venue") or (cfg or {}).get("paper_format") or "iclr2025"
    raster = [e["id"] for e in plan["figures"] if e.get("kind") == "image"]
    fdir = os.path.join(paper, "figures")
    if os.path.isdir(fdir):
        rep = figcheck.check_folder(fdir, raster, TEXT_WIDTH.get(venue, 5.5) + 0.05)
        for rel, r in rep.items():
            for s in r["problems"]:
                P.append(f"figures/{rel}: {s}")
    return P


def cmd_gate(a):
    cfg = None
    try:
        _, _, cfg = S.load(a.session)
    except Exception:
        cfg = None
    P = gate_problems(a.paper_dir, cfg, session_root())
    for p in P:
        print(f"problem: {p}")
    if not P:
        print("figure gate holds" if figure_team_on(cfg) else "figure team off for this session")
    return 1 if P else 0


# ---------------------------------------------------------------- kit, style, plot

PLAN_SKELETON = {
    "venue": "iclr2025",
    "figures": [
        {"id": "fig_teaser", "role": "teaser", "kind": "diagram", "owner": "diagrammer", "placement": "figure*",
         "message": "", "form": "problem and result side by side", "sources": [],
         "source_file": "figures/src/fig_teaser.tex", "output": "figures/fig_teaser.pdf"},
        {"id": "fig_method", "role": "method", "kind": "diagram", "owner": "diagrammer", "placement": "figure*",
         "message": "", "form": "numbered stages with icons", "sources": [],
         "source_file": "figures/src/fig_method.tex", "output": "figures/fig_method.pdf"},
        {"id": "fig_main", "role": "main_result", "kind": "plot", "owner": "plotter", "placement": "figure",
         "message": "", "form": "grouped bars with sd and seed dots", "sources": [],
         "source_file": "figures/src/fig_main.py", "output": "figures/fig_main.pdf"},
        {"id": "tab_ablation", "role": "ablation", "kind": "table", "owner": "table-setter", "placement": "table",
         "message": "", "form": "booktabs, one row per removed component", "sources": [],
         "source_file": "figures/src/tab_ablation.py", "output": "tables/tab_ablation.tex"},
        {"id": "fig_diagnostic", "role": "diagnostic", "kind": "plot", "owner": "plotter", "placement": "figure",
         "message": "", "form": "per-cell heatmap of the gain", "sources": [],
         "source_file": "figures/src/fig_diagnostic.py", "output": "figures/fig_diagnostic.pdf"},
    ],
}


def cmd_kit(a):
    paper = a.paper_dir
    for sub in ("figures/src", "figures/critique", "tables"):
        os.makedirs(os.path.join(paper, sub), exist_ok=True)
    sty = os.path.join(FIG_TEMPLATES, "gs-tables.sty")
    shutil.copy(sty, os.path.join(paper, "gs-tables.sty"))
    made = ["gs-tables.sty"]
    if not os.path.exists(plan_path(paper)):
        sk = json.loads(json.dumps(PLAN_SKELETON))
        try:
            meta = read_json(os.path.join(paper, "paper.json"))
            sk["venue"] = meta.get("format") or meta.get("venue") or sk["venue"]
        except (OSError, ValueError):
            pass
        with open(plan_path(paper), "w", encoding="utf-8") as f:
            json.dump(sk, f, indent=1)
        made.append("figures/plan.json (skeleton: fill message, form and sources)")
    print("figure kit in " + paper + ": " + ", ".join(made))
    print("TikZ figures: \\input{preamble} and \\input{icons}, built by `researchrsi fig tikz <tex> --out "
          f"{paper}/figures`; plots: `researchrsi fig plot <script.py>`; tables: \\usepackage{{gs-tables}} in main.tex")
    return 0


def cmd_style(a):
    from . import style
    t = style.tokens()
    if a.json:
        print(json.dumps(t, indent=1))
        return 0
    print("House style (gs/style). In a figure script:")
    print("  from gs import style; plt = style.use(); from gs.style import charts")
    print("  colors = style.method_colors(names, ours='<our method>', registry='<paper>/figures/colors.json')")
    print("  charts.grouped_bars / boxes / dumbbell / heatmap / curve; style.title, style.panel_title, style.save")
    print()

    for k, v in t.items():
        if isinstance(v, dict):
            print(k)
            for kk, vv in v.items():
                print(f"  {kk}: {vv}")
        else:
            print(f"{k}: {v}")
    return 0


def cmd_plot(a):
    script = os.path.abspath(a.script)
    if not os.path.isfile(script):
        S.die(f"{a.script} not found")
    env = dict(os.environ)
    env["PYTHONPATH"] = PLUGIN_ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["MPLBACKEND"] = "Agg"
    cwd = a.cwd or session_root() or os.getcwd()
    r = subprocess.run([a.python, script] + list(a.args or []), cwd=cwd, env=env)
    if r.returncode != 0:
        S.die(f"{a.script} exited with {r.returncode}")
    print(f"ran {a.script} in {cwd}")
    return 0


def add_subparsers(fs):
    """`researchrsi fig kit|style|plan|plot|critique|gate`, added to the `researchrsi fig` parser of gs/figcheck.py."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--dir", dest="paper_dir", required=True, help="the paper folder")
    p = fs.add_parser("kit", parents=[common], help="figure folders, gs-tables.sty and a plan skeleton")
    p.set_defaults(fn=cmd_kit)
    p = fs.add_parser("style", help="the house palette, fonts and sizes")
    p.add_argument("--print", action="store_true", help="print the tokens (the default)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_style)
    p = fs.add_parser("plot", help="run a figure script with gs.style importable")
    p.add_argument("script")
    p.add_argument("args", nargs="*")
    p.add_argument("--python", default=sys.executable, help="the Python with matplotlib (default: this one)")
    p.add_argument("--cwd", help="working directory (default: the project root)")
    p.set_defaults(fn=cmd_plot)
    p = fs.add_parser("plan", help="the figure plan: check")
    ps = p.add_subparsers(dest="plan_cmd", metavar="<subcommand>")
    ps.required = True
    q = ps.add_parser("check", parents=[common], help="validate figures/plan.json; exit 1 on problems")
    q.set_defaults(fn=cmd_plan_check)
    p = fs.add_parser("critique", help="the visual critic's verdicts: record, status")
    cs = p.add_subparsers(dest="critique_cmd", metavar="<subcommand>")
    cs.required = True
    q = cs.add_parser("record", parents=[common], help="record a critique with the figure's hash")
    q.add_argument("--fig", required=True, help="a plan id, or 'pages' for the rendered paper")
    q.add_argument("--file", required=True, help="the critique JSON")
    q.set_defaults(fn=cmd_critique_record)
    q = cs.add_parser("status", parents=[common], help="rounds and verdicts of every planned figure")
    q.set_defaults(fn=cmd_critique_status)
    p = fs.add_parser("gate", parents=[common], help="the checks `researchrsi paper register` applies; exit 1 on problems")
    p.add_argument("--session")
    p.set_defaults(fn=cmd_gate)
