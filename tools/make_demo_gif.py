"""The README and website animation, assets/researchrsi.gif: a terminal follows `researchrsi run` and the decision log
while a map of the thirteen stages lights up in step. Work travels between stages as packets and every hand-off passes
a check. At the evaluate stage an agent files a protocol question, the runner exits, and a person answers it. The
meta-review sends the method back to ablation once. The end audit fails its rerun check and the run ends as stopped.

Every log line is taken from the PMSVM run described in the README: the runner's output (`[researchrsi run ...]`) and
the decision log (log.md in the session folder). Long lines are cut at a phrase boundary and end in an ellipsis, most
lines of the run are left out, and the nine days of the run play in a few seconds. No line is invented.

The run was made when the tool was called labcrew. Two things differ from its logs: the tool's name in commands and in
the runner's prefix now reads researchrsi (and the session folder in the typed `tail` command reads .researchrsi/),
and the person's typed answer is cut two words earlier so that the longer command fits on one line. Nothing else was
changed.

Run: python tools/make_demo_gif.py [OUT.gif]      (needs Pillow and numpy; fonts are in tools/fonts)
"""
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "assets" / "researchrsi.gif"

W, H, S = 900, 506, 2                  # final size in pixels; S is the supersampling factor
FPS, SPEED = 20, 1.65                  # the storyboard below is written in seconds and played at this speed
COLORS = 64

NIGHT, TERM, TITLE, NIGHT3, RULE = "#17121F", "#0F0B16", "#231B30", "#2B2139", "#3A3048"
PARCH, EDGE, MIST, DIM, LILAC = "#F4EDE0", "#CDBB93", "#A79FB4", "#7D748E", "#C3B6DD"
BRASS, BRASS_HI, BRASS_DK = "#C9A45F", "#E6CC8F", "#8F7038"
OX, OXL, PURPLE = "#B32B40", "#F0A3A9", "#4E2A84"
P1, P2, P3, P4 = "#A08CCB", "#7C5FB0", "#5A3592", "#3B1D6B"            # one purple ramp: the four teams
TXT = {P1: "#C3B6DD", P2: "#AE98DC", P3: "#9A80D2", P4: "#8A6FC6"}     # the ramp, lightened for text on night
INK = "#2B2F36"


def font(name, px):
    return ImageFont.truetype(str(HERE / "fonts" / name), int(round(px * S)))


MONO = font("DejaVuSansMono.ttf", 11.2)
LABEL = font("SourceSerif4-SemiBold.ttf", 11.5)
SMALL = font("CormorantGaramond-Bold.ttf", 12.5)
NUM = font("CormorantGaramond-Bold.ttf", 16)
CHIP = font("SourceSerif4-SemiBold.ttf", 11.5)
FACT = font("SourceSerif4-SemiBold.ttf", 12.5)
HEAD = font("CormorantGaramond-Bold.ttf", 16.5)
TITLEF = font("DejaVuSansMono.ttf", 10.5)


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, t):
    a, b = (rgb(a) if isinstance(a, str) else a), (rgb(b) if isinstance(b, str) else b)
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def out_back(t, k=1.9):
    t = max(0.0, min(1.0, t)) - 1
    return 1 + (k + 1) * t ** 3 + k * t ** 2


def ramp(t, t0, dur):
    return max(0.0, min(1.0, (t - t0) / dur))


def sc(*v):
    return [x * S for x in v]


# ---- the stage map --------------------------------------------------------------------------------------------------
XS, YS = (578, 670, 762, 854), (86, 196, 306, 416)
STAGES = [("framing", "Framing", P1, (XS[0], YS[0])), ("limitations", "Limitations", P1, (XS[1], YS[0])),
          ("seeds", "Seeds", P1, (XS[2], YS[0])), ("debate", "Debate", P2, (XS[3], YS[0])),
          ("baseline", "Baseline", P3, (XS[3], YS[1])), ("evaluate", "Evaluate", P3, (XS[2], YS[1])),
          ("refine", "Refine", P3, (XS[1], YS[1])), ("select", "Select", P3, (XS[0], YS[1])),
          ("ablate", "Ablate", P3, (XS[0], YS[2])), ("draft", "Draft", P4, (XS[1], YS[2])),
          ("review", "Review", P4, (XS[2], YS[2])), ("meta", "Meta-review", P4, (XS[3], YS[2])),
          ("audit", "Audit", P4, (XS[3], YS[3]))]
