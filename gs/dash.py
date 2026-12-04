"""Live dashboard of a research session: `researchrsi dash`. Standard library only.

  researchrsi dash [--dir .] [--port 8765] [--host 127.0.0.1]     serve the page; it polls /api/state.json
  researchrsi dash --once out.html [--dir .]                       write a self-contained snapshot (figures inlined)
  researchrsi dash --json [--dir .]                                print the aggregated view

The page reads the session folder (.researchrsi/, or .gs/ in a pre-rename project) read-only: state.json and
config.json, activity.jsonl (written by the activity hook, gs/hooks/activity.py), notebook.jsonl, final.jsonl, each experiment's compare.json and validation
status, and the paper folders. Fields a session does not have yet (debates, hypotheses, the notebook, the activity
log) hide their panel.

Files are served only from inside the project, never from a dot folder (.researchrsi, .gs, .git), never from the
sealed test paths named in the session's task_card.json or the task card, and only with a known document or image extension.
"""
import base64
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlparse

from . import sessiondir as SD
from . import state as S

FLOW = ("framing", "limitations", "seeds", "debate", "baseline", "evaluate", "refine", "select", "ablate", "draft",
        "review", "meta", "audit", "done")
FLOW_LABELS = {"framing": "Frame", "limitations": "Limitations", "seeds": "Seeds", "debate": "Debate",
               "baseline": "Baseline", "evaluate": "Evaluate", "refine": "Evolve", "select": "Select",
               "ablate": "Ablate", "draft": "Draft", "review": "Review", "meta": "Meta-review", "audit": "Audit",
               "done": "Done"}
SERVE_EXT = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".svg": "image/svg+xml", ".json": "application/json", ".md": "text/plain; charset=utf-8",
             ".txt": "text/plain; charset=utf-8", ".tex": "text/plain; charset=utf-8",
             ".log": "text/plain; charset=utf-8", ".csv": "text/plain; charset=utf-8",
             ".html": "text/plain; charset=utf-8"}
RECENT_RUNS = 60
NOTEBOOK_MAX = 80
LOG_TAIL = 14


class Refused(Exception):
    pass


# ---------------------------------------------------------------- reading

def read_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def read_jsonl(p):
    out = []
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    x = json.loads(line)
                except ValueError:
                    continue
                if isinstance(x, dict):
                    out.append(x)
    except OSError:
        pass
    return out


def find_project(start):
    """(root, session dir) for the nearest session state.json (.researchrsi/, or an older .labcrew/ or .gs/) at or above `start`."""
    d = S.find_session(None, start)
    if not os.path.isfile(os.path.join(d, "state.json")):
        raise SystemExit(f"researchrsi dash: no session (.researchrsi/state.json) at or above {os.path.abspath(start)}")
    return os.path.dirname(d), d


def rel(root, p):
    if not p:
        return None
    a = p if os.path.isabs(p) else os.path.join(root, p)
    try:
        r = os.path.relpath(os.path.realpath(a), os.path.realpath(root))
    except ValueError:
        return None
    return None if r.startswith("..") else r.replace(os.sep, "/")


def num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


# ---------------------------------------------------------------- safety

def sealed_paths(root, session):
    out = []
    for p in dict.fromkeys((os.path.join(session, "task_card.json"), SD.path(root, "task_card.json"))):
        card = read_json(p, {}) or {}
        for s in card.get("sealed") or []:
            if isinstance(s, str):
                out.append(s)
    try:
        out += S.sealed_test_paths(session)
    except Exception:
        pass
    return sorted(set(out))


def _under(p, folder):
    return p == folder or p.startswith(folder.rstrip(os.sep) + os.sep)


