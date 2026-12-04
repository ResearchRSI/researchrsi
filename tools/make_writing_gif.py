"""assets/writing.gif and assets/writing.mp4: how ScientistCrew writes a paper from a finished ResearchRSI run.

Left, a terminal plays the run's own log (.scientistcrew/run.log of the writer workspace) line by line. Right, the
paper forms: the notes the early stages leave (inventory, setup facts, tests, claim ledger, storyline, outline, figure
plan) pile up as cards, then the compiled pages replace them and change stage by stage, with every number PaperAnchor
recomputes marked in brass. A slim timeline at the bottom lights up ScientistCrew's nine teams as their stages finish.

Every log line, card text and page is taken from the run: the log from run.log, the cards from the notes each stage
left, the pages from the PDF of each accepted stage (the snapshots that tools/writer_snapshots.py rebuilds from
ScientistCrew's stage history). Long lines are cut at the terminal width and end in an ellipsis; nothing is invented.
The hours of the run play in under a minute.

Run: python tools/make_writing_gif.py SNAPSHOTS WORKSPACE [--gif assets/writing.gif] [--mp4 assets/writing.mp4]
     (needs Pillow, numpy and PyMuPDF; the MP4 needs ffmpeg on PATH or --ffmpeg; fonts are in tools/fonts)
"""
import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

W, H, S = 1200, 675, 2                 # the design size; the GIF is scaled to --gif-width
GIF_FPS, MP4_FPS = 8, 20
COLORS = 128

NIGHT, TERM, TITLE, NIGHT3, RULE = "#17121F", "#0F0B16", "#231B30", "#2B2139", "#3A3048"
PARCH, PARCH2, EDGE, MIST, DIM, LILAC = "#F4EDE0", "#E9DFCC", "#CDBB93", "#A79FB4", "#7D748E", "#C3B6DD"
BRASS, BRASS_HI, BRASS_DK = "#D2AE62", "#E6CC8F", "#8F7038"
OX, OXL, PURPLE, PURPLE_L = "#B32B40", "#F0A3A9", "#4E2A84", "#B6ACD1"
INK, INK2 = "#2B2433", "#5C5168"


def font(name, px):
    return ImageFont.truetype(str(HERE / "fonts" / name), int(round(px * S)))


MONO = font("DejaVuSansMono.ttf", 10.6)
MONO_S = font("DejaVuSansMono.ttf", 10)
SERIF = font("SourceSerif4-Regular.ttf", 12)
SERIF_S = font("SourceSerif4-Regular.ttf", 11)
SERIF_I = font("SourceSerif4-Italic.ttf", 12)
SEMI = font("SourceSerif4-SemiBold.ttf", 13)
SEMI_S = font("SourceSerif4-SemiBold.ttf", 11)
HEAD = font("SourceSerif4-SemiBold.ttf", 19)
STAGEF = font("SourceSerif4-SemiBold.ttf", 16)


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) if isinstance(h, str) else h


def mix(a, b, t):
    a, b = rgb(a), rgb(b)
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def sc(*v):
    return [x * S for x in v]


# ---- ScientistCrew's teams and stages (README of ScientistCrew, "The team") ----------------------------------------
TEAMS = [("Discovery", ("scout", "experiments", "evidence", "stats")),
         ("Venue", ("venueread", "venuestyle")),
         ("Literature", ("search", "read", "library")),
         ("Story", ("ledger", "story", "outline", "notation")),
         ("Visuals", ("figplan", "figures", "critique", "tables")),
         ("Writing", ("draft", "frame", "edit", "polish")),
         ("Checking", ("audit", "citecheck", "fit")),
         ("Review", ("review0", "chair0", "revise1", "review1", "review2", "chair1", "revise2")),
         ("Finish", ("comply", "proofread", "inspect", "final", "package"))]
