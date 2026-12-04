"""The paper writer of the Write-and-defend team: ScientistCrew when it is installed, else the built-in drafter.

ScientistCrew (github.com/ScientistCrew/scientistcrew, arXiv 2611.39546) writes a paper from a finished research
repository with its own agent teams, and checks every number with PaperAnchor (arXiv 2611.39561) at each edit. This
module turns a ResearchRSI session into such a repository and runs ScientistCrew on it headless:

  researchrsi paper write --dir <ws> [--detach]
        export the registered evidence into the workspace <ws> (results, the sealed test scores, the hypothesis
        ledger, the lab notebook, the idea cards, the code at the best's commit, the task card, novelty references,
        reviews), write brief.md, `scientistcrew init`, `scientistcrew run`, then package <ws>/paper for
        `researchrsi paper register` (paper.json and the PDF). On a workspace that already holds a run, it resumes it.
        --detach starts the same command in the background and returns at once.
  researchrsi paper write --dir <ws> --wait MIN
        wait up to MIN minutes for a detached run; exit 0 when it is done, 3 while it still runs, 1 when it failed
  researchrsi paper write --dir <new ws> --from <old ws> [--rerun-from STAGE]
        a revision: copy the old workspace, export the evidence again (now with the rebuttal results and the
        reviews) and retake ScientistCrew's data lock. With --rerun-from, ScientistCrew's teams redo the paper from
        that stage; without it the paper enhancer edits <new ws>/paper/*.tex by hand
  researchrsi paper write --dir <ws> --package
        `scientistcrew build`, then package the paper again (after the enhancer's edits)
  researchrsi paper writer [--set auto|scientistcrew|builtin]
        which writer the session uses, and why

The sealed test split is never exported; only the scores `researchrsi exp final` wrote are. ScientistCrew's agents run with
ResearchRSI's hooks off (GS_MODE=off): ScientistCrew's own hooks govern them (edits only in paper/ and .scientistcrew/, a
data lock on everything else, PaperAnchor on every number). `researchrsi paper register` reruns `scientistcrew check` on a
ScientistCrew paper, so the recompute check holds at registration whoever edited the paper last.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

from . import sessiondir as SD
from . import state as S

WRITERS = ("auto", "scientistcrew", "builtin")
INSTALL = "pip install git+https://github.com/ScientistCrew/scientistcrew"
WRITER_ROOT = "writer"
# The session's paper format and ScientistCrew's template for it. iclr2025 is built from ResearchRSI's hash-checked kit
# (`researchrsi paper kit --fetch iclr2025`) so the paper keeps the ICLR 2025 format of ScientistTwo (App. A.2);
# ScientistCrew's bundled ICLR template is a later year's.
TEMPLATE_OF = {"iclr2025": "kit", "article": "default"}
CONFERENCE_OF = {"iclr2025": "iclr"}
DATA_EXT = {".json", ".jsonl", ".csv", ".tsv", ".txt", ".md", ".yaml", ".yml", ".toml", ".log"}
FIG_EXT = {".png", ".pdf", ".svg", ".jpg", ".jpeg"}
CODE_EXT = {".py", ".sh", ".yaml", ".yml", ".json", ".toml", ".cfg", ".ini", ".md", ".txt", ".r", ".jl", ".m", ".c",
            ".cc", ".cpp", ".h", ".hpp", ".cu"}
SKIP_DIRS = {".git", "__pycache__", "checkpoints", "ckpt", "wandb", ".ipynb_checkpoints", "node_modules", ".researchrsi",
             ".labcrew", ".gs", "build"}
MAX_DATA = 25 * 2 ** 20
MAX_FIG = 5 * 2 ** 20
MAX_CODE = 2 ** 20
MAX_TOTAL = 500 * 2 ** 20
EXIT_RUNNING = 3


# ---------------------------------------------------------------- which writer

def scientistcrew_bin():
    return shutil.which("scientistcrew")


def resolve(cfg):
    """(writer, notice): the writer the session uses now. `auto` (the default of `researchrsi init`) is ScientistCrew when
    the `scientistcrew` command is on PATH, else the built-in drafter with a one-line notice. A session made before
    the writer option has no key and keeps the built-in drafter."""
    want = (cfg or {}).get("writer") or "builtin"
    have = scientistcrew_bin()
    if want == "auto":
        if have:
            return "scientistcrew", None
        return "builtin", f"ScientistCrew is not installed, so the built-in drafter writes the paper ({INSTALL})"
    if want == "scientistcrew" and not have:
        return "scientistcrew", (f"the session's writer is scientistcrew but the `scientistcrew` command is not on "
                                 f"PATH: {INSTALL}, or `researchrsi paper writer --set builtin`")
    return want, None


def writer_root(cfg):
    return ((cfg or {}).get("paths") or {}).get("writer_root") or WRITER_ROOT


def is_scientistcrew_paper(meta):
    return isinstance(meta, dict) and meta.get("writer") == "scientistcrew"


def sub_env():
    """The environment of ScientistCrew's processes: ResearchRSI's hooks off, ScientistCrew's own hooks on."""
    env = dict(os.environ)
    env["GS_MODE"] = "off"
    env.pop("GS_UNTIL", None)
    return env


# ---------------------------------------------------------------- small helpers

def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def rel(root, p):
    r = os.path.relpath(os.path.abspath(p), root)
    return r.replace(os.sep, "/")