def safe_path(root, relpath, sealed):
    """The real path of a file the dashboard may serve, or Refused with the reason."""
    if not relpath or "\x00" in relpath:
        raise Refused("empty path")
    relpath = relpath.replace("\\", "/").lstrip("/")
    rootr = os.path.realpath(root)
    p = os.path.realpath(os.path.join(rootr, relpath))
    if not _under(p, rootr) or p == rootr:
        raise Refused("outside the project")
    parts = os.path.relpath(p, rootr).split(os.sep)
    if any(x.startswith(".") for x in parts):
        raise Refused("hidden folder")
    for s in sealed:
        sr = os.path.realpath(s if os.path.isabs(s) else os.path.join(rootr, s))
        if _under(p, sr):
            raise Refused("sealed test split")
    if os.path.splitext(p)[1].lower() not in SERVE_EXT:
        raise Refused("file type not served")
    if not os.path.isfile(p):
        raise Refused("no such file")
    return p


# ---------------------------------------------------------------- activity

def session_ends(session):
    """End times of the runner's finished sessions (runs/summary.json), oldest first."""
    s = read_json(os.path.join(session, "runs", "summary.json"), {}) or {}
    ends = []
    for x in s.get("sessions") or []:
        if isinstance(x, dict) and isinstance(x.get("started"), (int, float)) and isinstance(x.get("seconds"), (int, float)):
            ends.append(x["started"] + x["seconds"])
    return sorted(ends)


def pair_activity(records, now=None, ends=()):
    """Pair the activity hook's records into runs: [{agent, description, background, t0, t1, seconds, running, cut}].
    A run still open when its session ended (`ends`, from the runner; a timeout kills subagents without a stop
    record) is closed at that end and marked cut."""
    now = now or time.time()
    runs, by_id, by_agent_id = [], {}, {}

    def open_like(agent):
        for r in runs:
            if r["t1"] is None and r["agent_id"] is None and r["agent"] == agent:
                return r
        return None

    for x in sorted(records, key=lambda r: r.get("t") or 0):
        ev, t = x.get("event"), x.get("t") or now
        rid, aid = x.get("id"), x.get("agent_id")
        if ev == "start":
            r = {"id": rid, "agent_id": None, "agent": x.get("agent") or "agent", "description": x.get("description") or "",
                 "background": bool(x.get("background")), "t0": t, "t1": None}
            runs.append(r)
            if rid:
                by_id[rid] = r
        elif ev == "launched":
            r = by_id.get(rid)
            if r is not None:
                r["background"] = True
                if aid:
                    r["agent_id"] = aid
                    by_agent_id[aid] = r
        elif ev == "attach":
            if not aid or aid in by_agent_id:
                continue
            r = open_like(x.get("agent") or "")
            if r is None:
                r = {"id": None, "agent_id": aid, "agent": x.get("agent") or "agent", "description": "",
                     "background": False, "t0": t, "t1": None}
                runs.append(r)
            r["agent_id"] = aid
            by_agent_id[aid] = r
        elif ev == "stop":
            r = by_id.get(rid) if rid else None
            if r is None and aid:
                r = by_agent_id.get(aid)
            if r is None:
                continue
            if aid and r["agent_id"] is None:
                r["agent_id"] = aid
                by_agent_id[aid] = r
            # a background subagent's tool call returns at launch: only the subagent's own stop ends it
            if r["background"] and rid:
                continue
            if r["t1"] is None:
                r["t1"] = t
    for r in runs:
        if r["t1"] is None:
            e = next((e for e in ends if e >= r["t0"] and e <= now), None)
            if e is not None:
                r["t1"], r["cut"] = e, True
    out = []
    for r in runs:
        end = r["t1"] if r["t1"] is not None else now
        out.append({"agent": r["agent"], "description": r["description"], "background": r["background"],
                    "t0": r["t0"], "t1": r["t1"], "seconds": round(max(0.0, end - r["t0"]), 1),
                    "running": r["t1"] is None, "cut": bool(r.get("cut"))})
    return out


# ---------------------------------------------------------------- the view

def parents_of(evolved_from):
    if not evolved_from:
        return []
    items = evolved_from if isinstance(evolved_from, list) else re.split(r"[;,]", str(evolved_from))
    out = []
    for it in items:
        it = str(it).strip()
        if not it:
            continue
        pid = it.split("=", 1)[0].strip()
        if pid and pid not in out:
            out.append(pid)
    return out


