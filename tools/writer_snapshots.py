"""Snapshots of a ScientistCrew paper as it formed, one folder per accepted stage, rebuilt after the run from the
stage history ScientistCrew keeps (.scientistcrew/history.git, one commit per accepted stage) and its event log.

For each history commit it writes <out>/NN_<stage>/ with
  tree/      paper/ and the run's notes exactly as the commit holds them
  main.pdf   the commit's own PDF when it has one, else the snapshot compiled with tectonic (when it builds)
  pages/     page renders (PNG, PyMuPDF)
  tex/       the section text (.tex) at that point
  meta.json  stage, agents and models, wall time, output tokens, PaperAnchor counts, page count, log lines
  NOTE.md    a short note: what changed, which agents did it, PaperAnchor counts at that point

Nothing in the workspace is changed: every file is read with `git show` / `git archive` from the history repository.

Run: python tools/writer_snapshots.py WORKSPACE OUT [--tectonic PATH] [--dpi 110]
"""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

NUM_TAG = re.compile(r"\\src\{([^}]*)\}")


def git(ws, *args, binary=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_DIR=str(ws / ".scientistcrew" / "history.git"), GIT_WORK_TREE=str(ws))
    r = subprocess.run(["git", *args], cwd=ws, env=env, capture_output=True, text=not binary)
    if r.returncode:
        raise SystemExit(f"git {' '.join(args)} failed: {r.stderr if not binary else r.stderr.decode()}")
    return r.stdout


def history(ws):
    out = git(ws, "log", "--reverse", "--format=%h%x1f%s%x1f%ct%x1f%(trailers:key=ScientistCrew-Stage,valueonly)%x1e")
    recs = []
    for rec in out.split("\x1e"):
        p = rec.strip().split("\x1f")
        if len(p) >= 4:
            recs.append({"id": p[0], "subject": p[1], "time": int(p[2]), "stage": p[3].strip()})
    return recs


def events(ws):
    p = ws / ".scientistcrew" / "events.jsonl"
    out = []
    if p.is_file():
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def runlog_blocks(ws):
    """run.log split into its stage blocks: [(header, [lines])] in file order. A block starts with '== stage'."""
    p = ws / ".scientistcrew" / "run.log"
    blocks = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines() if p.is_file() else []:
        if line.startswith("== "):
            blocks.append((line, []))
        elif blocks:
            blocks[-1][1].append(line)
        elif line.strip():
            blocks.append(("", [line]))
    return blocks