KEY = {s[0]: i for i, s in enumerate(STAGES)}
N = len(STAGES)
PHASES = [("I", "Read", (546, 46)), ("II", "Argue", (818, 46)), ("III", "Test", (546, 156)),
          ("IV", "Write", (640, 262))]
R = 15                                                    # node radius
PLATE = (546, 392, 262, 90)                               # where the run ends: x, y, w, h
ENDS = [s[3] for s in STAGES] + [(PLATE[0] + PLATE[2] + 2, YS[3])]
BEND = [-7, 7, -7, 0, 7, -7, 7, 0, -7, 7, -7, 0, 0]       # how far each hand-off path bows to one side
LOOP = N                                                  # path id of the way back from the meta-review to ablation


def bez(i, t):
    """A point on hand-off path i (stage i to stage i + 1, the audit to the end plate, or the way back), t in 0..1."""
    if i == LOOP:
        (x0, y0), (x1, y1) = STAGES[KEY["meta"]][3], STAGES[KEY["ablate"]][3]
        cx, cy = (x0 + x1) / 2, y0 + 96
    else:
        (x0, y0), (x1, y1) = ENDS[i], ENDS[i + 1]
        mx, my, d = (x0 + x1) / 2, (y0 + y1) / 2, math.hypot(x1 - x0, y1 - y0)
        cx, cy = mx - (y1 - y0) / d * BEND[i], my + (x1 - x0) / d * BEND[i]
    u = 1 - t
    return u * u * x0 + 2 * u * t * cx + t * t * x1, u * u * y0 + 2 * u * t * cy + t * t * y1


def check_at(i):
    """Where the check of hand-off i sits: mid-way, or lower on a vertical link so it clears the stage name."""
    return 0.5 if i == LOOP or ENDS[i][1] == ENDS[i + 1][1] else 0.66


def polyline(d, i, t0, t1, color, width):
    n = max(2, int(48 * (t1 - t0)) + 2)
    pts = [bez(i, t0 + (t1 - t0) * k / (n - 1)) for k in range(n)]
    d.line([(x * S, y * S) for x, y in pts], fill=color, width=int(width * S), joint="curve")


def diamond(d, x, y, r, fill, outline=None, width=1.2):
    d.polygon([(x * S, (y - r) * S), ((x + r) * S, y * S), (x * S, (y + r) * S), ((x - r) * S, y * S)], fill=fill,
              outline=outline, width=int(width * S))


def disc(d, x, y, r, fill=None, outline=None, width=1.0):
    d.ellipse(sc(x - r, y - r, x + r, y + r), fill=fill, outline=outline, width=int(round(width * S)))


def tick(d, x, y, r, color, width=1.8):
    d.line([((x - r) * S, y * S), ((x - 0.25 * r) * S, (y + 0.7 * r) * S), ((x + r) * S, (y - 0.8 * r) * S)],
           fill=color, width=int(width * S), joint="curve")


def cross(d, x, y, r, color, width=1.8):
    for sx in (-1, 1):
        d.line([((x - r * sx) * S, (y - r) * S), ((x + r * sx) * S, (y + r) * S)], fill=color, width=int(width * S))


def lock(d, x, y, a):
    """A small brass lock on the framing stage: the test split is sealed there."""
    if a <= 0.02:
        return
    r = 7.5 * out_back(a, 2.2)
    disc(d, x, y, r, fill=rgb(NIGHT), outline=rgb(BRASS_HI), width=1.2)
    k = r / 7.5
    d.arc(sc(x - 2.6 * k, y - 4.8 * k, x + 2.6 * k, y + 1.2 * k), 180, 360, fill=rgb(BRASS_HI), width=int(1.3 * S))
    d.rounded_rectangle(sc(x - 3.6 * k, y - 1.4 * k, x + 3.6 * k, y + 3.8 * k), radius=1 * S, fill=rgb(BRASS_HI))