def compare_info(root, path):
    c = read_json(os.path.join(root, path), None) if path else None
    if not isinstance(c, dict):
        return None
    ci = c.get("ci")
    ci = [num(ci[0]), num(ci[1])] if isinstance(ci, list) and len(ci) == 2 else None
    return {"metric": c.get("metric"), "gain": num(c.get("gain")), "ci": ci, "p": num(c.get("p")),
            "superior": bool(c.get("strictly_superior")), "higher_is_better": c.get("higher_is_better"),
            "baseline_mean": num(c.get("baseline_mean")), "candidate_mean": num(c.get("candidate_mean")),
            "n": len(c.get("candidate_values") or [])}


def phase_view(root, entries):
    if not entries:
        return None
    last = entries[-1]
    cmp_ = compare_info(root, last.get("evidence"))
    gain = num(last.get("gain"))
    if gain is None and cmp_:
        gain = cmp_["gain"]
    return {"label": last.get("label"), "gain": gain, "ci": cmp_["ci"] if cmp_ else None,
            "p": cmp_["p"] if cmp_ else None, "experiments": last.get("experiments"), "reason": last.get("reason"),
            "attempts": len(entries),
            "history": [{"label": e.get("label"), "experiments": e.get("experiments")} for e in entries]}


def ideas_view(root, st):
    ratings = ((st.get("tournament") or {}).get("ratings")) or {}
    best = (st.get("best") or {}).get("idea")
    order = list(st.get("seed_order") or [])
    out = []
    for iid, x in (st.get("ideas") or {}).items():
        if not isinstance(x, dict):
            continue
        labels = x.get("labels") or {}
        hyps = []
        for h in x.get("hypotheses") or []:
            if isinstance(h, dict):
                hyps.append({k: h.get(k) for k in ("id", "statement", "prediction", "falsifier", "status", "evidence",
                                                   "reason")})
        out.append({
            "id": iid, "source": x.get("source"), "round": x.get("round"),
            "stance": x.get("stance") or card_field(root, x.get("card"), "stance"),
            "novelty": num(x.get("novelty_score")), "elo": num(ratings.get(iid)),
            "parents": parents_of(x.get("evolved_from")) or list((x.get("synthesized_from") or {}).get("ideas") or []),
            "evolved_from": x.get("evolved_from"),
            "subset": phase_view(root, labels.get("subset")), "full": phase_view(root, labels.get("full")),
            "reason": x.get("reason"), "title": card_title(root, x.get("card")), "card": x.get("card"),
            "dropped": bool(x.get("dropped")), "best": iid == best, "hypotheses": hyps, "seq": x.get("seq"),
            "seed_rank": order.index(iid) if iid in order else None,
        })
    out.sort(key=lambda i: (i["round"] if isinstance(i["round"], int) else 99, i["seq"] or 0))
    return out


def card_field(root, card, key):
    """One front-matter field of an idea card (`stance:` from a proposer), or None."""
    if not card:
        return None
    try:
        with open(os.path.join(root, card), encoding="utf-8") as f:
            text = f.read(6000)
    except OSError:
        return None
    m = re.search(r"^" + re.escape(key) + r":\s*(.+)$", text, re.M)
    return m.group(1).strip().strip("\"'")[:40] if m else None


def card_title(root, card):
    """The card's title: front-matter `title:` or its first heading."""
    if not card:
        return None
    try:
        with open(os.path.join(root, card), encoding="utf-8") as f:
            text = f.read(6000)
    except OSError:
        return None
    m = re.search(r"^title:\s*(.+)$", text, re.M) or re.search(r"^#\s+(.+)$", text, re.M)
    if not m:
        return None
    t = m.group(1).strip().strip("\"'")
    t = re.sub(r"^(Idea|Card)\s+[A-Za-z0-9_-]+\s*[:—-]\s*", "", t)
    return t[:140]