TEAM_OF = {s: k for k, (_, ss) in enumerate(TEAMS) for s in ss}
NICE = {"scout": "Scout reads the repository", "experiments": "Experimentalist quotes the setup",
        "evidence": "Results analyst writes recipes", "stats": "Statistician runs the tests",
        "venueread": "Venue readers study ICLR papers", "venuestyle": "Venue analyst writes the playbook",
        "search": "Searcher queries the databases", "read": "Readers card each paper",
        "library": "Librarian fetches the references", "ledger": "Cartographer builds the claim ledger",
        "story": "Four storylines compete", "outline": "Outliner plans the sections",
        "notation": "Terminologist fixes the names", "figplan": "Figure planner plans the figures",
        "figures": "Plot maker and diagram artist draw", "critique": "Figure critic sends figures back",
        "tables": "Table setter builds the tables", "draft": "Section writers draft in parallel",
        "frame": "Abstract and introduction contests", "edit": "Editor and line editors revise",
        "audit": "Claim auditor checks every claim", "citecheck": "Citation auditor checks every citation",
        "polish": "Line editors fix flagged sentences", "fit": "Typesetter fits the page limit",
        "review0": "Venue reviewers score the paper", "chair0": "Area chair writes the meta-review",
        "revise1": "Reviser answers the reviews", "review1": "Reviewers score the revision",
        "comply": "Compliance agent answers the checklist", "proofread": "Proofreaders read each section",
        "inspect": "Layout inspector checks every page", "final": "Final build and every check",
        "package": "Packager writes the bundle and report"}


