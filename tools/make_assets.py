"""README and social visuals for LabCrew: assets/banner.png, assets/social_preview.png and docs/assets/logo.png.

Run: python tools/make_assets.py   (needs matplotlib and numpy; fonts are in tools/fonts, SIL OFL / DejaVu licenses)
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np
from matplotlib.patches import Circle, FancyBboxPatch, Polygon, Rectangle

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "assets"
for f in (HERE / "fonts").glob("*.ttf"):
    font_manager.fontManager.addfont(str(f))
SERIF, DISPLAY = "Source Serif 4", "Cormorant Garamond"

NIGHT, PARCH, PARCH_EDGE = "#17121F", "#F4EDE0", "#C9B994"
BRASS, BRASS_DK, BRASS_HI = "#D2AE62", "#9A7A36", "#EBCB86"
PURPLE, PURPLE_DK, LILAC = "#4E2A84", "#2E1A52", "#C3B6DD"
P1, P2, P3, P4 = "#A08CCB", "#7C5FB0", "#5A3592", "#3B1D6B"      # one purple ramp: the four teams in loop order
INK, AV_INK, SKIN = "#1E1A17", "#2B2F36", "#FBF4EA"

# team, color, the prop its character holds, number of agent definitions in agents/
TEAMS = [("Read the field", P1, "book", 3), ("Argue the ideas", P2, "scale", 5),
         ("Test the hypotheses", P3, "flask", 16), ("Write and defend", P4, "pen", 12)]
TAG = ("A multi-agent crew of AI scientists that", "argues, tests, and audits its own research.")


def canvas(w, h, dpi, bg):
    fig = plt.figure(figsize=(w, h), dpi=dpi)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.axis("off")
    fig.patch.set_facecolor(bg)
    return fig, ax


def _rgb(hexc):
    return np.array([int(hexc[i:i + 2], 16) for i in (1, 3, 5)], dtype=float) / 255


def backdrop(ax, w, h, glows, seed=7, nstars=90):
    """Night sky lit by soft glows: each glow is (x, y, radius, color, strength). Then a dusting of brass motes."""
    ny, nx = int(h * 120), int(w * 120)
    yy, xx = np.mgrid[0:ny, 0:nx]
    xx, yy = xx / 120, h - yy / 120
    img = np.ones((ny, nx, 3)) * _rgb(NIGHT)
    for gx, gy, r, col, k in glows:
        a = k * np.exp(-(((xx - gx) / r) ** 2 + ((yy - gy) / (r * 0.8)) ** 2))
        img = img * (1 - a[..., None]) + _rgb(col) * a[..., None]
    vig = 1 - 0.28 * (((xx - w / 2) / (w / 2)) ** 2 * 0.6 + ((yy - h / 2) / (h / 2)) ** 2 * 0.4)
    ax.imshow(np.clip(img * vig[..., None], 0, 1), extent=[0, w, 0, h], zorder=0, aspect="auto",
              interpolation="bilinear")
    rng = np.random.default_rng(seed)
    for _ in range(nstars):
        x, y, r = rng.uniform(0.25, w - 0.25), rng.uniform(0.25, h - 0.25), rng.uniform(0.004, 0.013)
        ax.add_patch(Circle((x, y), r, fc=BRASS_HI, ec="none", alpha=rng.uniform(0.15, 0.6), zorder=1))


def diamond(ax, x, y, r, color=BRASS, z=5):
    ax.add_patch(Polygon([(x - r, y), (x, y + r), (x + r, y), (x, y - r)], closed=True, fc=color, ec="none", zorder=z))


def frame(ax, w, h, m=0.11):
    """A double brass rule with a diamond set into each corner."""
    for k, (col, lw) in enumerate(((BRASS_DK, 1.3), (BRASS_DK, 0.5))):
        mm = m + 0.055 * k
        ax.add_patch(Rectangle((mm, mm), w - 2 * mm, h - 2 * mm, fc="none", ec=col, lw=lw, zorder=2))
    for x in (m + 0.0275, w - m - 0.0275):
        for y in (m + 0.0275, h - m - 0.0275):
            diamond(ax, x, y, 0.075, NIGHT, z=3)
            diamond(ax, x, y, 0.05, BRASS, z=4)


def person(ax, x, y, s, color, z, ink=AV_INK, skin=SKIN, face=True):
    """Head and shoulders, the crew character used in every LabCrew figure."""
    ax.add_patch(FancyBboxPatch((x - 0.34 * s, y - 0.5 * s), 0.68 * s, 0.46 * s,
                                boxstyle=f"round,pad=0,rounding_size={0.19 * s}", fc=color, ec="none", zorder=z))
    ax.add_patch(Circle((x, y + 0.13 * s), 0.23 * s, fc=skin, ec=ink, lw=0.7 if face else 0, zorder=z + 1))
    if face:
        for dx in (-0.08, 0.08):
            ax.add_patch(Circle((x + dx * s, y + 0.15 * s), 0.028 * s, fc=ink, ec="none", zorder=z + 2))
        t = np.radians(np.arange(215, 326, 10))
        ax.plot(x + 0.1 * s * np.cos(t), y + 0.1 * s + 0.1 * s * np.sin(t), color=ink, lw=0.6, zorder=z + 2,
                solid_capstyle="round")


def _prop(ax, kind, x, y, s, c, z):
    P = lambda pts, **k: ax.add_patch(Polygon([(x + a * s, y + b * s) for a, b in pts], closed=True, zorder=z, **k))
    L = lambda xs, ys, col, lw: ax.plot([x + a * s for a in xs], [y + b * s for b in ys], color=col, lw=lw * s / 0.4,
                                         solid_capstyle="round", zorder=z + 1)
    W = dict(fc="#FFFFFF", ec=AV_INK, lw=0.7)
    if kind == "flask":
        P([(-.05, .2), (.05, .2), (.05, .07), (.16, -.12), (-.16, -.12), (-.05, .07)], **W)
        P([(-.1, -.03), (.1, -.03), (.16, -.12), (-.16, -.12)], fc=c, ec="none")
    elif kind == "book":
        P([(-.15, -.14), (.15, -.14), (.15, .2), (-.15, .2)], **W)
        P([(-.15, -.14), (-.09, -.14), (-.09, .2), (-.15, .2)], fc=c, ec="none")
        for k in range(3):
            L([-.04, .1], [.12 - .09 * k] * 2, AV_INK, 0.5)
    elif kind == "scale":                                 # a balance: the debate weighs two ideas
        ax.add_patch(Circle((x, y + .03 * s), .2 * s, zorder=z, **W))
        L([0, 0], [-.1, .15], AV_INK, 0.7)
        L([-.12, .12], [.13, .13], AV_INK, 0.7)
        L([-.06, .06], [-.1, -.1], AV_INK, 0.7)
        for sx, dy in ((-.12, 0), (.12, -.03)):
            P([(sx - .06, .04 + dy), (sx + .06, .04 + dy), (sx + .035, -.02 + dy), (sx - .035, -.02 + dy)], fc=c,
              ec="none")
            L([sx, sx], [.13, .04 + dy], AV_INK, 0.4)
    elif kind == "pen":
        P([(-.14, -.16), (-.12, -.05), (-.03, -.12)], fc=AV_INK, ec="none")
        P([(-.12, -.05), (-.03, -.12), (.16, .09), (.1, .17)], fc=BRASS, ec=AV_INK, lw=0.7)


def medallion(ax, x, y, r, color, prop, z=6):
    """One team's character in a parchment medallion with a brass ring."""
    ax.add_patch(Circle((x, y), r * 1.5, fc=BRASS, ec="none", alpha=0.10, zorder=z - 2))
    ax.add_patch(Circle((x, y), r * 1.14, fc=NIGHT, ec=BRASS_DK, lw=0.6, zorder=z - 1))
    ax.add_patch(Circle((x, y), r, fc=PARCH, ec=BRASS, lw=1.5, zorder=z))
    s = r * 1.5
    cx, cy = x - 0.05 * s, y + 0.06 * s
    person(ax, cx, cy, s, color, z + 1)
    _prop(ax, prop, cx + 0.3 * s, cy - 0.22 * s, s, color, z + 4)