def experiments_view(root, st, ideas):
    owner = {}
    for i in ideas:
        for ph in ("subset", "full"):
            for h in ((i.get(ph) or {}).get("history") or []):
                if h.get("experiments"):
                    owner[h["experiments"]] = (i["id"], ph, h.get("label"))
    ledgers = ((st.get("budget") or {}).get("ledgers")) or {}
    vals = st.get("validations") or {}
    vstatus = {}
    for v in vals.values():
        if isinstance(v, dict) and v.get("experiments"):
            vstatus[v["experiments"]] = v.get("status")
    folders = list(dict.fromkeys(list(ledgers.keys()) + list(owner.keys())))
    out = []
    for f in folders:
        idea, phase, label = owner.get(f, (None, None, None))
        name = f.rstrip("/").split("/")[-1]
        kind = phase or ("baseline" if name == "baseline" else "ablation" if "ablation" in name
                         else "rebuttal" if name.startswith("rebuttal") else "other")
        cmp_ = compare_info(root, f.rstrip("/") + "/compare.json")
        out.append({"folder": f, "name": name, "idea": idea, "kind": kind, "label": label,
                    "hours": num(ledgers.get(f)), "validation": vstatus.get(f),
                    "gain": cmp_["gain"] if cmp_ else None, "ci": cmp_["ci"] if cmp_ else None,
                    "p": cmp_["p"] if cmp_ else None, "superior": cmp_["superior"] if cmp_ else None,
                    "metric": cmp_["metric"] if cmp_ else None})
    return out


def review_view(st, cfg):
    rounds = []
    for h in st.get("review_history") or []:
        if isinstance(h, dict):
            for j, s in enumerate(h.get("scores") or []):
                papers = h.get("review_papers") or []
                rounds.append({"cycle": h.get("cycle"), "round": j + 1, "score": num(s),
                               "paper": papers[j] if j < len(papers) else None})
    r = st.get("review") or {}
    papers = r.get("review_papers") or r.get("papers") or []
    for j, s in enumerate(r.get("scores") or []):
        rounds.append({"cycle": r.get("cycle"), "round": j + 1, "score": num(s),
                       "paper": papers[j] if j < len(papers) else None})
    return {"rounds": rounds, "threshold": num(cfg.get("review_threshold")) or 8,
            "max_rounds": num(cfg.get("max_review_rounds"))}


def papers_view(root, st, cfg, sealed, inline=False):
    proot = (cfg.get("paths") or {}).get("paper_root") or "paper"
    reg = list(((st.get("review") or {}).get("papers")) or [])
    dirs = list(reg)
    base = os.path.join(root, proot)
    if os.path.isdir(base):
        for n in sorted(os.listdir(base)):
            d = f"{proot}/{n}"
            if os.path.isfile(os.path.join(root, d, "paper.json")) and d not in dirs:
                dirs.append(d)
    out = []
    for d in dirs:
        meta = read_json(os.path.join(root, d, "paper.json"), {}) or {}
        pdf = None
        if meta.get("name") and os.path.isfile(os.path.join(root, d, meta["name"] + ".pdf")):
            pdf = f"{d}/{meta['name']}.pdf"
        else:
            try:
                pdfs = sorted(x for x in os.listdir(os.path.join(root, d)) if x.endswith(".pdf"))
            except OSError:
                pdfs = []
            pdf = f"{d}/{pdfs[0]}" if pdfs else None
        out.append({"dir": d, "title": meta.get("title"), "name": meta.get("name"), "pdf": pdf,
                    "registered": d in reg, "figures": figures_of(root, d, sealed, inline),
                    "mtime": _mtime(os.path.join(root, d))})
    latest = None
    if reg:
        latest = reg[-1]
    elif out:
        latest = max(out, key=lambda p: p["mtime"] or 0)["dir"]
    return {"versions": out, "latest": latest}


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return None