def status_path(d, ws_rel):
    return os.path.join(d, "writer", re.sub(r"[^A-Za-z0-9_.-]+", "_", ws_rel.strip("/")) + ".json")


def log_path(d, ws_rel):
    return status_path(d, ws_rel)[:-len(".json")] + ".log"


def read_status(d, ws_rel):
    try:
        return S.read_json(status_path(d, ws_rel), None) or {}
    except ValueError:
        return {}


def write_status(d, ws_rel, **kw):
    rec = read_status(d, ws_rel)
    rec.update(kw, updated=now(), workspace=ws_rel)
    S.write_json(status_path(d, ws_rel), rec)
    return rec


def alive(pid):
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError):
        return False
    if os.name != "nt":
        try:   # a zombie child of this process counts as finished
            done, _ = os.waitpid(int(pid), os.WNOHANG)
            if done:
                return False
        except (ChildProcessError, OSError):
            pass
    return True


# ---------------------------------------------------------------- export

class Exporter:
    """Copies evidence into <ws>/evidence/ and records each file with its source and hash."""

    def __init__(self, root, ws, sealed):
        self.root, self.ws = root, ws
        self.sealed = [os.path.realpath(os.path.join(root, s)) for s in sealed]
        self.files, self.skipped, self.total = [], [], 0

    def is_sealed(self, p):
        rp = os.path.realpath(p)
        return any(rp == s or rp.startswith(s.rstrip(os.sep) + os.sep) for s in self.sealed)

    def dest_for(self, src, sub):
        r = rel(self.root, src)
        if r.startswith(".."):
            r = "external/" + os.path.basename(os.path.abspath(src))
        return os.path.join(self.ws, "evidence", sub, *r.split("/"))

    def put_bytes(self, data, dest, source):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(data)
        self.total += len(data)
        self.files.append({"path": rel(self.ws, dest), "from": source, "sha256": hashlib.sha256(data).hexdigest()})

    def copy_file(self, src, dest, limit=MAX_DATA):
        if self.is_sealed(src):
            self.skipped.append({"from": rel(self.root, src), "why": "sealed test split"})
            return False
        size = os.path.getsize(src)
        if size > limit or self.total + size > MAX_TOTAL:
            self.skipped.append({"from": rel(self.root, src), "why": f"{size} bytes, over the export limit"})
            return False
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(src, dest)
        self.total += size
        self.files.append({"path": rel(self.ws, dest), "from": rel(self.root, src), "sha256": sha(dest)})
        return True

    def copy_tree(self, src, sub="results"):
        """Results and figures of a folder (or one file): data files and figures under the size limits."""
        src = S.resolve({"root": self.root}, src)
        if not src or not os.path.exists(src):
            return
        if os.path.isfile(src):
            ext = os.path.splitext(src)[1].lower()
            self.copy_file(src, self.dest_for(src, sub), MAX_FIG if ext in FIG_EXT else MAX_DATA)
            return
        for dirpath, dirnames, filenames in os.walk(src):
            dirnames[:] = sorted(x for x in dirnames if x not in SKIP_DIRS)
            for n in sorted(filenames):
                p = os.path.join(dirpath, n)
                ext = os.path.splitext(n)[1].lower()
                if ext in DATA_EXT:
                    self.copy_file(p, self.dest_for(p, sub), MAX_DATA)
                elif ext in FIG_EXT:
                    self.copy_file(p, self.dest_for(p, sub), MAX_FIG)

    def copy_code(self, code_dir, commit):
        """The code at the best's commit when the folder is a git checkout that has it, else the working tree."""
        if not code_dir or not os.path.isdir(code_dir):
            return "no code folder in the session (config paths.code)"
        dest = os.path.join(self.ws, "evidence", "code")
        if commit and shutil.which("git"):
            ok = subprocess.run(["git", "-C", code_dir, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"],
                                capture_output=True, text=True)
            if ok.returncode == 0:
                ls = subprocess.run(["git", "-C", code_dir, "ls-tree", "-r", "-z", "--name-only", commit],
                                    capture_output=True, text=True)
                for name in [x for x in ls.stdout.split("\0") if x]:
                    parts = name.split("/")
                    if SKIP_DIRS.intersection(parts[:-1]) or os.path.splitext(name)[1].lower() not in CODE_EXT:
                        continue
                    if self.is_sealed(os.path.join(code_dir, name)):
                        continue
                    blob = subprocess.run(["git", "-C", code_dir, "show", f"{commit}:./{name}"], capture_output=True)
                    if blob.returncode or len(blob.stdout) > MAX_CODE:
                        continue
                    self.put_bytes(blob.stdout, os.path.join(dest, *parts), f"git:{commit}:{name}")
                return f"the code at commit {commit}"
        for dirpath, dirnames, filenames in os.walk(code_dir):
            dirnames[:] = sorted(x for x in dirnames if x not in SKIP_DIRS)
            for n in sorted(filenames):
                p = os.path.join(dirpath, n)
                if os.path.splitext(n)[1].lower() in CODE_EXT:
                    self.copy_file(p, os.path.join(dest, *rel(code_dir, p).split("/")), MAX_CODE)
        return "the working tree of the code folder (the best's commit was not found in it)"


def split_front(text):
    """(fields, body) of a card: its front-matter fields (`title:`, `id:`, ...) and the text after them."""
    text = text or ""
    m = re.match(r"\ufeff?---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not m:
        return {}, text
    fields = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t", "#")):
            k, v = line.split(":", 1)
            fields[k.strip()] = v.strip().strip("\"'")
    return fields, text[m.end():]


def card_title(text):
    """The card's title: its front-matter `title:`, else its first heading."""
    fields, body = split_front(text)
    if fields.get("title"):
        return fields["title"]
    m = re.search(r"(?m)^#\s+(.+?)\s*$", body)
    return re.sub(r"^(Idea( card)?|Card)\s*[:\-]\s*", "", m.group(1)).strip() if m else ""


SUMMARY_SECTIONS = ("hypothesis", "idea", "summary", "motivation", "mechanism")


def card_summary(text, limit=1600):
    """The card's idea in prose: its Hypothesis section (else Idea, Summary, Motivation, Mechanism), else its first
    prose paragraphs; without headings, field lines or lists, and cut at a sentence end."""
    _, body = split_front(text)
    secs, name = {}, None
    for line in body.splitlines():
        m = re.match(r"#{2,3}\s+(.*\S)\s*$", line)
        if m:
            name = m.group(1).strip().lower()
            continue
        if name is not None:
            secs.setdefault(name, []).append(line)
    blocks = []
    for want in SUMMARY_SECTIONS:
        hit = next((v for k, v in secs.items() if k == want), None)
        if hit:
            blocks = re.split(r"\n\s*\n", "\n".join(hit))
            break
    if not blocks:
        blocks = re.split(r"\n\s*\n", body)
    out = []
    for block in blocks:
        b = block.strip()
        if not b or b.startswith("#") or re.match(r"^[A-Za-z_ ]{2,30}:\s", b) or b.startswith(("-", "*", "|")):
            continue
        out.append(re.sub(r"\s+", " ", b))
        if sum(len(x) for x in out) > limit:
            break
    text = "\n\n".join(out)
    if len(text) > limit:
        cut = text[:limit]
        end = max(cut.rfind(". "), cut.rfind(".\n"))
        text = cut[:end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0] + " ..."
    return text


def read_text(p):
    try:
        return S.read(p)
    except OSError:
        return ""


def rebuttal_results(cfg, st):
    """(paper folder, round file, results path) of every done rebuttal task of the session's papers."""
    out = []
    for paper in st["review"].get("papers") or []:
        rdir = os.path.join(S.resolve(cfg, paper), "reviews")
        if not os.path.isdir(rdir):
            continue
        for rnd in sorted(os.listdir(rdir)):
            plan = os.path.join(rdir, rnd, "rebuttal-plan.json")
            try:
                rec = S.read_json(plan, None)
            except ValueError:
                rec = None
            for t in (rec or {}).get("tasks") or []:
                if isinstance(t, dict) and t.get("results"):
                    out.append((paper, plan, t["results"], t))
    return out


def export(d, st, cfg, ws):
    """Write <ws>/evidence/ and <ws>/brief.md from the session's records. Returns the manifest."""
    root = cfg["root"]
    try:
        card_json = S.read_json(SD.path(root, "task_card.json"), None) or {}
    except ValueError:
        card_json = {}
    sealed = list(card_json.get("sealed") or [])
    ex = Exporter(root, ws, sealed)
    if os.path.isdir(os.path.join(ws, "evidence")):
        shutil.rmtree(os.path.join(ws, "evidence"))
    best = st.get("best") or {}
    ev = os.path.join(ws, "evidence")

    task_card = os.path.join(d, S.CARD)
    if os.path.isfile(task_card):
        ex.copy_file(task_card, os.path.join(ev, "task_card.md"))
    nb = S.resolve(cfg, cfg["paths"].get("notebook") or "research/notebook.md")
    if os.path.isfile(nb):
        ex.copy_file(nb, os.path.join(ev, "notebook.md"))

    # the runs: baseline, the best, ablations, refinements, the rebuttal results
    groups = {}
    for key, folder in (("baseline", st["baseline"].get("experiments")), ("best", best.get("experiments"))):
        if folder:
            groups.setdefault(key, []).append(folder)
    for h in st.get("best_history") or []:
        if h.get("experiments"):
            groups.setdefault("earlier best", []).append(h["experiments"])
    for lab in (st.get("ablation") or {}).get("labels") or []:
        if lab.get("experiments"):
            groups.setdefault("ablation", []).append(lab["experiments"])
    for rf in st.get("refines") or []:
        if rf.get("experiments"):
            groups.setdefault("refinement", []).append(rf["experiments"])
    for iid, x in st["ideas"].items():
        labels = x.get("labels") or {}
        for lab in [y for v in (labels.values() if isinstance(labels, dict) else [labels]) for y in v or []]:
            if isinstance(lab, dict) and lab.get("experiments"):
                groups.setdefault("idea runs", []).append(lab["experiments"])
    rebuttals = rebuttal_results(cfg, st)
    for _, _, res, _ in rebuttals:
        groups.setdefault("rebuttal", []).append(res)
    if st["baseline"].get("sota"):
        groups.setdefault("sota", []).append(st["baseline"]["sota"])
    seen = set()
    for g in groups.values():
        for folder in g:
            if folder in seen:
                continue
            seen.add(folder)
            ex.copy_tree(folder)

    # ideas, cards, hypotheses, novelty references
    ideas = {}
    for iid, x in st["ideas"].items():
        cp = S.resolve(cfg, x.get("card")) if x.get("card") else None
        if cp and os.path.isfile(cp):
            ex.copy_file(cp, os.path.join(ev, "cards", f"{iid}.md"))
        nov = x.get("novelty")
        if isinstance(nov, dict):
            S.write_json(os.path.join(ev, "novelty", f"{iid}.json"), nov)
            ex.files.append({"path": f"evidence/novelty/{iid}.json", "from": f"state: ideas.{iid}.novelty"})
        ideas[iid] = {k: x.get(k) for k in ("source", "round", "novelty_score", "evolved_from", "dropped", "labels")}
        ideas[iid]["final_label"] = S.final_label(x)
        ideas[iid]["hypotheses"] = x.get("hypotheses") or []
    best_card = S.resolve(cfg, best["card"]) if best.get("card") else None
    if best_card and os.path.isfile(best_card) and best.get("idea") and \
            os.path.realpath(best_card) != os.path.realpath(S.resolve(cfg, (st["ideas"].get(best["idea"]) or {})
                                                                   .get("card") or best_card)):
        ex.copy_file(best_card, os.path.join(ev, "cards", best_card_name(best)))
    S.write_json(os.path.join(ev, "ideas.json"), {"best": best, "best_history": st.get("best_history") or [],
                                                   "refines": st.get("refines") or [], "ideas": ideas})
    S.write_json(os.path.join(ev, "hypotheses.json"),
                 {iid: x["hypotheses"] for iid, x in ideas.items() if x["hypotheses"]})
    ex.files += [{"path": "evidence/ideas.json", "from": "state.json"},
                 {"path": "evidence/hypotheses.json", "from": "state.json (researchrsi hyp list)"}]

    # reviews of earlier versions (a revision reads what the reviewers asked)
    for paper in st["review"].get("papers") or []:
        rdir = os.path.join(S.resolve(cfg, paper), "reviews")
        if os.path.isdir(rdir):
            for dirpath, _, filenames in os.walk(rdir):
                for n in sorted(filenames):
                    if n.endswith(".json"):
                        p = os.path.join(dirpath, n)
                        ex.copy_file(p, os.path.join(ev, "reviews", *rel(root, p).split("/")))

    code_dir = S.resolve(cfg, cfg["paths"].get("code")) if cfg["paths"].get("code") else None
    if code_dir is None and os.path.isdir(os.path.join(root, ".git")):
        code_dir = root   # no code folder set: the project itself is the code, at the best's commit
    code_note = ex.copy_code(code_dir, best.get("commit"))
    write_brief(ws, d, st, cfg, groups, rebuttals, code_note)
    manifest = {"exported": now(), "session": rel(root, d), "stage": st["stage"], "best": best,
                "code": code_note, "sealed_not_exported": sealed, "files": ex.files, "skipped": ex.skipped,
                "bytes": ex.total}
    S.write_json(os.path.join(ev, "manifest.json"), manifest)
    return manifest


def best_card_name(best):
    """The file name of the best's own card in evidence/cards/ when a refinement gave it a card of its own."""
    return f"{best.get('idea')}-v{best.get('version', 0)}.md"


def best_card_text(ws, best):
    """The exported card of the best: its own card when it has one, else its idea's card."""
    cards = os.path.join(ws, "evidence", "cards")
    return read_text(os.path.join(cards, best_card_name(best))) or read_text(os.path.join(cards, f"{best.get('idea')}.md"))


def write_brief(ws, d, st, cfg, groups, rebuttals, code_note):
    best = st.get("best") or {}
    bid = best.get("idea")
    card_rel = f"evidence/cards/{bid}.md"
    if os.path.isfile(os.path.join(ws, "evidence", "cards", best_card_name(best))):
        card_rel = f"evidence/cards/{best_card_name(best)}"
    card = read_text(S.resolve(cfg, best["card"])) if best.get("card") else ""
    if not card and bid and st["ideas"].get(bid, {}).get("card"):
        card = read_text(S.resolve(cfg, st["ideas"][bid]["card"]))
    title = card_title(card) or st.get("slug") or "Working title"
    hyps = (st["ideas"].get(bid) or {}).get("hypotheses") or []

    def ev_path(p):
        r = rel(cfg["root"], S.resolve(cfg, p))
        return "evidence/results/" + (r if not r.startswith("..") else "external/" + os.path.basename(p))

    L = ["# Brief for the paper", "",
         "Written by ResearchRSI from a finished research loop. Everything under evidence/ was registered by the loop's "
         "commands; evidence/manifest.json lists each file with its source and hash.", "",
         "## Working title", "", title, "",
         "## The idea in one paragraph", "",
         f"The problem: {st.get('problem') or 'see evidence/task_card.md'}. The selected method is idea {bid} "
         f"(card {card_rel}, version {best.get('version', 0)}, commit {best.get('commit') or '-'}).", "",
         card_summary(card) or "See the card.", "",
         "## What we want to claim", "",
         "(From the hypothesis ledger of the selected idea, evidence/hypotheses.json. Claim only what the files show.)"]
    sup = [h for h in hyps if h.get("status") == "supported"]
    for h in sup:
        L.append(f"- {h.get('id')}: {h.get('statement') or ''} (supported; evidence: {h.get('evidence') or '-'})")
    if not sup:
        L.append("- The selected method against the reproduced baseline on the primary metric of the task card, with "
                 "the paired comparison in the best's analysis/compare.json.")
    L += ["", "## Where the results live", ""]
    names = {"best": "the selected method's runs; final/ holds the sealed test scores (scored once, after selection "
                     "on validation)",
             "baseline": "the reproduced baseline (its final/ holds its sealed test score)",
             "earlier best": "earlier versions of the best method", "ablation": "the ablations of the best method",
             "refinement": "refinements, kept or discarded (evidence/ideas.json says which)",
             "idea runs": "every other idea's runs, Good or Bad (evidence/ideas.json has the labels)",
             "rebuttal": "supplementary experiments the reviewers asked for", "sota": "the original SOTA result of G"}
    for key, folders in groups.items():
        for f in dict.fromkeys(folders):
            L.append(f"- {ev_path(f)}: {names.get(key, key)}")
    L += ["- evidence/ideas.json and evidence/hypotheses.json: every idea, its labels, and each hypothesis as "
          "supported, refuted or open with the file that settles it",
          "- evidence/notebook.md: the lab notebook (findings, failures, mechanisms)",
          f"- evidence/code/: {code_note}; the method section describes this code, no more and no less",
          "- evidence/task_card.md: the task, the data and splits, the primary metric and the protocol",
          "- evidence/reviews/: reviews of earlier versions of this paper, when there are any", "",
          "## Must-cite work", "",
          "- The method we build on (G), named in evidence/task_card.md, and the baseline's paper.",
          "- The closest prior work of each idea, in evidence/novelty/.", "",
          "## Anything to avoid", "",
          "- Selection used validation scores only. The test scores in final/ were computed once afterwards; never "
          "describe a test score as tuned or selected.",
          "- Gains are stated against the reproduced baseline and the original SOTA result as measured."]
    ref = [h for h in hyps if h.get("status") == "refuted"]
    for h in ref:
        L.append(f"- {h.get('id')} was refuted ({h.get('statement') or ''}); report it as refuted, never as a "
                 "finding.")
    if rebuttals:
        L.append("- The rebuttal results answer the reviews in evidence/reviews/; say which concern each one answers.")
    S.write(os.path.join(ws, "brief.md"), "\n".join(L).rstrip() + "\n")


# ---------------------------------------------------------------- the ScientistCrew workspace

def kit_template(ws, cfg):
    """A ScientistCrew template folder for the session's format inside the workspace; returns the toml value."""
    from . import paper as P
    fmt = cfg["paper_format"]
    how = TEMPLATE_OF.get(fmt)
    if how is None:
        S.die(f"ScientistCrew has no template for the paper format {fmt!r}; use the built-in drafter "
              "(`researchrsi paper writer --set builtin`)")
    if how != "kit":
        return how
    v = P.venue(fmt)
    kd = P.kit_dir(fmt, P.kit_cache())
    if kd is None:
        S.die(f"the {fmt} style files are not in the kit cache: `researchrsi paper kit --fetch {fmt}` first")
    tdir = os.path.join(ws, "template")
    os.makedirs(tdir, exist_ok=True)
    for fname in v["kit"]["fetch"]["files"]:
        shutil.copy2(os.path.join(kd, fname), os.path.join(tdir, fname))
    bst = v["bibstyle"]
    S.write(os.path.join(tdir, "main.tex"), "\n".join([
        "\\documentclass{article}", f"\\usepackage{{{bst},times}}", "\\input{math_commands.tex}",
        "\\makeatletter\\@ifpackageloaded{natbib}{}{\\usepackage[numbers,sort&compress]{natbib}}\\makeatother",
        "\\usepackage{graphicx}", "\\usepackage{booktabs}", "\\usepackage{amsmath}", "\\usepackage{amssymb}",
        "\\usepackage{xcolor}",
        "\\makeatletter\\@ifpackageloaded{hyperref}{}{\\usepackage[hidelinks]{hyperref}}\\makeatother", "",
        "\\title{%%TITLE%%}", "\\author{%%AUTHORS%% \\\\ %%AFFILIATION%%}", "%%MODE%%", "",
        "\\begin{document}", "\\maketitle", "", "\\begin{abstract}", "%%ABSTRACT%%", "\\end{abstract}", "",
        "%%BODY%%", "", f"\\bibliographystyle{{{bst}}}", "\\bibliography{refs}", "", "\\end{document}", ""]))
    return "template"


def sc(bin_, ws, *args, capture=True, timeout=None):
    return subprocess.run([bin_, *args], cwd=ws, env=sub_env(), text=True, capture_output=capture, timeout=timeout)


def init_workspace(bin_, ws, cfg, a, title):
    from . import paper as P
    tpl = kit_template(ws, cfg)
    v = P.venue(cfg["paper_format"])
    args = ["init", "--yes", "--venue", tpl, "--title", title, "--preset", a.preset, "--mode", a.mode,
            "--page-limit", str(v["page_limit"]), "--venue-text", f"{v['conf']} {v['year']}"]
    if a.authors:
        args += ["--authors", a.authors]
    r = sc(bin_, ws, *args)
    if r.returncode:
        S.die("scientistcrew init failed:\n" + (r.stdout + r.stderr).strip()[-2000:])
    conf = CONFERENCE_OF.get(cfg["paper_format"])
    toml = os.path.join(ws, "scientistcrew.toml")
    if conf and os.path.isfile(toml):   # the venue study reads recent papers of the target conference
        S.write(toml, re.sub(r'(?m)^conference = ""', f'conference = "{conf}"', S.read(toml), count=1))
    return r.stdout


KEY_RESULTS = ("verdicts.json", "compare.json")


def key_results(manifest):
    """The results files behind the paper, as project paths (as the built-in drafter lists them): each exported
    folder's analysis verdicts and compare file, else the exported result folders themselves. Never every file: an
    export holds thousands of run records."""
    files = [f for f in manifest.get("files") or [] if f["path"].startswith("evidence/results/")]
    keys = [f["from"] for f in files if os.path.basename(f["path"]) in KEY_RESULTS]
    if keys:
        return list(dict.fromkeys(keys))
    folders = [os.path.dirname(f["from"]) or f["from"] for f in files]
    return sorted(set(folders))[:200]


def tex_title(main_tex):
    """The paper's title as ScientistCrew set it in main.tex (it may differ from the working title of the brief)."""
    m = re.search(r"\\title\{((?:[^{}]|\{[^{}]*\})*)\}", read_text(main_tex))
    if not m:
        return ""
    t = re.sub(r"\\\\|\\thanks\{[^}]*\}", " ", m.group(1))
    t = re.sub(r"\\[A-Za-z]+\s*", "", t).replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", t).strip()


def package(d, st, cfg, ws, name, bin_=None, build=False):
    """paper.json and <name>.pdf in <ws>/paper, for `researchrsi paper register`."""
    paper = os.path.join(ws, "paper")
    if build:
        r = sc(bin_ or scientistcrew_bin(), ws, "build")
        if r.returncode:
            S.die("scientistcrew build failed:\n" + (r.stdout + r.stderr).strip()[-2000:])
    pdf = os.path.join(paper, "main.pdf")
    if not os.path.isfile(pdf):
        S.die(f"ScientistCrew left no PDF at {pdf}")
    shutil.copy2(pdf, os.path.join(paper, f"{name}.pdf"))
    old = {}
    try:
        old = S.read_json(os.path.join(paper, "paper.json"), None) or {}
    except ValueError:
        old = {}
    manifest = S.read_json(os.path.join(ws, "evidence", "manifest.json"), {}) or {}
    best = st.get("best") or {}
    meta = dict(old, name=name, format=cfg["paper_format"], writer="scientistcrew",
                title=tex_title(os.path.join(paper, "main.tex")) or old.get("title") or
                card_title(best_card_text(ws, best)),
                best={"idea": best.get("idea"), "version": best.get("version"), "commit": best.get("commit")},
                results=key_results(manifest),
                template=("ScientistCrew, with the style files of ResearchRSI's " + cfg["paper_format"] + " kit"
                          if TEMPLATE_OF.get(cfg["paper_format"]) == "kit" else "ScientistCrew's default template"),
                packaged=now())
    S.write_json(os.path.join(paper, "paper.json"), meta)
    return meta


def gate_problems(paper, cfg, d):
    """What `researchrsi paper register` refuses for a ScientistCrew paper: an unfinished run, numbers that do not
    recompute (`scientistcrew check`, PaperAnchor), or a PDF older than the paper's .tex files."""
    P = []
    ws = os.path.dirname(os.path.abspath(paper))
    root = cfg.get("root") or os.getcwd()
    if not os.path.isfile(os.path.join(ws, "scientistcrew.toml")):
        return [f"{rel(root, paper)} is not the paper/ folder of a ScientistCrew workspace"]
    rec = read_status(d, rel(root, ws))
    if rec.get("status") not in ("done", "revised"):
        P.append(f"ScientistCrew has not finished in {rel(root, ws)} (status {rec.get('status') or 'unknown'}): "
                 f"`researchrsi paper write --dir {rel(root, ws)}`")
    try:
        scst = S.read_json(os.path.join(ws, ".scientistcrew", "state.json"), None) or {}
    except ValueError:
        scst = {}
    open_ = [n for n, x in (scst.get("stages") or {}).items() if (x or {}).get("status") not in ("done", "skipped")]
    if open_:
        P.append(f"ScientistCrew stages not finished: {', '.join(open_[:6])}")
    bin_ = scientistcrew_bin()
    if not bin_:
        P.append(f"the `scientistcrew` command is not on PATH, so PaperAnchor cannot recheck the numbers ({INSTALL})")
    else:
        r = sc(bin_, ws, "check")
        if r.returncode:
            tail = "\n    ".join((r.stdout + r.stderr).strip().splitlines()[-8:])
            P.append("numbers that do not recompute (`scientistcrew check`, PaperAnchor):\n    " + tail)
    try:
        meta = S.read_json(os.path.join(paper, "paper.json"), None) or {}
    except ValueError:
        meta = {}
    pdf = os.path.join(paper, f"{meta.get('name')}.pdf")
    texs = [os.path.join(dp, n) for dp, dn, fn in os.walk(paper) for n in fn
            if n.endswith(".tex") and "reviews" not in os.path.relpath(dp, paper).split(os.sep)
            and "build" not in os.path.relpath(dp, paper).split(os.sep)]
    if os.path.isfile(pdf) and texs and max(os.path.getmtime(t) for t in texs) > os.path.getmtime(pdf) + 1:
        P.append(f"the PDF is older than the paper's .tex files: `researchrsi paper write --dir {rel(root, ws)} --package`")
    return P


# ---------------------------------------------------------------- commands

def default_name(st):
    return re.sub(r"[^A-Za-z0-9_-]+", "-", st.get("slug") or "paper").strip("-") or "paper"


def copy_workspace(src, dst):
    def ignore(dirpath, names):
        r = os.path.relpath(dirpath, src).replace(os.sep, "/")
        out = {"__pycache__"}
        if r == "paper":
            out |= {"reviews", "build"}
        if r == ".scientistcrew":
            out |= {"quarantine"}
        return out & set(names)
    shutil.copytree(src, dst, ignore=ignore, symlinks=True)


WRITE_STAGES = ("draft", "review", "audit")


def need_writable(st):
    """`paper write` works from the draft stage on, and on a finished session: one that is done, or stopped in a
    writing stage. A workspace written then is not registered (`researchrsi paper register` keeps its own stage
    check), so writing it neither resumes the session nor changes its paper."""
    if st["stage"] in WRITE_STAGES or st["stage"] == "done":
        return
    if st["stage"] == "stopped" and S.stopped_from(st) in WRITE_STAGES:
        return
    S.need_stage(st, *WRITE_STAGES)


def cmd_write(a):
    d, st, cfg = S.load(a.session)
    need_writable(st)
    root = cfg["root"]
    ws = S.resolve(cfg, a.dir)
    ws_rel = rel(root, ws)
    if os.path.realpath(ws) == os.path.realpath(root) or os.path.realpath(root).startswith(os.path.realpath(ws)):
        S.die("the workspace must be a new folder inside the project, such as writer/v1")
    if a.wait is not None:
        return wait(d, ws_rel, a.wait)
    rec = read_status(d, ws_rel)
    if rec.get("status") == "running" and alive(rec.get("pid")) and rec.get("pid") != os.getpid():
        S.die(f"ScientistCrew is already running in {ws_rel} (pid {rec['pid']}): "
              f"`researchrsi paper write --dir {ws_rel} --wait 9`")
    bin_ = scientistcrew_bin()
    if not bin_:
        S.die(f"the `scientistcrew` command is not on PATH ({INSTALL}); without it the built-in drafter writes the "
              "paper (`researchrsi paper writer --set builtin`)")
    if not st.get("best"):
        S.die("no best idea is selected yet: the paper is written after `researchrsi select`")
    name = a.name or default_name(st)
    if a.detach:
        return detach(a, d, ws_rel)
    if a.package:
        if not os.path.isfile(os.path.join(ws, "scientistcrew.toml")):
            S.die(f"{ws_rel} is not a ScientistCrew workspace")
        meta = package(d, st, cfg, ws, name, bin_, build=True)
        write_status(d, ws_rel, status="revised" if rec.get("status") in ("revised", "copied") else
                     rec.get("status") or "done", packaged=now())
        print(f"packaged {ws_rel}/paper ({meta['name']}.pdf); register it with "
              f"`researchrsi paper register --dir {ws_rel}/paper`")
        return 0
    fresh = not os.path.isfile(os.path.join(ws, "scientistcrew.toml"))
    if a.src:
        old = S.resolve(cfg, a.src)
        if not os.path.isfile(os.path.join(old, "scientistcrew.toml")):
            S.die(f"{a.src} is not a ScientistCrew workspace")
        if os.path.exists(ws):
            S.die(f"{ws_rel} exists; a revision goes into a new folder")
        copy_workspace(old, ws)
        man = export(d, st, cfg, ws)
        r = sc(bin_, ws, "lock")
        if r.returncode:
            S.die("scientistcrew lock failed:\n" + (r.stdout + r.stderr).strip()[-2000:])
        write_status(d, ws_rel, status="copied", source=rel(root, old), exported=len(man["files"]))
        S.log(d, st, f"writer: {ws_rel} copied from {rel(root, old)} with {len(man['files'])} evidence files")
        S.save(d, st)
        print(f"copied {rel(root, old)} to {ws_rel} and exported {len(man['files'])} evidence files (data lock taken "
              "again)")
        if not a.rerun_from:
            print(f"next: the paper-enhancer edits {ws_rel}/paper/*.tex (a recipe in paper/sources.py for each new "
                  f"number; `scientistcrew check` in {ws_rel} recomputes them), then "
                  f"`researchrsi paper write --dir {ws_rel} --package` and `researchrsi paper register --dir {ws_rel}/paper`")
            return 0
    elif fresh:
        if os.path.isdir(ws) and os.listdir(ws):
            S.die(f"{ws_rel} is not empty and holds no ScientistCrew run; choose a new folder")
        os.makedirs(ws, exist_ok=True)
        man = export(d, st, cfg, ws)
        title = a.title or card_title(best_card_text(ws, st["best"])) or name
        init_workspace(bin_, ws, cfg, a, title)
        S.log(d, st, f"writer: ScientistCrew workspace {ws_rel} with {len(man['files'])} evidence files")
        S.save(d, st)
        print(f"exported {len(man['files'])} evidence files into {ws_rel}/evidence and wrote {ws_rel}/brief.md")
    write_status(d, ws_rel, status="running", pid=os.getpid(), started=now(), name=name)
    cmd = ["run"]
    if a.rerun_from:
        cmd += ["--from", a.rerun_from]
    if a.pause_at:
        cmd += ["--pause-at", a.pause_at]
    print(f"running ScientistCrew in {ws_rel}: scientistcrew {' '.join(cmd)} (its log: {ws_rel}/.scientistcrew/run.log)",
          flush=True)
    try:
        r = subprocess.run([bin_, *cmd], cwd=ws, env=sub_env())
    except KeyboardInterrupt:
        write_status(d, ws_rel, status="stopped", pid=None)
        raise
    if r.returncode:
        write_status(d, ws_rel, status="failed", pid=None, rc=r.returncode)
        S.die(f"ScientistCrew stopped with exit {r.returncode}; see {ws_rel}/.scientistcrew/run.log and "
              f"`scientistcrew status` in {ws_rel}. `researchrsi paper write --dir {ws_rel}` resumes it")
    if a.pause_at:
        write_status(d, ws_rel, status="paused", pid=None, at=a.pause_at)
        print(f"paused after {a.pause_at}; `researchrsi paper write --dir {ws_rel}` goes on")
        return 0
    meta = package(d, st, cfg, ws, name, bin_)
    write_status(d, ws_rel, status="done", pid=None, finished=now())
    d2, st2, _ = S.load(a.session)
    S.log(d2, st2, f"writer: ScientistCrew finished {ws_rel}/paper ({meta['name']}.pdf)")
    S.save(d2, st2)
    print(f"ScientistCrew wrote {ws_rel}/paper/{meta['name']}.pdf; register it with "
          f"`researchrsi paper register --dir {ws_rel}/paper`")
    return 0


def detach(a, d, ws_rel):
    argv = [sys.executable, "-m", "gs.cli", "paper", "write", "--dir", a.dir, "--preset", a.preset, "--mode", a.mode]
    for opt, val in (("--session", a.session), ("--from", a.src), ("--rerun-from", a.rerun_from),
                     ("--pause-at", a.pause_at), ("--name", a.name), ("--title", a.title), ("--authors", a.authors)):
        if val:
            argv += [opt, val]
    log = log_path(d, ws_rel)
    os.makedirs(os.path.dirname(log), exist_ok=True)
    plugin = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONPATH=plugin + os.pathsep + os.environ.get("PYTHONPATH", ""))
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"\n== {now()} researchrsi paper write (detached)\n")
        f.flush()
        p = subprocess.Popen(argv, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                             start_new_session=(os.name != "nt"))
    write_status(d, ws_rel, status="running", pid=p.pid, started=now(), log=rel(os.path.dirname(d), log))
    print(f"ScientistCrew started in the background (pid {p.pid}); log {log}. "
          f"`researchrsi paper write --dir {ws_rel} --wait 9` waits for it (at most 9 minutes per call)")
    return 0