def seal(ax, x, y, r, z=9):
    n = 14
    pts = [(x + (r if i % 2 == 0 else r * 0.86) * np.cos(np.pi * i / n),
            y + (r if i % 2 == 0 else r * 0.86) * np.sin(np.pi * i / n)) for i in range(2 * n)]
    ax.add_patch(Polygon(pts, closed=True, fc=PURPLE, ec=BRASS_HI, lw=1.0, zorder=z))
    ax.plot([x - 0.42 * r, x - 0.08 * r, x + 0.46 * r], [y + 0.02 * r, y - 0.3 * r, y + 0.34 * r], color=BRASS_HI,
            lw=2.0 * r / 0.16, zorder=z + 1, solid_capstyle="round", solid_joinstyle="round")


def logo_tile(ax, x, y, s, z=5):
    """The LabCrew mark: a flask with a crew of three inside, on a purple tile."""
    ax.add_patch(FancyBboxPatch((x, y), s, s, boxstyle=f"round,pad=0,rounding_size={0.16 * s}", fc=PURPLE, ec=BRASS,
                                lw=1.4 * s / 0.7, zorder=z))
    X = lambda a: x + a * s
    Y = lambda b: y + b * s
    body = [(.41, .86), (.59, .86), (.59, .62), (.84, .2), (.80, .13), (.20, .13), (.16, .2), (.41, .62)]
    ax.add_patch(Polygon([(X(a), Y(b)) for a, b in body], closed=True, fc=PARCH, ec="none", zorder=z + 1,
                         joinstyle="round"))
    ax.plot([X(.36), X(.64)], [Y(.86), Y(.86)], color=PARCH, lw=3.2 * s / 0.7, solid_capstyle="round", zorder=z + 2)
    liquid = [(.292, .42), (.708, .42), (.82, .2), (.79, .155), (.21, .155), (.18, .2)]
    ax.add_patch(Polygon([(X(a), Y(b)) for a, b in liquid], closed=True, fc=LILAC, ec="none", zorder=z + 2))
    for cx, cy, col in ((.36, .2, PURPLE), (.64, .2, PURPLE), (.5, .27, PURPLE_DK)):
        ax.add_patch(FancyBboxPatch((X(cx - .1), Y(cy - .045)), .2 * s, .1 * s,
                                    boxstyle=f"round,pad=0,rounding_size={0.05 * s}", fc=col, ec="none", zorder=z + 3))
        ax.add_patch(Circle((X(cx), Y(cy + .115)), .062 * s, fc=col, ec="none", zorder=z + 3))
    for cx, cy, r in ((.47, .56, .022), (.54, .68, .016)):
        ax.add_patch(Circle((X(cx), Y(cy)), r * s, fc=PURPLE, ec="none", zorder=z + 3))