def node(d, i, a, pulse, tone=None):
    """Stage i as a numbered medallion; a in 0..1 is how lit it is, pulse in 0..1 breathes while the stage works.
    tone recolors its ring and glow (brass while a question waits, oxblood when the audit stops the run)."""
    _, name, col, (x, y) = STAGES[i]
    glow = tone or mix(col, P2, 0.45)
    for dr, s in ((12, 0.10), (8, 0.2), (4, 0.36)):
        if a > 0.02:
            disc(d, x, y, R + dr * (0.55 + 0.45 * pulse), fill=mix(NIGHT, glow, s * a * (0.7 + 0.3 * pulse)))
    fill = mix(NIGHT3, mix(col, P2, 0.25) if col == P4 else col, a)
    disc(d, x, y, R, fill=fill, outline=mix(RULE, tone or BRASS, a), width=1.8)
    s = str(i + 1)
    w = d.textlength(s, font=NUM)
    d.text((x * S - w / 2, (y - 10.6) * S), s, font=NUM, fill=mix(DIM, "#FFF9EC" if col != P1 else INK, a))
    w = d.textlength(name, font=LABEL) / S
    d.rounded_rectangle(sc(x - w / 2 - 5, y + R + 3.5, x + w / 2 + 5, y + R + 19.5), radius=5 * S, fill=rgb(NIGHT))
    d.text(((x - w / 2) * S, (y + R + 4) * S), name, font=LABEL, fill=mix(DIM, PARCH, a))


def plate(d, x, y, text, color, a, glyph=None):
    """A small plate centered on (x, y): what is happening at a stage, in a few words."""
    if a <= 0.02:
        return
    w = d.textlength(text, font=CHIP) / S + (16 if glyph else 0)
    yy = y + 5 * (1 - a)
    d.rounded_rectangle(sc(x - w / 2 - 8, yy - 10.5, x + w / 2 + 8, yy + 10.5), radius=5 * S,
                        fill=mix(NIGHT, TERM, a), outline=mix(NIGHT, color, a), width=int(1.3 * S))
    tx = x - w / 2
    if glyph == "tick":
        tick(d, tx + 5, yy, 4, mix(NIGHT, color, a))
    elif glyph == "person":
        disc(d, tx + 5, yy - 3.2, 3, fill=mix(NIGHT, color, a))
        d.pieslice(sc(tx - 0.5, yy + 0.8, tx + 10.5, yy + 11.8), 180, 360, fill=mix(NIGHT, color, a))
    elif glyph == "ask":
        d.text(((tx + 1.5) * S, (yy - 8.2) * S), "?", font=NUM, fill=mix(NIGHT, color, a))
    d.text(((tx + (16 if glyph else 0)) * S, (yy - 7.6) * S), text, font=CHIP, fill=mix(NIGHT, color, a))


# ---- the storyboard -------------------------------------------------------------------------------------------------
PROMPT = "~/pmsvm $ "
TYPE_DT, FLY = 0.03, 0.42                                 # seconds per typed character; seconds a packet flies
D1, D2, D3, D4, D5, D6 = ("2026-11-24", "2026-11-28", "2026-11-29", "2026-11-30", "2026-12-01", "2026-12-03")


def L(day, clock, stage, msg):
    return f"- {day} {clock} [{stage}] {msg}"


def RUN(clock, msg):
    return f"[researchrsi run {clock}] {msg}"