# ---- inputs ---------------------------------------------------------------------------------------------------------
def read(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def read_json(p):
    try:
        return json.loads(read(p))
    except ValueError:
        return {}


def first_sentences(text, n=2):
    text = re.sub(r"`", "", text)
    out = []
    for block in re.split(r"\n\s*\n", text):
        b = block.strip()
        if not b or b.startswith(("#", "|", "Repository root")):
            continue
        b = re.sub(r"^[-*]\s+", "", re.sub(r"\s+", " ", b))
        b = re.sub(r"\*\*", "", b)
        out += re.split(r"(?<=[.;])\s+(?=[A-Z(])", b)
        if len(out) >= n:
            break
    return " ".join(out[:n])


def card_for(stage, tree, ws):
    """(title, text, figure paths): what the stage left, read from its snapshot (or, for notes the stage history does
    not keep, from the workspace's notes folder, which that stage wrote)."""
    notes, live = tree / ".scientistcrew", ws / ".scientistcrew"
    paper = tree / "paper"
    if stage == "scout":
        inv = re.sub(r"`", "", re.sub(r"\s+", " ", read(notes / "inventory.md")))
        picks = [m.group(0) for pat in (r"Selected method: [^.]*\.", r"The primary metric is [^:.]*")
                 for m in [re.search(pat, inv)] if m]
        return "Inventory", " ".join(picks) or first_sentences(inv, 2), []
    if stage == "experiments":
        facts = [x for x in read(live / "setup.md").splitlines() if x.startswith("- ")]
        f0 = re.sub(r"\s*\(`.*$", "", facts[0][2:]) if facts else ""
        return "Setup facts", f"{len(facts)} facts, each quoted from its source file. {f0}", []
    if stage == "evidence":
        src = read(paper / "sources.py")
        means = re.findall(r'means="([^"]+)"', src)
        return "Recipes", (f"{src.count('@source(')} recipes recompute numbers from the raw results. "
                           f"First: {means[0] if means else ''}."), []
    if stage == "stats":
        rows = [x for x in read(live / "stats.md").splitlines() if x.startswith("| ") and "---" not in x][1:]
        sig = sum("| significant" in x for x in rows)
        r0 = [c.strip() for c in rows[0].strip("|").split("|")] if rows else []
        return "Statistical tests", (f"{len(rows)} paired tests, {sig} significant. {r0[0]}, {r0[1]}: "
                                     f"p = {r0[3]}." if r0 else ""), []
    if stage == "venueread":
        papers = sorted((live / "venue" / "papers").glob("*.pdf")) if (live / "venue" / "papers").is_dir() else []
        head = re.search(r"^# (.+)$", read(live / "venue_style.md"), re.M)
        return "Venue study", (f"{len(papers)} recent papers read. " + (head.group(1) if head else "")), []
    if stage == "venuestyle":
        t = read(live / "venue_style.md")
        rules = [re.sub(r"\s+", " ", x[2:]) for x in re.split(r"\n(?=- )", t) if x.startswith("- ")]
        return "Venue playbook", (rules[0] if rules else first_sentences(t, 1)), []
    if stage == "search":
        pool = read_json(live / "lit" / "pool.json")
        n = len(pool) if isinstance(pool, list) else len(pool.get("papers") or pool) if pool else 0
        return "Literature search", f"{n} candidate papers returned by the bibliographic databases.", []
    if stage == "read":
        cards = list((live / "lit" / "cards").glob("*")) if (live / "lit" / "cards").is_dir() else []
        return "Reading cards", f"{len(cards)} papers carded from abstracts that code fetched.", []
    if stage == "library":
        keys = re.findall(r"^- `([^`]+)`", read(notes / "related.md") or read(live / "related.md"), re.M)
        return "Library", f"{len(set(keys))} references fetched, none typed. " + ", ".join(keys[:3]), []
    if stage == "ledger":
        led = read_json(notes / "ledger.json")
        cl = led.get("claims") or []
        c0 = next((c for c in cl if c.get("kind") != "method"), cl[0] if cl else {})
        return "Claim ledger", (f"{len(cl)} claims, {len(led.get('limits') or [])} limits. "
                                f"{c0.get('text', '')}"), []
    if stage == "story":
        st = read_json(notes / "story.json")
        return "Storyline", f"{st.get('framing', '')} wins: {st.get('title', '')}", []
    if stage == "outline":
        o = read_json(notes / "outline.json")
        secs = [s.get("title") for s in o.get("sections") or [] if isinstance(s, dict)]
        return "Outline", " / ".join(secs), []
    if stage == "notation":
        names = re.findall(r"^\| ([^|]+?) \| (?:method|baseline)", read(live / "notation.md"), re.M)
        return "Notation", "Canonical names: " + ", ".join(names[:6]), []
    if stage == "tables":
        ts = sorted((notes / "tables").glob("*.json")) if (notes / "tables").is_dir() else []
        caps = [read_json(t).get("caption") or read_json(t).get("title") or t.stem for t in ts]
        return "Tables", f"{len(ts)} tables built from recipes. " + first_sentences(str(caps[0]), 1) if caps else "", []
    if stage == "figplan":
        plan = read_json(notes / "figures" / "plan.json")
        figs = plan.get("figures") if isinstance(plan, dict) else plan
        figs = figs or []
        names = [f.get("title") or f.get("id") for f in figs if isinstance(f, dict)]
        return "Figure plan", f"{len(names)} figures: " + "; ".join(str(x) for x in names[:3]), []
    if stage in ("figures", "critique"):
        pngs = sorted((paper / "figures").glob("*.png")) if (paper / "figures").is_dir() else []
        return ("Figures" if stage == "figures" else "Figure critique"), f"{len(pngs)} figures drawn by code", pngs
    return None


def parse_log(ws):
    lines = read(ws / ".scientistcrew" / "run.log").splitlines()
    lines = [x for x in lines if x.strip()]
    return lines


DONE = re.compile(r"^\[(\S+)\s*\] (\S+) done\s*$")


def load(snapdir, ws):
    snaps = []
    for d in sorted(p for p in Path(snapdir).iterdir() if p.is_dir() and re.match(r"\d\d_", p.name)):
        m = read_json(d / "meta.json")
        m["dir"] = d
        m["pages_png"] = sorted((d / "pages").glob("page-*.png"))
        m["card"] = card_for(m["stage"], d / "tree", ws)
        m["scores"] = read_json(d / "tree" / ".scientistcrew" / "state.json").get("scores") or {}
        snaps.append(m)
    return snaps


# ---- timeline of the animation --------------------------------------------------------------------------------------
def page_sig(s):
    import hashlib
    return hashlib.sha1(b"".join(p.read_bytes() for p in s["pages_png"])).hexdigest() if s["pages_png"] else ""


def schedule(lines, snaps, t_line=0.04, t_card=0.8, t_page=1.9, t_same=0.75, t_hold_end=4.5):
    """Each log line gets a time; each snapshot becomes visible when its stage's 'X done' line is printed. A stage
    that left the pages as they were gets a short beat; one that changed them gets time for the pages to turn."""
    order = {s["stage"]: k for k, s in enumerate(snaps)}
    prev_sig = ""
    for s in snaps:
        s["sig"] = page_sig(s)
        s["same"] = bool(s["sig"]) and s["sig"] == prev_sig
        if len(s["pages_png"]) >= 2:
            prev_sig = s["sig"]
    items, t = [], 0.8
    shown = {}
    for ln in lines:
        items.append((t, ln))
        m = DONE.match(ln)
        if m and m.group(2) in order and m.group(2) not in shown:
            s = snaps[order[m.group(2)]]
            shown[m.group(2)] = t
            t += (t_same if s["same"] else t_page) if len(s["pages_png"]) >= 2 else t_card
        else:
            t += t_line * (0.5 if ln.startswith(("== ", "    ")) else 1.0)
    for s in snaps:
        s["t"] = shown.get(s["stage"], t)
    for ln in lines:                                  # "- revise1: rolled back: ..." shows when its review is done
        m = re.match(r"^- (revise(\d+)): (rolled back|kept)(.*)$", ln)
        if m:
            for s in snaps:
                if s["stage"] == f"review{m.group(2)}":
                    s["decision"] = f"{m.group(1)} {m.group(3)}{m.group(4)}"
    return items, t + t_hold_end


# ---- drawing --------------------------------------------------------------------------------------------------------
TX, TY, TW, TH, BAR = 16, 56, 448, 548, 24
PAD, LH = 11, 14.6
COLS = int((TW - 2 * PAD) * S // MONO.getlength("M"))
ROWS = int((TH - BAR - 2 * PAD) // LH)
PX0, PY0, PX1, PY1 = 480, 56, 1184, 604             # the desk
PAGE_W = 318
PAGE_H = PAGE_W * 11 / 8.5


def cut(line):
    return line if len(line) <= COLS else line[:COLS - 1] + "…"


def line_color(ln):
    if ln.startswith("== "):
        return BRASS
    if DONE.match(ln):
        return BRASS_HI
    if re.search(r"\b(fail|failed|FAIL|error|sent back|rejected|rolled back|does not)\b|\] check: ", ln):
        return OXL
    if " start " in ln:
        return DIM
    if ln.startswith("    "):
        return LILAC
    return PARCH


def wrap_text(d, text, fnt, width, max_lines=None):
    words, lines, cur = text.split(), [], ""
    for w in words:
        nxt = (cur + " " + w).strip()
        if d.textlength(nxt, font=fnt) <= width * S:
            cur = nxt
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        while d.textlength(lines[-1] + " …", font=fnt) > width * S and " " in lines[-1]:
            lines[-1] = lines[-1].rsplit(" ", 1)[0]
        lines[-1] += " …"
    return lines


def base_layer(title):
    im = Image.new("RGB", (W * S, H * S), rgb(NIGHT))
    d = ImageDraw.Draw(im)
    d.text((TX * S, 14 * S), title, font=HEAD, fill=rgb(PARCH))
    d.rounded_rectangle(sc(TX, TY, TX + TW, TY + TH), radius=10 * S, fill=rgb(TERM), outline=rgb(RULE),
                        width=int(1.3 * S))
    d.rounded_rectangle(sc(TX, TY, TX + TW, TY + BAR + 10), radius=10 * S, fill=rgb(TITLE))
    d.rectangle(sc(TX, TY + BAR, TX + TW, TY + BAR + 11), fill=rgb(TERM))
    d.line(sc(TX, TY + BAR, TX + TW, TY + BAR), fill=rgb(RULE), width=S)
    for k, c in enumerate(("#B5626C", BRASS, "#7E9C86")):
        x, y = TX + 16 + 15 * k, TY + BAR / 2
        d.ellipse(sc(x - 4.5, y - 4.5, x + 4.5, y + 4.5), fill=rgb(c))
    t = "writer/v1  ·  scientistcrew run"
    d.text(((TX + TW / 2) * S - d.textlength(t, font=MONO_S) / 2, (TY + 6) * S), t, font=MONO_S, fill=rgb(MIST))
    d.rounded_rectangle(sc(PX0, PY0, PX1, PY1), radius=10 * S, fill=rgb(NIGHT3), outline=rgb(RULE),
                        width=int(1.3 * S))
    return im


TERM_STEP = [0.0]      # the GIF scrolls the terminal in steps of this many seconds (fewer changed frames)


def terminal(d, items, t):
    step = TERM_STEP[0]
    tq = math.floor(t / step + 1e-9) * step if step else t
    shown = [ln for tt, ln in items if tt <= tq]
    rows = [cut(x) for x in shown][-ROWS:]
    for k, ln in enumerate(rows):
        x, y = (TX + PAD) * S, (TY + BAR + PAD - 2 + k * LH) * S
        m = re.match(r"^(\[[^\]]*\])(.*)$", ln)
        if m:
            d.text((x, y), m.group(1), font=MONO, fill=rgb(LILAC if not DONE.match(ln) else BRASS))
            x += d.textlength(m.group(1), font=MONO)
            d.text((x, y), m.group(2), font=MONO, fill=rgb(line_color(ln)))
            x += d.textlength(m.group(2), font=MONO)
        else:
            d.text((x, y), ln, font=MONO, fill=rgb(line_color(ln)))
            x += d.textlength(ln, font=MONO)
        if k == len(rows) - 1 and int(t * 2.5) % 2 == 0:
            d.rectangle([x + 2 * S, y + 1.5 * S, x + 8 * S, y + 13.5 * S], fill=rgb(MIST))


def header(d, snaps, t, t_end):
    done = [s for s in snaps if s["t"] <= t]
    cur = done[-1] if done else None
    tok = cur.get("run_output_tokens") if cur else 0
    mins = cur.get("elapsed_min") if cur else 0
    sess = sum(s.get("sessions") or 0 for s in done)
    txt = f"run time {int(mins or 0) // 60} h {int(mins or 0) % 60:02d} min   ·   {sess} agent sessions   ·   " \
          f"{(tok or 0) / 1e6:.2f}M output tokens"
    d.text(((PX1) * S - d.textlength(txt, font=MONO_S), 21 * S), txt, font=MONO_S, fill=rgb(MIST))


def timeline(d, snaps, t):
    y = 626
    x0, x1 = TX, PX1
    seg = (x1 - x0) / len(TEAMS)
    done_stages = {s["stage"] for s in snaps if s["t"] <= t}
    cur = max((s for s in snaps if s["t"] <= t), key=lambda s: s["t"], default=None)
    for k, (name, stages) in enumerate(TEAMS):
        sx = x0 + k * seg
        present = [s for s in stages if any(x["stage"] == s for x in snaps)] or list(stages)
        n_done = sum(s in done_stages for s in present)
        active = cur is not None and TEAM_OF.get(cur["stage"]) == k and t - cur["t"] < 3.0
        frac = n_done / len(present)
        d.rounded_rectangle(sc(sx + 3, y, sx + seg - 3, y + 5), radius=2.5 * S, fill=rgb(RULE))
        if frac > 0:
            d.rounded_rectangle(sc(sx + 3, y, sx + 3 + (seg - 6) * frac, y + 5), radius=2.5 * S,
                                fill=rgb(BRASS if frac >= 1 else BRASS_DK))
        if active:
            glow = 0.5 + 0.5 * math.sin(t * 6)
            d.rounded_rectangle(sc(sx + 1, y - 2, sx + seg - 1, y + 7), radius=4 * S,
                                outline=mix(BRASS, BRASS_HI, glow), width=int(1.2 * S))
        col = PARCH if active else (BRASS_HI if frac >= 1 else DIM)
        d.text(((sx + seg / 2) * S - d.textlength(name, font=SEMI_S) / 2, (y + 11) * S), name, font=SEMI_S,
               fill=rgb(col))


_PAGE_CACHE = {}


def page_img(p, w, h):
    key = (str(p), w, h)
    if key not in _PAGE_CACHE:
        im = Image.open(p).convert("RGB").resize((int(w * S), int(h * S)), Image.LANCZOS)
        _PAGE_CACHE[key] = im
    return _PAGE_CACHE[key]


def changed_page(prev, cur):
    """The page of `cur` that differs most from the same page of `prev` (page 2 when nothing earlier exists)."""
    if not cur["pages_png"]:
        return None
    if not prev or not prev["pages_png"]:
        return min(1, len(cur["pages_png"]) - 1)
    best, score = 1 if len(cur["pages_png"]) > 1 else 0, -1
    for k, p in enumerate(cur["pages_png"]):
        if k == 0:
            continue
        a = np.asarray(Image.open(p).convert("L").resize((85, 110)), dtype=np.int16)
        if k < len(prev["pages_png"]):
            b = np.asarray(Image.open(prev["pages_png"][k]).convert("L").resize((85, 110)), dtype=np.int16)
            sc_ = float(np.abs(a - b).mean())
        else:
            sc_ = 255.0
        if sc_ > score:
            best, score = k, sc_
    return best


def number_marks(snap, page_no, w, h):
    """Boxes (in page coordinates scaled to w x h) of numbers in the page text that the .tex tags with \\src."""
    key = ("marks", snap["n"], page_no)
    if key in _PAGE_CACHE:
        return _PAGE_CACHE[key]
    out = []
    pdf = snap["dir"] / "main.pdf"
    vals = set()
    for p in (snap["dir"] / "tex").glob("*.tex"):
        for m in re.finditer(r"(-?\d[\d,]*(?:\.\d+)?)\s*(?:\\%|\\,|~|\s)*\\src\{", read(p)):
            vals.add(m.group(1))
    if pdf.is_file() and vals:
        import pymupdf
        doc = pymupdf.open(str(pdf))
        if page_no < doc.page_count:
            page = doc[page_no]
            pw, ph = page.rect.width, page.rect.height
            words = page.get_text("words")
            for x0, y0, x1, y1, word, *_ in words:
                wv = word.strip("()[],;:%")
                if wv in vals:
                    out.append((x0 / pw * w, y0 / ph * h, x1 / pw * w, y1 / ph * h))
    _PAGE_CACHE[key] = out
    return out


def draw_page(im, d, snap, k, x, y, w, h, reveal=1.0, prev_img=None, marks=0.0):
    """Page k of a snapshot at (x, y); `reveal` < 1 wipes it in from the top over the previous image."""
    new = page_img(snap["pages_png"][k], w, h)
    d.rectangle(sc(x + 3, y + 4, x + w + 3, y + h + 4), fill=rgb("#0C0912"))
    if prev_img is not None and reveal < 1:
        im.paste(prev_img, (int(x * S), int(y * S)))
    cut_y = int(h * S * ease(reveal)) if reveal < 1 else int(h * S)
    if cut_y > 0:
        im.paste(new.crop((0, 0, new.width, cut_y)), (int(x * S), int(y * S)))
    if 0 < reveal < 1:
        yy = y + cut_y / S
        d.rectangle(sc(x - 4, yy - 1.2, x + w + 4, yy + 1.2), fill=rgb(BRASS_HI))
    if marks > 0 and reveal >= 1:
        for (a, b, c, e) in number_marks(snap, k, w, h):
            col = mix("#FFFFFF", BRASS, marks)
            d.rectangle(sc(x + a - 0.8, y + e - 0.2, x + c + 0.8, y + e + 1.1), fill=col)
    d.rectangle(sc(x, y, x + w, y + h), outline=rgb(EDGE), width=int(0.8 * S))
    pn = f"{k + 1}"
    d.text(((x + w / 2) * S - d.textlength(pn, font=SERIF_S) / 2, (y + h + 6) * S), pn, font=SERIF_S,
           fill=rgb(DIM))


def draw_card(im, d, x, y, w, h, title, text, figs, a=1.0):
    d.rounded_rectangle(sc(x + 2, y + 3, x + w + 2, y + h + 3), radius=6 * S, fill=rgb("#0C0912"))
    d.rounded_rectangle(sc(x, y, x + w, y + h), radius=6 * S, fill=mix(NIGHT3, PARCH, a),
                        outline=mix(NIGHT3, EDGE, a), width=int(S))
    d.text(((x + 10) * S, (y + 7) * S), title, font=SEMI, fill=mix(NIGHT3, PURPLE, a))
    d.line(sc(x + 10, y + 26, x + w - 10, y + 26), fill=mix(NIGHT3, EDGE, a), width=int(0.8 * S))
    if figs:
        n = min(3, len(figs))
        fw = (w - 20 - 6 * (n - 1)) / n
        for j, f in enumerate(figs[:n]):
            try:
                fi = Image.open(f).convert("RGB")
            except OSError:
                continue
            r = min(fw / fi.width, (h - 40) / fi.height)
            fi = fi.resize((max(1, int(fi.width * r * S)), max(1, int(fi.height * r * S))), Image.LANCZOS)
            im.paste(fi, (int((x + 10 + j * (fw + 6)) * S), int((y + 33) * S)))
        return
    text = re.sub(r"\\([%&_#$])", r"\1", text)
    text = re.sub(r"\$([^$]*)\$", r"\1", text).replace("\\", "")
    lines = wrap_text(d, text, SERIF_S, w - 20, max_lines=int((h - 36) // 14.5))
    for j, ln in enumerate(lines):
        d.text(((x + 10) * S, (y + 31 + j * 14.5) * S), ln, font=SERIF_S, fill=mix(NIGHT3, INK, a))


def caption(d, snap, t):
    st = snap["stage"]
    name = NICE.get(st, st)
    d.text(((PX0 + 16) * S, (PY1 - 52) * S), name, font=STAGEF, fill=rgb(PARCH))
    bits = [f"stage {st}"]
    if snap.get("agents"):
        bits.append(", ".join(a.replace(" (", " · ").rstrip(")") for a in snap["agents"][:3])
                    + (" …" if len(snap["agents"]) > 3 else ""))
    if snap.get("output_tokens"):
        bits.append(f"{snap['output_tokens'] / 1000:.0f}k output tokens")
    if (snap.get("pages") or 0) >= 2:
        bits.append(f"{snap['pages']} pages")
    sc_ = (snap.get("scores") or {}).get(st)
    if sc_ and sc_.get("mean") is not None:
        bits.append(f"mean review score {sc_['mean']:g} of 10")
    line, col = "   ·   ".join(bits), MIST
    if snap.get("decision"):
        line, col = snap["decision"], OXL
    d.text(((PX0 + 16) * S, (PY1 - 27) * S), line, font=SERIF_S, fill=rgb(col))


CARD_W, CARD_H = 214, 124
GRID = [(PX0 + 16 + c * (CARD_W + 13), PY0 + 16 + r * (CARD_H + 12)) for r in range(3) for c in range(3)]


def frame(t, base, items, snaps, t_end, size=(W, H)):
    im = base.copy()
    d = ImageDraw.Draw(im)
    terminal(d, items, t)
    header(d, snaps, t, t_end)
    timeline(d, snaps, t)
    done = [s for s in snaps if s["t"] <= t]
    paged = [s for s in done if len(s["pages_png"]) >= 2]    # a title page alone stays behind the cards
    cards = [s for s in done if s.get("card") and not paged]
    if not paged:
        for j, s in enumerate(cards):
            later = j + len(GRID)
            if later < len(cards) and t - cards[later]["t"] > 0.35:
                continue                     # covered by a later card in the same slot
            x, y = GRID[j % len(GRID)]
            a = ease((t - s["t"]) / 0.35)
            title, text, figs = s["card"]
            draw_card(im, d, x, y - 14 * (1 - a), CARD_W, CARD_H, title, text, figs, 1.0)
            glow = 1 - ease((t - s["t"] - 0.35) / 0.6)
            if glow > 0:
                d.rounded_rectangle(sc(x - 1.5, y - 14 * (1 - a) - 1.5, x + CARD_W + 1.5, y - 14 * (1 - a) + CARD_H
                                       + 1.5), radius=7 * S, outline=mix(NIGHT3, BRASS_HI, glow), width=int(1.6 * S))
    else:
        cur = paged[-1]
        prev = paged[-2] if len(paged) > 1 else None
        since = t - cur["t"]
        reveal = 1.0 if cur.get("same") else min(1.0, since / 0.9)
        if "_focus" not in cur:
            cur["_focus"] = prev.get("_focus", 1) if (cur.get("same") and prev) else changed_page(prev, cur)
        k2 = cur["_focus"]
        y = PY0 + 16
        xs = (PX0 + 18, PX0 + 18 + PAGE_W + 26)
        prev_imgs = [None, None]
        if prev is not None:
            pk = [0, prev.get("_focus", 1)]
            for j in range(2):
                if pk[j] is not None and pk[j] < len(prev["pages_png"]):
                    prev_imgs[j] = page_img(prev["pages_png"][pk[j]], PAGE_W, PAGE_H)
        marks = (1.0 if cur.get("same") else ease((since - 1.0) / 0.6)) if cur.get("tagged_numbers") else 0
        draw_page(im, d, cur, 0, xs[0], y, PAGE_W, PAGE_H, reveal, prev_imgs[0], marks)
        if k2 is not None and k2 < len(cur["pages_png"]):
            draw_page(im, d, cur, k2, xs[1], y, PAGE_W, PAGE_H,
                      1.0 if cur.get("same") else min(1.0, max(0.0, (since - 0.15) / 0.9)),
                      prev_imgs[1], marks)
        if cur.get("tagged_numbers") and marks > 0:
            badge = f"PaperAnchor: {cur['tagged_numbers']} tagged numbers recompute"
            bw = d.textlength(badge, font=SEMI_S) / S + 22
            bx, by = PX1 - bw - 16, PY1 - 50
            d.rounded_rectangle(sc(bx, by, bx + bw, by + 22), radius=11 * S, fill=mix(NIGHT3, BRASS_DK, marks),
                                outline=mix(NIGHT3, BRASS, marks))
            d.text(((bx + 11) * S, (by + 4) * S), badge, font=SEMI_S, fill=mix(NIGHT3, PARCH, marks))
    if done:
        caption(d, done[-1], t)
    return im.resize(size, Image.LANCZOS)


def encode_gif(make, n, out, fps, size):
    """One shared palette from sample frames; each frame stores only the pixels that changed, which keeps it small."""
    w, h = size
    keys = [make(k) for k in np.linspace(0, n - 1, 16).astype(int)]
    sheet = Image.new("RGB", (w * 4, h * 4))
    for k, f in enumerate(keys):
        sheet.paste(f, ((k % 4) * w, (k // 4) * h))
    ref = sheet.quantize(colors=COLORS - 1, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = ref.getpalette()[:(COLORS - 1) * 3] + [255, 0, 255]
    trans = COLORS - 1
    out_frames, last = [], None
    for k in range(n):
        a = np.asarray(make(k).quantize(palette=ref, dither=Image.Dither.NONE))
        b = a.copy()
        if last is not None:
            b[a == last] = trans
        last = a
        im = Image.fromarray(b, "P")
        im.putpalette(pal)
        out_frames.append(im)
    out.parent.mkdir(parents=True, exist_ok=True)
    out_frames[0].save(out, save_all=True, append_images=out_frames[1:], duration=int(1000 / fps), loop=0,
                       transparency=trans, disposal=1, optimize=False)


def encode_mp4(make, n, out, fps, ffmpeg):
    out.parent.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen([ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                          "-r", str(fps), "-i", "-", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
                          "-preset", "slow", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    for k in range(n):
        p.stdin.write(np.asarray(make(k), dtype=np.uint8).tobytes())
    p.stdin.close()
    if p.wait():
        raise SystemExit("ffmpeg failed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshots")
    ap.add_argument("workspace")
    ap.add_argument("--gif", default=str(ROOT / "assets" / "writing.gif"))
    ap.add_argument("--mp4", default=str(ROOT / "assets" / "writing.mp4"))
    ap.add_argument("--ffmpeg", default=shutil.which("ffmpeg"))
    ap.add_argument("--gif-width", type=int, default=1000)
    ap.add_argument("--title", default="ScientistCrew writes the paper of a ResearchRSI run")
    ap.add_argument("--frames", help="also save these frame times (s, comma-separated) as PNG next to the GIF")
    a = ap.parse_args()
    ws = Path(a.workspace).resolve()
    snaps = load(a.snapshots, ws)
    lines = parse_log(ws)
    items, t_end = schedule(lines, snaps)
    base = base_layer(a.title)
    gw = a.gif_width
    gsize = (gw, int(round(gw * H / W)))
    n = int(t_end * GIF_FPS)
    gif = Path(a.gif)
    TERM_STEP[0] = 3 / GIF_FPS
    encode_gif(lambda k: frame(k / GIF_FPS, base, items, snaps, t_end, gsize), n, gif, GIF_FPS, gsize)
    TERM_STEP[0] = 0.0
    print(f"{gif}: {gif.stat().st_size / 1e6:.1f} MB, {gsize[0]}x{gsize[1]}, {n} frames, {n / GIF_FPS:.1f} s")
    if a.mp4 and a.ffmpeg:
        m = int(t_end * MP4_FPS)
        encode_mp4(lambda k: frame(k / MP4_FPS, base, items, snaps, t_end), m, Path(a.mp4), MP4_FPS, a.ffmpeg)
        print(f"{a.mp4}: {Path(a.mp4).stat().st_size / 1e6:.1f} MB, {W}x{H}, {m} frames at {MP4_FPS} fps")
    if a.frames:
        for tt in a.frames.split(","):
            frame(float(tt), base, items, snaps, t_end).save(gif.with_name(f"{gif.stem}_frame_{float(tt):05.1f}.png"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