def wordmark(ax, x, y, size, tile):
    logo_tile(ax, x, y - tile / 2, tile)
    ax.text(x + tile + 0.2, y - 0.02, "LabCrew", fontfamily=DISPLAY, fontweight="bold", fontsize=size, color=PARCH,
            va="center", zorder=6)


def audited_page(ax, x, y, w, h, fs=1.0):
    """The run's output: a parchment page whose three lines carry the three verbs of the title, and a seal."""
    for k in range(6):
        ax.add_patch(Rectangle((x + 0.02 + 0.012 * k, y - 0.03 - 0.012 * k), w, h, fc="#000000", ec="none",
                               alpha=0.07, zorder=3))
    ax.add_patch(Rectangle((x, y), w, h, fc=PARCH, ec=PARCH_EDGE, lw=0.9, zorder=4))
    ax.add_patch(Rectangle((x + 0.05, y + 0.05), w - 0.1, h - 0.1, fc="none", ec=PARCH_EDGE, lw=0.4, zorder=5))
    lx, rx = x + 0.17, x + w - 0.17
    ax.text(lx, y + h - 0.26, "Lab record", fontfamily=DISPLAY, fontweight="bold", fontsize=12.5 * fs, color=INK,
            zorder=6, va="center")
    bar = lambda yy, f: ax.plot([lx, lx + (rx - lx) * f], [yy, yy], color="#D9CBAA", lw=2.6 * fs, zorder=5,
                                solid_capstyle="round")
    yy = y + h - 0.5
    bar(yy, 1.0)
    bar(yy - 0.13, 0.82)
    for i, (a, b) in enumerate((("Idea", "argued"), ("Method", "tested"), ("Paper", "audited"))):
        ty = yy - 0.37 - i * 0.26
        ax.add_patch(FancyBboxPatch((lx - 0.04, ty - 0.1), rx - lx + 0.08, 0.2,
                                    boxstyle="round,pad=0,rounding_size=0.03", fc="#F1E3BD", ec=BRASS_DK, lw=0.5,
                                    zorder=5))
        ax.text(lx + 0.03, ty, a, fontfamily=SERIF, fontweight="semibold", fontsize=8.0 * fs, color=INK, va="center",
                zorder=6)
        ax.text(rx - 0.02, ty, "✓ " + b, fontfamily="DejaVu Sans", fontsize=6.3 * fs, color=PURPLE, va="center",
                ha="right", zorder=6, fontweight="bold")
    by = yy - 0.37 - 3 * 0.26 + 0.02
    k = 0
    while by - k * 0.13 > y + 0.2:
        bar(by - k * 0.13, (1.0, 0.9, 0.62, 0.95)[k % 4] * (0.72 if by - k * 0.13 < y + 0.5 else 1))
        k += 1
    seal(ax, x + w - 0.24, y + 0.26, 0.2)