# (time, lines or a command to type, action). Actions: "on i" lights stage i; "send i" sends a packet along path i;
# "seal", "ask", "person", "answer", "resume", "score 3/10", "loop", "stop" are drawn where the map handles them.
SCRIPT = [
    (0.30, ("cmd", "tail -f .researchrsi/log.md & researchrsi run --wait-on-limit"), None),
    (2.35, [RUN("19:42:55", "session 1: start at stage (no session yet)")], "on 0"),
    (2.85, [L(D1, "19:43:26", "framing", "sealed data/test (test); task card locked; 6 protocol file(s) hashed")],
     "seal"),
    (3.25, [L(D1, "19:43:27", "framing", "advance framing -> limitations")], "send 0"),
    (3.80, [L(D1, "19:59:07", "limitations", "limitations round 2: 4 added, 24 in the set …"),
            L(D1, "20:00:06", "limitations", "limitations round 2 verified: sufficient")], None),
    (4.20, [L(D1, "20:00:06", "limitations", "advance limitations -> seeds")], "send 1"),
    (4.75, [L(D1, "20:47:36", "seeds", "seeds sorted by novelty: h0 (2), domain (2), theorist (2), crossfield (2), "
                                        "empiricist (2), replacement (2)")], None),
    (5.10, [L(D1, "20:47:36", "seeds", "advance seeds -> debate")], "send 2"),
    (5.65, [L(D1, "20:51:53", "debate", "debate r1-h0-vs-domain: domain wins; h0 1200->1184, domain 1200->1216; "
                                         "synthesis proposed: …")], None),
    (6.05, [L(D1, "21:31:53", "debate", "advance debate -> baseline")], "send 3"),
    (6.60, [L(D1, "22:11:39", "baseline", "baseline experiments research/experiments/baseline; SOTA sota.json; "
                                           "gates E1: pass; E2: pass")], None),
    (6.95, [L(D1, "22:11:41", "baseline", "advance baseline -> evaluate")], "send 4"),
    (7.70, [L(D1, "22:56:52", "evaluate", "session stopped at stage evaluate (round 0): protocol question [17] "
                                           "(src/method.py takes its class set from training rows, so it is not "
                                           "(epsilon, delta)-DP under replace-one on a one-row class; …) waits for a "
                                           "person (researchrsi note answer 17).")], "ask"),
    (8.35, [RUN("22:57:17", "protocol question(s) [17] wait for a person: read them with `researchrsi note list --kind "
                            "protocol`, answer with `researchrsi note answer <seq> --text \"...\"`, then rerun "
                            "`researchrsi run`")], None),
    (8.95, ("cmd", "researchrsi note answer 17 --text \"Keep src/method.py as …\""), "person"),
    (10.75, [L(D2, "19:02:55", "evaluate", "protocol question 17 answered: Keep src/method.py as the recorded "
                                            "reference, and hold every idea to the stricter bar too: Good only if it "
                                            "beats both the reference and certified arm A …")], "answer"),
    (11.35, ("cmd", "researchrsi run --wait-on-limit"), None),
    (12.45, [RUN("19:03:10", "session 3: start at stage evaluate")], "resume"),
    (12.95, [L(D2, "20:32:07", "evaluate", "idea domain full -> Good: Good: on the full benchmark (validation) arm P, "
                                            "the private ridge, beats the original SOTA result and also certified "
                                            "arm A, …")], None),
    (13.35, [L(D2, "20:32:10", "evaluate", "advance evaluate -> refine")], "send 5"),
    (13.85, [L(D2, "20:48:58", "refine", "idea recenter-sums added (evolved, round 1, 3 hypotheses)")], None),
    (14.20, [L(D2, "23:02:04", "evaluate", "advance evaluate -> select")], "send 6"),
    (14.70, [L(D2, "23:15:53", "select", "selector: best <- recenter-sums (research/experiments/recenter-sums-full, "
                                          "commit bffff40192d6…) …")], None),
    (15.05, [L(D2, "23:15:56", "select", "advance select -> ablate")], "send 7"),
    (15.55, [L(D3, "01:17:37", "ablate", "ablation finished (discarded); best recenter-sums v0"),
             L(D3, "01:17:37", "ablate", "advance ablate -> draft")], "send 8"),
    (16.10, [L(D3, "03:23:22", "draft", "advance draft -> review")], "send 9"),
    (16.65, [L(D3, "03:37:20", "review", "review round 1: 3/10, 12 weaknesses (paper/v1)")], "score 3/10"),
    (17.10, [L(D4, "22:03:14", "review", "review round 2: 3/10, 8 weaknesses (paper/v2)"),
             L(D4, "22:03:17", "review", "advance review -> meta")], "send 10"),
    (17.70, [L(D4, "23:08:43", "meta", "meta-review refinement kept (strictly superior): ablation, drafting and "
                                        "review run again"),
             L(D4, "23:08:43", "meta", "advance meta -> ablate")], "loop"),
    (18.45, [L(D5, "01:16:48", "ablate", "ablation finished (Good); best recenter-sums v2"),
             L(D5, "01:16:48", "ablate", "advance ablate -> draft")], "send 8"),
    (18.95, [L(D5, "02:18:02", "draft", "advance draft -> review")], "send 9"),
    (19.45, [L(D5, "12:29:51", "review", "review round 2: 4/10, 9 weaknesses (paper/v4)"),
             L(D5, "12:29:53", "review", "advance review -> meta")], "score 4/10"),
    (19.60, [], "send 10"),
    (20.10, [L(D5, "12:30:38", "meta", "advance meta -> audit")], "send 11"),
    (20.70, [L(D6, "01:05:04", "audit", "audit I4 method-code alignment: pass (paper/v6/audit/method-code.json)"),
             L(D6, "01:05:04", "audit", "audit I3 reference verification: fail (paper/v6/audit/references.json)"),
             L(D6, "01:05:05", "audit", "audit I1 score verification: fail (paper/v6/audit/score.json)")], None),
    (21.35, [L(D6, "01:05:11", "audit", "stopped: Integrity audit I1 (score) failed again on paper/v6 from clean "
                                         "checkouts (paper/v6/audit/score.json): 109 of 119 sampled runs reproduce "
                                         "exactly; 10 cannot run from a clean checkout …")], "stop"),
    (22.00, [RUN("01:05:33", "session 13: ended after 39 min; stage audit -> stopped, seq 104 -> 108; …")], "prompt"),
]
SENDS, ARRIVE, MARK = [], [(2.35, 0)], {}                 # (path, time); (time, stage); named moments
for t, _, act in SCRIPT:
    if not act:
        continue
    if act.startswith("send"):
        i = int(act.split()[1])
        SENDS.append((i, t))
        ARRIVE.append((t + FLY * 0.92, i + 1))
    elif act == "loop":
        SENDS.append((LOOP, t))
        ARRIVE.append((t + FLY * 1.5 * 0.92, KEY["ablate"]))
        MARK["loop"] = t
    elif act.startswith("score"):
        MARK.setdefault("scores", []).append((t, act.split()[1]))
    else:
        MARK[act] = t