def tail(p, n=12):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError:
        return ""


def wait(d, ws_rel, minutes):
    deadline = time.time() + max(0.0, minutes) * 60
    while True:
        rec = read_status(d, ws_rel)
        running = rec.get("status") == "running" and alive(rec.get("pid"))
        if not running or time.time() >= deadline:
            break
        time.sleep(min(15.0, max(0.5, deadline - time.time())))
    status = rec.get("status") or "not started"
    if status == "running" and not alive(rec.get("pid")):
        status = "failed"
        write_status(d, ws_rel, status="failed", pid=None, why="the writer process ended without a status")
    log = tail(log_path(d, ws_rel))
    if log:
        print(log.rstrip())
    print(f"ScientistCrew in {ws_rel}: {status}")
    if status in ("done", "paused", "copied", "revised"):
        if status == "done":
            print(f"register it with `researchrsi paper register --dir {ws_rel}/paper`")
        return 0
    return EXIT_RUNNING if status == "running" else 1


def cmd_writer(a):
    d, st, cfg = S.load(a.session)
    if a.set:
        cfg["writer"] = a.set
        S.write_json(os.path.join(d, "config.json"), cfg)
        S.log(d, st, f"writer set to {a.set}")
        S.save(d, st)
    w, notice = resolve(cfg)
    print(f"writer: {w} (config {cfg.get('writer') or 'builtin, a session made before the writer option'}; "
          f"scientistcrew {'at ' + scientistcrew_bin() if scientistcrew_bin() else 'not on PATH'})")
    if notice:
        print(f"note: {notice}")
    return 0