def figures_of(root, d, sealed, inline):
    fdir = os.path.join(root, d, "figures")
    if not os.path.isdir(fdir):
        return []
    files = sorted(os.listdir(fdir))
    stems = {}
    for f in files:
        stem, ext = os.path.splitext(f)
        if ext.lower() in (".png", ".pdf", ".svg", ".jpg", ".jpeg"):
            stems.setdefault(stem, {})[ext.lower()] = f"{d}/figures/{f}"
    out = []
    for stem, by in sorted(stems.items()):
        crit = read_json(os.path.join(fdir, "critique", stem + ".json"), None)
        passed = crit.get("pass") if isinstance(crit, dict) else None
        note = None
        if isinstance(crit, dict):
            note = crit.get("summary") or crit.get("reason") or crit.get("verdict")
        img = by.get(".png") or by.get(".svg") or by.get(".jpg") or by.get(".jpeg")
        fig = {"stem": stem, "pdf": by.get(".pdf"), "image": img, "thumb": None, "pass": passed,
               "note": note if isinstance(note, str) else None}
        if inline:
            fig["thumb"] = inline_image(root, img, by.get(".pdf"), sealed)
        elif img:
            fig["thumb"] = "/files/" + quote(img)
        elif by.get(".pdf") and pdftoppm():
            fig["thumb"] = "/thumb/" + quote(by[".pdf"])
        out.append(fig)
    return out


def pdftoppm():
    return os.environ.get("GS_PDFTOPPM") or shutil.which("pdftoppm")