T_STOP = MARK["stop"]
SENDS.append((N - 1, T_STOP + 0.25))                      # the audit's verdict travels to the end plate
FACTS = [("109 of 119 reruns exact", True, T_STOP + 1.0), ("0 gave a different number", True, T_STOP + 1.25),
         ("10 could not start", False, T_STOP + 1.5)]
T_RESET = T_STOP + 4.4                                    # everything eases back to the first frame for the loop
T_END = T_RESET + 0.5
ON = {}
for t, i in ARRIVE:
    ON.setdefault(i, t)


def flight(i):
    return FLY * (1.5 if i == LOOP else 1.0)


def current(t):
    """The stage that is working at time t: the last one a packet reached."""
    cur = None
    for tt, i in ARRIVE:
        if tt <= t:
            cur = (i, tt)
    return cur


# ---- the terminal ---------------------------------------------------------------------------------------------------
TX, TY, TW, TH, BAR = 16, 18, 506, 470, 26
PAD, LH = 13, 16.2
COLS = int((TW - 2 * PAD) * S // MONO.getlength("M"))
ROWS = int((TH - BAR - 2 * PAD + 4) // LH)


def wrap(line):
    """Wrap a log line at the terminal width, as a terminal would (at a space when there is one)."""
    out = []
    while len(line) > COLS:
        k = line.rfind(" ", 0, COLS + 1)
        k = k if k > COLS * 0.6 else COLS
        out.append(line[:k])
        line = line[k:].lstrip()
    return out + [line]


def kind(msg):
    if msg.startswith("stopped:") or ": fail" in msg:
        return OXL
    if "protocol question" in msg or ": pass" in msg or "-> Good" in msg or "(Good)" in msg:
        return BRASS_HI
    return MIST if msg.startswith("advance ") else PARCH


def spans(line, src):
    """Color one row of a wrapped line: the date dim, the stage tag in its team's color, the message by its kind."""
    if src.startswith("[researchrsi run"):
        col = BRASS_HI if "protocol question" in src else OXL if "stopped" in src else PARCH
        k = len("[researchrsi run 00:00:00]")
        return [(line[:k], LILAC), (line[k:], col)] if line is src or line.startswith("[researchrsi run") else [(line, col)]
    if not src.startswith("- "):
        return [(line, DIM)]
    stage = src[src.index("[") + 1:src.index("]")]
    msg = src[src.index("]") + 2:]
    if not line.startswith("- 20"):
        return [(line, kind(msg))]
    k = line.index("]") + 1
    return [(line[:22], DIM), (line[22:k], TXT[STAGES[KEY[stage]][2]]), (line[k:], kind(msg))]


ITEMS = []                                                # (time, "cmd", text) or (time, "row", spans)
for t, body, _ in SCRIPT:
    if isinstance(body, tuple):
        ITEMS.append((t, "cmd", body[1]))
        continue
    for ln in body:
        for part in wrap(ln):
            ITEMS.append((t, "row", spans(part, ln)))
T_PROMPT = MARK["prompt"] + 0.35


def base_layer():
    """Everything that never changes: the terminal window, the phase names, the dim paths, the end plate."""
    im = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(sc(TX - 1, TY - 1, TX + TW + 1, TY + TH + 1), radius=11 * S, fill=rgb(TERM), outline=rgb(RULE),
                        width=int(1.4 * S))
    d.rounded_rectangle(sc(TX, TY, TX + TW, TY + BAR + 10), radius=10 * S, fill=rgb(TITLE))
    d.rectangle(sc(TX, TY + BAR, TX + TW, TY + BAR + 12), fill=rgb(TERM))
    d.line(sc(TX, TY + BAR, TX + TW, TY + BAR), fill=rgb(RULE), width=S)
    for k, c in enumerate(("#B5626C", BRASS, "#7E9C86")):
        disc(d, TX + 18 + 17 * k, TY + BAR / 2, 5, fill=rgb(c))
    title = "researchrsi  ·  pmsvm"
    d.text(((TX + TW / 2) * S - d.textlength(title, font=TITLEF) / 2, (TY + 6.5) * S), title, font=TITLEF, fill=rgb(MIST))
    for num, name, (x, y) in PHASES:                      # "II  ARGUE": a brass numeral, then the name letterspaced
        gap, track = 7 * S, 1.5 * S
        xx = x * S
        d.text((xx, (y - 8) * S), num, font=SMALL, fill=rgb(BRASS_HI))
        xx += d.textlength(num, font=SMALL) + gap
        for ch in name.upper():
            d.text((xx, (y - 8) * S), ch, font=SMALL, fill=rgb(BRASS))
            xx += d.textlength(ch, font=SMALL) + track
    for i in range(N + 1):
        polyline(d, i, 0, 1, rgb(RULE), 1.5)
    px, py, pw, ph = PLATE
    d.rounded_rectangle(sc(px, py, px + pw, py + ph), radius=8 * S, fill=rgb(TERM), outline=rgb(RULE),
                        width=int(1.3 * S))
    return im


MOTES = np.random.default_rng(11).uniform(0, 1, (22, 4))


def motes(d, t):
    """Slow brass dust that drifts up and loops exactly with the animation."""
    u = t / T_END
    for k, (a, b, c, e) in enumerate(MOTES):
        x = 536 + a * 356 + 5 * math.sin(2 * math.pi * (u + c))
        y = (b * H - u * H * (1 + k % 2)) % H
        s = 0.35 + 0.3 * math.sin(2 * math.pi * (2 * u + e))
        disc(d, x, y, 0.7 + 0.7 * c, fill=mix(NIGHT, BRASS_HI, s))


def terminal(d, t):
    rows, typing = [], False
    if t < T_RESET + 0.12:
        for tt, what, body in ITEMS:
            if tt > t:
                break
            if what == "row":
                rows.append(body)
            else:
                n = int(max(0, min(len(body), (t - tt - 0.25) / TYPE_DT)))
                typing = n < len(body) or t - tt - 0.25 - len(body) * TYPE_DT < 0.2
                rows.append([(PROMPT[:-2], LILAC), ("$ ", BRASS), (body[:n], PARCH)])
        if t >= T_PROMPT:
            rows.append([(PROMPT[:-2], LILAC), ("$ ", BRASS)])
        elif not typing:
            rows.append([])
    else:
        rows.append([(PROMPT[:-2], LILAC), ("$ ", BRASS)])
    idle = typing or t >= T_PROMPT or t >= T_RESET + 0.12
    rows = rows[-ROWS:]
    for k, sp in enumerate(rows):
        x, y = (TX + PAD) * S, (TY + BAR + PAD - 3 + k * LH) * S
        for text, col in sp:
            d.text((x, y), text, font=MONO, fill=rgb(col))
            x += d.textlength(text, font=MONO)
        if k == len(rows) - 1 and (idle or int(t * 2.5) % 2 == 0):
            d.rectangle([x + S, y + 1.5 * S, x + 7.4 * S, y + 14.5 * S], fill=rgb(PARCH if idle else MIST))


def frame(t, base):
    live = 1 - ease(ramp(t, T_RESET, 0.4))                # 1 during the run, 0 once the loop has reset
    im = Image.new("RGB", (W * S, H * S), rgb(NIGHT))
    d = ImageDraw.Draw(im)
    motes(d, t)
    im.paste(base, (0, 0), base)
    terminal(d, t)
    waiting = MARK["ask"] <= t < MARK["resume"]           # the loop holds while the protocol question is open
    stopped = ease(ramp(t, T_STOP, 0.4)) * live
    # ---- paths that work has already passed
    for i, t0 in SENDS:
        p = ease(ramp(t, t0, flight(i)))
        if p > 0:
            polyline(d, i, 0, p, mix(RULE, OX if i == N - 1 else BRASS_DK, live), 1.8)
    # ---- the check on every hand-off between stages
    for i in range(N - 1):
        x, y = bez(i, check_at(i))
        hits = [t0 + FLY * check_at(i) for j, t0 in SENDS if j == i]
        passed = ease(ramp(t, hits[0] - 0.04, 0.12)) * live if hits else 0
        bump = 0
        for t_hit in hits:
            q = ramp(t, t_hit, 0.45)
            if 0 < q < 1:                                 # a brass ring when work passes its check
                disc(d, x, y, 6 + 12 * ease(q), outline=mix(BRASS_HI, NIGHT, q), width=2.0 * (1 - q) + 0.6)
            bump = max(bump, math.sin(math.pi * ramp(t, t_hit, 0.3)))
        diamond(d, x, y, 5 + 1.6 * bump, mix(NIGHT, BRASS_HI, passed), mix(RULE, BRASS, passed))
        if passed > 0.5:
            tick(d, x, y, 2.2, rgb(NIGHT), 1.5)
    # ---- packets, each with a fading trail
    for i, t0 in SENDS:
        if t0 <= t < t0 + flight(i):
            p = ease((t - t0) / flight(i))
            for k in range(7, -1, -1):
                pp = p - 0.035 * k / (1.5 if i == LOOP else 1)
                if pp >= 0:
                    x, y = bez(i, pp)
                    disc(d, x, y, 3.6 - 0.36 * k, fill=mix(OXL if i == N - 1 else BRASS_HI, NIGHT, k / 8))
    # ---- the thirteen stages
    cur = current(t)
    for i in range(N):
        a = ease(ramp(t, ON.get(i, 1e9), 0.4)) * live
        pulse = 0.5 + 0.5 * math.sin((t - cur[1]) * 7) if cur and cur[0] == i and t < T_STOP + 0.4 else 0.5
        tone = None
        if i == KEY["evaluate"] and waiting:
            tone, pulse = BRASS_HI, 0.5 + 0.5 * math.sin((t - MARK["ask"]) * 5)
        if i == KEY["audit"] and stopped > 0:
            tone = mix(BRASS, OX, stopped)
            q = ramp(t, T_STOP, 0.6)
            if 0 < q < 1:
                x, y = STAGES[i][3]
                disc(d, x, y, R + 4 + 18 * ease(q), outline=mix(OX, NIGHT, q), width=2.2 * (1 - q) + 0.6)
        node(d, i, a, pulse, tone)
    x, y = STAGES[0][3]
    lock(d, x + 13, y - 13, ramp(t, MARK["seal"], 0.35) * live)
    # ---- the protocol question, the person who answers it, the review scores
    ex, ey = STAGES[KEY["evaluate"]][3]
    if MARK["ask"] <= t < MARK["resume"] + 0.8:
        fade = 1 - ease(ramp(t, MARK["resume"] + 0.4, 0.4))
        if t < MARK["person"]:
            plate(d, ex - 16, ey - 43, "Protocol question 17", BRASS_HI, ease(ramp(t, MARK["ask"], 0.3)), "ask")
        elif t < MARK["answer"]:
            plate(d, ex - 16, ey - 43, "A person answers", PARCH, ease(ramp(t, MARK["person"], 0.3)), "person")
        else:
            plate(d, ex - 16, ey - 43, "Answered: the bar is raised", BRASS_HI, ease(ramp(t, MARK["answer"], 0.3)) * fade,
                  "tick")
    rx, ry = STAGES[KEY["review"]][3]
    scores = MARK["scores"]
    for k, (t0, s) in enumerate(scores):
        t1 = scores[k + 1][0] if k + 1 < len(scores) else T_RESET
        if t0 <= t < t1:
            plate(d, rx + 30, ry - 27, s, PARCH, ease(ramp(t, t0, 0.3)) * live)
    if MARK["loop"] <= t < MARK["loop"] + 1.6:
        mx, my = bez(LOOP, 0.5)
        a = ease(ramp(t, MARK["loop"] + 0.1, 0.3)) * (1 - ease(ramp(t, MARK["loop"] + 1.2, 0.4)))
        plate(d, mx, my + 15, "Sent back once", BRASS_HI, a)
    # ---- where the run ends: stopped by its own audit, with what the reruns showed
    px, py, pw, ph = PLATE
    if stopped > 0.02:
        d.rounded_rectangle(sc(px, py, px + pw, py + ph), radius=8 * S, fill=rgb(TERM), outline=mix(RULE, OX, stopped),
                            width=int(1.5 * S))
    head = "Stopped by its own audit"
    d.text(((px + 14) * S, (py + 7) * S), head if stopped > 0.02 else "End of the run", font=HEAD,
           fill=mix(DIM, OXL, stopped))
    for k, (text, ok, t0) in enumerate(FACTS):
        q = ease(ramp(t, t0, 0.3)) * live
        if q > 0:
            x, y = px + 20 + 8 * (1 - q), py + 32 + k * 18
            (tick if ok else cross)(d, x, y + 8, 4.2 if ok else 3.4, mix(TERM, BRASS_HI if ok else OXL, q))
            d.text(((x + 11) * S, y * S), text, font=FACT, fill=mix(TERM, PARCH, q))
    return im.resize((W, H), Image.LANCZOS)


def encode(frames, out):
    """One shared palette; each frame stores only the pixels that changed, which keeps the GIF small."""
    step = max(1, len(frames) // 12)
    keys = frames[::step][:12]
    sheet = Image.new("RGB", (W * 4, H * 3))
    for k, f in enumerate(keys):
        sheet.paste(f, ((k % 4) * W, (k // 4) * H))
    ref = sheet.quantize(colors=COLORS - 1, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = ref.getpalette()[:(COLORS - 1) * 3] + [255, 0, 255]
    trans = COLORS - 1
    idx = [np.asarray(f.quantize(palette=ref, dither=Image.Dither.NONE)) for f in frames]
    out_frames = []
    for k, a in enumerate(idx):
        b = a.copy()
        if k:
            b[a == idx[k - 1]] = trans
        im = Image.fromarray(b, "P")
        im.putpalette(pal)
        out_frames.append(im)
    out.parent.mkdir(parents=True, exist_ok=True)
    out_frames[0].save(out, save_all=True, append_images=out_frames[1:], duration=int(1000 / FPS), loop=0,
                       transparency=trans, disposal=1, optimize=False)


def main():
    base = base_layer()
    n = int(round(T_END / SPEED * FPS))
    frames = [frame(k / n * T_END, base) for k in range(n)]
    encode(frames, OUT)
    print(f"{OUT}: {OUT.stat().st_size // 1024} KB, {W}x{H}, {n} frames, {n / FPS:.1f} s at {FPS} fps")
    return frames


if __name__ == "__main__":
    main()