def add_parsers(ps, common):
    p = ps.add_parser("write", parents=[common], help="write the paper with ScientistCrew from the session's evidence")
    p.add_argument("--dir", required=True, help="the ScientistCrew workspace, a new folder such as writer/v1")
    p.add_argument("--from", dest="src", help="revision: copy this earlier workspace and export the evidence again")
    p.add_argument("--rerun-from", dest="rerun_from", metavar="STAGE",
                   help="ScientistCrew stage to rerun from (with --from: its teams redo the paper from there)")
    p.add_argument("--pause-at", dest="pause_at", metavar="STAGE", help="stop ScientistCrew after this stage")
    p.add_argument("--package", action="store_true", help="rebuild and package the paper only (after hand edits)")
    p.add_argument("--detach", action="store_true", help="run in the background and return at once")
    p.add_argument("--wait", type=float, metavar="MIN", help="wait up to MIN minutes for a detached run")
    p.add_argument("--preset", default="standard", choices=("lite", "standard", "max"))
    p.add_argument("--mode", default="review", choices=("review", "final"))
    p.add_argument("--name", help="the PDF's name (default: the session's slug)")
    p.add_argument("--title", default="")
    p.add_argument("--authors", default="", help="comma-separated (review mode prints them anonymized)")
    p.set_defaults(fn=cmd_write)
    p = ps.add_parser("writer", parents=[common], help="which paper writer the session uses (ScientistCrew or built-in)")
    p.add_argument("--set", choices=WRITERS)
    p.set_defaults(fn=cmd_writer)