def spaced(s):
    return " ".join(s.upper())


def banner(w=10.0, h=3.2, dpi=200):
    fig, ax = canvas(w, h, dpi, NIGHT)
    backdrop(ax, w, h, [(7.3, 1.7, 2.6, BRASS_DK, 0.30), (8.9, 1.6, 1.1, BRASS, 0.22), (0.4, 0.1, 2.4, PURPLE, 0.55),
                        (4.2, 3.3, 2.0, P4, 0.35)])
    frame(ax, w, h)
    ax.text(0.5, h - 0.45, spaced("Claude Code plugin  ·  36 agents, four teams"), fontfamily=DISPLAY,
            fontweight="semibold", fontsize=8.8, color=BRASS, va="center", zorder=6)
    wordmark(ax, 0.5, h - 1.0, 44, 0.7)
    for k, line in enumerate(TAG):
        ax.text(0.52, h - 1.6 - 0.27 * k, line, fontfamily=SERIF, fontsize=13.5, color=BRASS_HI, va="center",
                style="italic", zorder=6)
    ax.plot([0.52, 2.0], [h - 2.1, h - 2.1], color=BRASS_DK, lw=0.8, zorder=5)
    diamond(ax, 2.08, h - 2.1, 0.035)
    for i, s in enumerate(["Ideas are argued before they cost compute.",
                           "Every hypothesis is settled by a recorded file.",
                           "The paper is audited against the code and the logs."]):
        yy = h - 2.34 - 0.225 * i
        diamond(ax, 0.58, yy, 0.04, BRASS)
        ax.text(0.74, yy, s, fontfamily=SERIF, fontsize=10.8, color="#DCD3EA", va="center", zorder=6)
    # the four teams in loop order (down, across, up), linked in brass, ending at the audited record
    r, x0, x1, y0, y1 = 0.31, 5.72, 6.98, 2.36, 1.06
    pos = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]
    page = (8.08, 0.52, 1.45, 2.16)
    path = pos + [(page[0], y0)]
    ax.plot([p[0] for p in path], [p[1] for p in path], color=BRASS, lw=1.1, zorder=3, alpha=0.9,
            solid_joinstyle="round")
    ax.plot([p[0] for p in path], [p[1] for p in path], color=BRASS_HI, lw=4.5, zorder=2, alpha=0.10)
    for (xa, ya), (xb, yb) in zip(path, path[1:]):          # a check diamond on every hand-off
        mx, my = (xa + xb) / 2, (ya + yb) / 2
        if xa == xb:                                       # vertical links: in the gap between the plates
            my = (max(ya, yb) - r - 0.43 + min(ya, yb) + 1.14 * r) / 2
        diamond(ax, mx, my, 0.05, NIGHT, z=4)
        diamond(ax, mx, my, 0.032, BRASS_HI, z=5)
    for (x, y), (nm, col, prop, n) in zip(pos, TEAMS):
        medallion(ax, x, y, r, col, prop)
        ax.add_patch(FancyBboxPatch((x - 0.56, y - r - 0.43), 1.12, 0.38, boxstyle="round,pad=0,rounding_size=0.05",
                                    fc="#1B1522", ec="none", alpha=0.92, zorder=6))
        ax.text(x, y - r - 0.15, nm, fontfamily=DISPLAY, fontweight="bold", fontsize=8.6, color=PARCH, ha="center",
                va="center", zorder=7)
        ax.text(x, y - r - 0.325, f"{n} agents", fontfamily=SERIF, fontsize=7.6, color=BRASS_HI, ha="center",
                va="center", style="italic", zorder=7)
    audited_page(ax, *page)
    fig.savefig(OUT / "banner.png", dpi=dpi, facecolor=NIGHT)
    plt.close(fig)