def thumb_png(root, relpdf, sealed, width=900):
    """A PNG preview of a PDF figure, cached outside the project (the session stays read-only)."""
    src = safe_path(root, relpdf, sealed)
    tool = pdftoppm()
    if not tool:
        raise Refused("pdftoppm not found")
    st = os.stat(src)
    key = hashlib.sha256(f"{src}|{st.st_mtime}|{st.st_size}|{width}".encode()).hexdigest()[:20]
    cache = os.path.join(os.path.expanduser("~"), ".cache", "researchrsi", "dash")
    os.makedirs(cache, exist_ok=True)
    out = os.path.join(cache, key)
    if not os.path.isfile(out + ".png"):
        subprocess.run([tool, "-png", "-singlefile", "-f", "1", "-l", "1", "-scale-to-x", str(width),
                        "-scale-to-y", "-1", src, out], check=True, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(out + ".png", "rb") as f:
        return f.read()


def inline_image(root, img, pdf, sealed):
    try:
        if img:
            p = safe_path(root, img, sealed)
            ext = os.path.splitext(p)[1].lower()
            with open(p, "rb") as f:
                data = f.read()
            return f"data:{SERVE_EXT[ext].split(';')[0]};base64," + base64.b64encode(data).decode()
        if pdf and pdftoppm():
            return "data:image/png;base64," + base64.b64encode(thumb_png(root, pdf, sealed, 700)).decode()
    except (Refused, OSError, subprocess.SubprocessError):
        return None
    return None


def stages_view(st):
    cur = st.get("stage")
    visited = {e.get("stage") for e in st.get("log") or [] if isinstance(e, dict)}
    visited.add(cur)
    flow = list(FLOW)
    if cur == "stopped":
        flow.append("stopped")
    idx = flow.index(cur) if cur in flow else -1
    out = []
    for i, s in enumerate(flow):
        if s == cur:
            status = "current" if cur not in ("done", "stopped") else ("finished" if cur == "done" else "stopped")
        elif idx >= 0 and i < idx:
            status = "done" if s in visited else "skipped"
        else:
            status = "todo"
        out.append({"stage": s, "label": FLOW_LABELS.get(s, s.title()), "status": status})
    if cur not in flow:
        out.append({"stage": cur, "label": str(cur).title(), "status": "current"})
    return out


def tournament_view(st, ideas, root=None):
    t = st.get("tournament")
    if not isinstance(t, dict):
        return None
    titles = {i["id"]: i.get("title") for i in ideas}
    debates = []
    for d in t.get("debates") or []:
        if not isinstance(d, dict):
            continue
        x = {k: d.get(k) for k in ("id", "round", "a", "b", "winner", "verdict", "synthesis", "transcript", "reason")}
        if root and d.get("verdict") and not x.get("reason"):
            v = read_json(os.path.join(root, d["verdict"]), {}) if not os.path.isabs(d["verdict"]) else {}
            if isinstance(v, dict):   # the referee's reason, and the merged idea it proposed (by title)
                x["reason"] = v.get("reason") if isinstance(v.get("reason"), str) else None
                syn = v.get("synthesis")
                if isinstance(syn, dict) and syn.get("title"):
                    x["synthesis_title"] = str(syn["title"])[:200]
        debates.append(x)
    ratings = t.get("ratings") or {}
    ladder = sorted(({"id": k, "elo": num(v), "title": titles.get(k)} for k, v in ratings.items() if num(v) is not None),
                    key=lambda r: -r["elo"])
    wins = {}
    for d in debates:
        w = d.get("winner")
        for side in (d.get("a"), d.get("b")):
            if side:
                wins.setdefault(side, [0, 0])
                wins[side][1] += 1
        if w in wins:
            wins[w][0] += 1
    for r in ladder:
        r["wins"], r["played"] = wins.get(r["id"], [0, 0])
    return {"ladder": ladder, "debates": debates, "rounds": len(t.get("rounds") or [])}


def build_view(start, inline=False, now=None):
    root, session = find_project(start)
    now = now or time.time()
    st = read_json(os.path.join(session, "state.json"), {}) or {}
    cfg = read_json(os.path.join(session, "config.json"), {}) or {}
    sealed = sealed_paths(root, session)
    ideas = ideas_view(root, st)
    runs = pair_activity(read_jsonl(os.path.join(session, "activity.jsonl")), now, session_ends(session))
    notebook = read_jsonl(os.path.join(session, "notebook.jsonl"))[-NOTEBOOK_MAX:]
    finals = []
    for r in read_jsonl(os.path.join(session, "final.jsonl")):
        finals.append({"idea": r.get("idea"), "status": r.get("status"), "time": r.get("time"),
                       "seconds": num(r.get("seconds"))})
    budget = st.get("budget") or {}
    lim = (st.get("limitations") or {}).get("rounds") or []
    meta_verdicts = [{"verdict": v.get("verdict"), "reason": v.get("reason")}
                     for v in ((st.get("meta") or {}).get("verdicts") or []) if isinstance(v, dict)]
    audit = {}
    for k in S.AUDIT_ITEMS:
        v = (st.get("audit") or {}).get(k)
        audit[k] = {"name": S.AUDIT_NAMES.get(k, k), "status": v.get("status") if isinstance(v, dict) else None}
    best = st.get("best") or {}
    view = {
        "schema": 1, "now": now, "updated": _mtime(os.path.join(session, "state.json")),
        "project": {"slug": st.get("slug") or os.path.basename(root), "problem": st.get("problem"),
                    "stage": st.get("stage"), "round": st.get("round"), "created": st.get("created"),
                    "seq": st.get("seq"), "max_rounds": num(cfg.get("max_rounds")),
                    "pack": cfg.get("pack"), "root_name": os.path.basename(root)},
        "budget": {"used_h": num(budget.get("used_h")), "total_h": num(cfg.get("budget_h"))},
        "stages": stages_view(st),
        "limitations": {"rounds": len(lim), "count": sum(int(r.get("count") or 0) for r in lim if isinstance(r, dict)),
                        "verdict": ((lim[-1].get("verify") or {}).get("verdict")) if lim and isinstance(lim[-1], dict) else None},
        "running": [r for r in runs if r["running"]],
        "recent": [r for r in runs if not r["running"]][-RECENT_RUNS:],
        "has_activity": bool(runs),
        "ideas": ideas,
        "best": {"idea": best.get("idea"), "experiments": best.get("experiments"), "version": best.get("version")},
        "tournament": tournament_view(st, ideas, root),
        "notebook": notebook[::-1],
        "experiments": experiments_view(root, st, ideas),
        "review": review_view(st, cfg),
        "meta": meta_verdicts,
        "audit": audit,
        "finals": finals,
        "papers": papers_view(root, st, cfg, sealed, inline),
        "log": [{"when": e.get("when"), "stage": e.get("stage"), "text": e.get("text")}
                for e in (st.get("log") or [])[-LOG_TAIL:] if isinstance(e, dict)][::-1],
        "mode": "snapshot" if inline else "live",
    }
    return strip_root(view, root)


def strip_root(x, root):
    """Absolute paths under the project become relative, so a snapshot does not carry the machine's folders."""
    prefixes = sorted({os.path.realpath(root) + os.sep, os.path.abspath(root) + os.sep}, key=len, reverse=True)

    def fix(v):
        if isinstance(v, str):
            for p in prefixes:
                v = v.replace(p, "")
            return v
        if isinstance(v, list):
            return [fix(i) for i in v]
        if isinstance(v, dict):
            return {k: fix(i) for k, i in v.items()}
        return v
    return fix(x)


# ---------------------------------------------------------------- page and server

def page(view=None, title="ResearchRSI"):
    """The HTML page. With `view`, the data is embedded and the page does not poll (a snapshot)."""
    from .dash_page import PAGE
    data = "null" if view is None else json.dumps(view).replace("</", "<\\/")
    t = html.escape(title)
    if view is not None:
        t = html.escape(f"ResearchRSI · {view['project'].get('slug') or 'session'}")
    return PAGE.replace("__TITLE__", t).replace("__DATA__", data)


class Handler(BaseHTTPRequestHandler):
    root = None
    session = None
    server_version = "gs-dash"

    def log_message(self, fmt, *args):
        pass

    def send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        try:
            if path in ("/", "/index.html"):
                return self.send(200, page().encode(), "text/html; charset=utf-8")
            if path == "/api/state.json":
                return self.send(200, json.dumps(build_view(self.root)).encode(), "application/json")
            sealed = sealed_paths(self.root, self.session)
            if path.startswith("/files/"):
                p = safe_path(self.root, path[len("/files/"):], sealed)
                with open(p, "rb") as f:
                    data = f.read()
                return self.send(200, data, SERVE_EXT[os.path.splitext(p)[1].lower()],
                                 {"Content-Security-Policy": "sandbox"})
            if path.startswith("/thumb/"):
                return self.send(200, thumb_png(self.root, path[len("/thumb/"):], sealed), "image/png")
        except Refused as e:
            return self.send(403, f"refused: {e}".encode(), "text/plain; charset=utf-8")
        except (OSError, subprocess.SubprocessError) as e:
            return self.send(500, f"error: {e}".encode(), "text/plain; charset=utf-8")
        return self.send(404, b"not found", "text/plain; charset=utf-8")


def make_server(start, host="127.0.0.1", port=8765):
    root, session = find_project(start)
    handler = type("DashHandler", (Handler,), {"root": root, "session": session})
    return ThreadingHTTPServer((host, port), handler)


def cmd_dash(a):
    start = a.dir or os.getcwd()
    if a.json:
        print(json.dumps(build_view(start), indent=1))
        return 0
    if a.once:
        view = build_view(start, inline=True)
        out = os.path.abspath(a.once)
        root, _ = find_project(start)
        if _under(os.path.realpath(out), os.path.realpath(root)) and any(
                _under(os.path.realpath(out), os.path.join(os.path.realpath(root), n)) for n in SD.NAMES):
            raise SystemExit("researchrsi dash: write the snapshot outside the session folder")
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            f.write(page(view))
        print(f"snapshot: {out}")
        return 0
    srv = make_server(start, a.host, a.port)
    print(f"researchrsi dash: http://{a.host}:{srv.server_address[1]}/  (Ctrl-C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


def add_parsers(sub):
    p = sub.add_parser("dash", help="live dashboard of the session (or a static snapshot with --once)")
    p.add_argument("--dir", help="project folder (default: the working directory)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--once", metavar="OUT.html", help="write a self-contained snapshot and exit")
    p.add_argument("--json", action="store_true", help="print the aggregated view and exit")
    p.set_defaults(fn=cmd_dash)