def extract(ws, cid, dest):
    data = git(ws, "archive", "--format=tar", cid, binary=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(dest, filter="data")


def compile_pdf(paper, tectonic):
    """Compile a copy of paper/ with tectonic; returns the PDF path or None."""
    if not tectonic or not (paper / "main.tex").is_file():
        return None
    tmp = Path(tempfile.mkdtemp(prefix="sc-snap-"))
    try:
        work = tmp / "paper"
        shutil.copytree(paper, work)
        # a section the writers have not reached yet is compiled as an empty file (else TeX finds a namesake
        # in its own tree, such as abstract.tex, and stops)
        for name in re.findall(r"^\s*\\input\{([^}]+)\}", (work / "main.tex").read_text(errors="replace"), re.M):
            f = work / (name if name.endswith(".tex") else name + ".tex")
            if not f.exists():
                f.write_text("")
        r = subprocess.run([tectonic, "-X", "compile", "--keep-intermediates", "main.tex"], cwd=work,
                           capture_output=True, text=True, timeout=600)
        pdf = work / "main.pdf"
        if pdf.is_file():
            out = paper.parent.parent / "main.pdf"
            shutil.copy2(pdf, out)
            return out
        (paper.parent.parent / "build_error.txt").write_text((r.stdout + r.stderr)[-6000:])
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def render(pdf, outdir, dpi):
    import pymupdf
    outdir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(str(pdf))
    for k, page in enumerate(doc):
        page.get_pixmap(dpi=dpi).save(str(outdir / f"page-{k + 1:02d}.png"))
    return doc.page_count


def tags(texdir):
    n, keys = 0, set()
    for p in sorted(texdir.glob("*.tex")):
        for m in NUM_TAG.finditer(p.read_text(encoding="utf-8", errors="replace")):
            n += 1
            keys.add(m.group(1))
    return n, len(keys)


def word_count(texdir):
    words = 0
    for p in sorted(texdir.glob("*.tex")):
        t = p.read_text(encoding="utf-8", errors="replace")
        t = re.sub(r"(?m)%.*$", "", t)
        t = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", " ", t)
        words += len(re.findall(r"[A-Za-z]{2,}", t))
    return words


def read_json(p):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def stage_usage(ws, cid):
    try:
        st = json.loads(git(ws, "show", f"{cid}:.scientistcrew/state.json"))
    except (SystemExit, ValueError):
        return {}, {}
    return st.get("stages") or {}, st.get("usage") or {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ws")
    ap.add_argument("out")
    ap.add_argument("--tectonic", default=shutil.which("tectonic"))
    ap.add_argument("--dpi", type=int, default=110)
    a = ap.parse_args()
    ws, out = Path(a.ws).resolve(), Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    evs = events(ws)
    t0 = next((e["t"] for e in evs if e.get("ev") == "run_start"), None)
    blocks = runlog_blocks(ws)
    used_blocks = 0
    prev_pages, prev_words, prev_tags = 0, 0, 0
    index = []
    for k, c in enumerate(history(ws)):
        stage = c["stage"] or c["subject"].split(":")[0]
        d = out / f"{k:02d}_{re.sub(r'[^A-Za-z0-9_-]+', '-', stage)}"
        if d.exists():
            shutil.rmtree(d)
        tree = d / "tree"
        tree.mkdir(parents=True)
        extract(ws, c["id"], tree)
        paper = tree / "paper"
        texdir = d / "tex"
        texdir.mkdir()
        for p in sorted(paper.glob("*.tex")) if paper.is_dir() else []:
            shutil.copy2(p, texdir / p.name)
        pdf = None
        if (paper / "main.pdf").is_file():
            pdf = d / "main.pdf"
            shutil.copy2(paper / "main.pdf", pdf)
            how = "the commit's own PDF"
        else:
            pdf = compile_pdf(paper, a.tectonic)
            how = "compiled from the snapshot with tectonic" if pdf else "no PDF (does not build yet)"
        pages = render(pdf, d / "pages", a.dpi) if pdf else 0
        n_tags, n_keys = tags(texdir)
        words = word_count(texdir)
        stages, usage = stage_usage(ws, c["id"])
        srec = stages.get(stage) or {}
        sev = [e for e in evs if e.get("stage") == stage]
        tasks = [e for e in sev if e.get("ev") == "task_start"]
        agents = sorted({f"{e.get('agent')} ({e.get('model')})" for e in tasks})
        start = min((e["t"] for e in sev), default=None)
        end = max((e["t"] for e in sev if e.get("ev") in ("stage_done", "stage_end", "task_end", "stage_accept")),
                  default=None)
        # the run.log blocks that belong to this stage: the blocks named after it, in order
        lines = []
        for hdr, body in blocks:
            if re.match(rf"== {re.escape(stage)}\b", hdr):
                lines += [hdr] + body
        notes = tree / ".scientistcrew"
        src = paper / "sources.py"
        recipes = src.read_text(errors="replace").count("@source(") if src.is_file() else 0
        story = read_json(notes / "story.json")
        ledger = read_json(notes / "ledger.json")
        outline = read_json(notes / "outline.json")
        anchors = [e for e in sev if "check" in str(e.get("ev")) or "anchor" in str(e.get("ev"))]
        meta = {"n": k, "stage": stage, "commit": c["id"], "subject": c["subject"], "time": c["time"],
                "elapsed_min": round((c["time"] - t0) / 60, 1) if t0 else None,
                "stage_wall_min": round((end - start) / 60, 1) if start and end else None,
                "agents": agents, "sessions": len(tasks),
                "output_tokens": (usage.get(stage) or {}).get("output_tokens"), "usage": usage.get(stage) or {},
                "run_output_tokens": sum((u or {}).get("output_tokens") or 0 for u in usage.values()),
                "stage_record": srec, "pdf": how, "pages": pages, "words": words,
                "tagged_numbers": n_tags, "tag_keys": n_keys, "recipes": recipes,
                "ledger_claims": len(ledger.get("claims") or []), "ledger_limits": len(ledger.get("limits") or []),
                "story_title": story.get("title"), "story_framing": story.get("framing"),
                "story_insight": story.get("insight"),
                "outline_sections": [x.get("title") or x.get("id") for x in (outline.get("sections") or [])
                                     if isinstance(x, dict)], "log": lines, "anchor_events": anchors[-20:],
                "files": sorted(str(p.relative_to(tree)) for p in tree.rglob("*") if p.is_file())[:400]}
        (d / "meta.json").write_text(json.dumps(meta, indent=1))
        note = [f"# {k:02d} {stage}", "",
                f"History commit {c['id']} ({c['subject']}), {meta['elapsed_min']} min after the run started.", "",
                f"- Agents: {', '.join(agents) or 'none (code only)'}; {len(tasks)} session(s), "
                f"{meta['output_tokens'] or 0:,} output tokens (run so far {meta['run_output_tokens']:,})",
                f"- Paper: {how}; {pages} page(s) (was {prev_pages}); about {words} words of LaTeX text (was "
                f"{prev_words})",
                f"- PaperAnchor: {n_tags} tagged numbers ({n_keys} distinct recipes) in the .tex files (was "
                f"{prev_tags}); {recipes} recipes in paper/sources.py",
                f"- Notes: {meta['ledger_claims']} ledger claims, {meta['ledger_limits']} limits; storyline "
                f"{meta['story_framing'] or '-'}: {meta['story_title'] or '-'}",
                f"- Stage record: {json.dumps(srec)[:600]}"]
        (d / "NOTE.md").write_text("\n".join(note) + "\n")
        index.append({k2: meta[k2] for k2 in ("n", "stage", "commit", "elapsed_min", "pages", "words",
                                               "tagged_numbers", "recipes", "sessions", "agents")} | {"dir": d.name})
        prev_pages, prev_words, prev_tags = pages, words, n_tags
        print(f"{d.name}: {pages} pages, {words} words, {n_tags} tags ({how})", flush=True)
    (out / "index.json").write_text(json.dumps(index, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