def social():
    """The link preview, 1280 x 640: a large wordmark, the tagline, three facts and the four teams."""
    w, h = 6.4, 3.2
    fig, ax = canvas(w, h, 200, NIGHT)
    backdrop(ax, w, h, [(5.2, 2.6, 2.2, BRASS_DK, 0.34), (0.3, 0.1, 2.0, PURPLE, 0.6), (3.2, 0.5, 2.6, P4, 0.3)],
             nstars=60)
    frame(ax, w, h)
    wordmark(ax, 0.5, 2.42, 47, 0.78)
    for k, line in enumerate(TAG):
        ax.text(0.52, 1.76 - 0.33 * k, line, fontfamily=SERIF, fontsize=15.5, color=BRASS_HI, va="center",
                style="italic", zorder=6)
    x = 0.52
    for s in ("36 agents, four teams", "Ideas argued first", "Papers audited"):
        t = ax.text(x + 0.26, 1.06, s, fontfamily=SERIF, fontsize=10.2, color=PARCH, va="center", zorder=6)
        ww = t.get_window_extent(fig.canvas.get_renderer()).width / 200 + 0.4
        ax.add_patch(FancyBboxPatch((x, 0.93), ww, 0.27, boxstyle="round,pad=0,rounding_size=0.135", fc=NIGHT,
                                    ec=BRASS_DK, lw=0.9, zorder=5))
        diamond(ax, x + 0.15, 1.065, 0.035, BRASS_HI, z=6)
        x += ww + 0.1
    y, r, step = 0.52, 0.2, 1.27
    xs = [0.74 + i * step for i in range(4)]
    ax.plot([xs[0], w - 0.5], [y, y], color=BRASS, lw=1.1, zorder=3)
    ax.plot([xs[0], w - 0.5], [y, y], color=BRASS_HI, lw=4.5, zorder=2, alpha=0.10)
    for xx, (nm, col, prop, _) in zip(xs, TEAMS):
        medallion(ax, xx, y, r, col, prop)
        ax.text(xx + r + 0.13, y - 0.01, nm.split()[0], fontfamily=DISPLAY, fontweight="bold", fontsize=14.5,
                color=PARCH, va="center", zorder=7, bbox=dict(boxstyle="round,pad=0.16", fc="#1B1522", ec="none"))
    seal(ax, w - 0.5, y, 0.17)
    fig.savefig(OUT / "social_preview.png", dpi=200, facecolor=NIGHT)
    plt.close(fig)


def logo():
    """The mark alone, 256 x 256, for the page's icon and navigation bar."""
    fig, ax = canvas(1.28, 1.28, 200, "none")
    logo_tile(ax, 0.04, 0.04, 1.2)
    (ROOT / "docs" / "assets").mkdir(parents=True, exist_ok=True)
    fig.savefig(ROOT / "docs" / "assets" / "logo.png", dpi=200, transparent=True)
    plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    banner()
    social()
    logo()
    print("wrote assets/banner.png, assets/social_preview.png, docs/assets/logo.png")
