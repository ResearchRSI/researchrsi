"""README and social visuals for ResearchRSI: assets/banner.png, assets/social_preview.png and docs/assets/logo.png.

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
GOLD, GOLD_DK, GOLD_HI = "#C9A45F", "#8F7038", "#E6CC8F"           # the gold of the user's site, with a shade and a light
BRASS, BRASS_DK, BRASS_HI = GOLD, GOLD_DK, GOLD_HI
PURPLE, PURPLE_DK, LILAC, ROSE = "#4E2A84", "#2E1A52", "#A692D4", "#8E3B5E"
P1, P2, P3, P4 = "#A08CCB", "#7C5FB0", "#5A3592", "#3B1D6B"      # one purple ramp
STEPS = (ROSE, "#7A62B0", LILAC, PARCH)                           # the staircase of rounds, dark to light as it rises
INK, AV_INK, SKIN = "#1E1A17", "#2B2F36", "#FBF4EA"

TAG = ("An autonomous AI scientist that improves its research", "round by round, under checks it does not grade.")
TAG_SHORT = ("An autonomous AI scientist that improves its", "research round by round, under checks it does not grade.")
NAME = "ResearchRSI"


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


def seal(ax, x, y, r, z=9, fc=GOLD, ink=PURPLE_DK):
    """A gold seal with a check: the mark of a check the agents do not grade."""
    n = 12
    pts = [(x + (r if i % 2 == 0 else r * 0.84) * np.cos(np.pi * i / n),
            y + (r if i % 2 == 0 else r * 0.84) * np.sin(np.pi * i / n)) for i in range(2 * n)]
    ax.add_patch(Polygon(pts, closed=True, fc=fc, ec=ink, lw=0.8 * r / 0.13, zorder=z))
    ax.plot([x - 0.36 * r, x - 0.07 * r, x + 0.4 * r], [y, y - 0.28 * r, y + 0.3 * r], color=ink,
            lw=2.2 * r / 0.13, zorder=z + 2, solid_capstyle="round", solid_joinstyle="round")


def hop(ax, xa, ya, xb, yb, lift, color, lw, z, dots=True):
    """A dotted gold arc from one step to the next: what a round learned, carried up to the next one."""
    u = np.linspace(0, 1, 40)
    ax.plot(xa + (xb - xa) * u, ya + (yb - ya) * u + lift * np.sin(np.pi * u), color=color, lw=lw, ls=(0, (1.2, 1.7)),
            dash_capstyle="round", zorder=z)
    if dots:
        ax.add_patch(Circle((xa, ya), lw * 0.012, fc=color, ec="none", zorder=z + 1))


def logo_tile(ax, x, y, s, z=5):
    """The ResearchRSI mark: a staircase of rounds on a purple tile, each round hopping up to the next, and a gold
    seal on the top step."""
    ax.add_patch(FancyBboxPatch((x, y), s, s, boxstyle=f"round,pad=0,rounding_size={0.18 * s}", fc=PURPLE, ec=GOLD,
                                lw=2.0 * s, zorder=z))
    X = lambda a: x + a * s
    Y = lambda b: y + b * s
    base, w, h0, x0 = .15, .165, .14, .17
    for i, col in enumerate(STEPS):
        ax.add_patch(Rectangle((X(x0 + i * w), Y(base)), w * s, h0 * (i + 1) * s, fc=col, ec="none", zorder=z + 1))
        ax.plot([X(x0 + i * w), X(x0 + (i + 1) * w)], [Y(base + h0 * (i + 1))] * 2, color=GOLD, lw=1.6 * s,
                solid_capstyle="butt", zorder=z + 2)
    for i in range(3):
        hop(ax, X(x0 + (i + .5) * w), Y(base + h0 * (i + 1) + .04), X(x0 + (i + 1.5) * w), Y(base + h0 * (i + 2) + .04),
            .07 * s, GOLD_HI, 1.5 * s, z + 2, dots=False)
        ax.add_patch(Circle((X(x0 + (i + .5) * w), Y(base + h0 * (i + 1) + .04)), .028 * s, fc=GOLD_HI, ec="none",
                            zorder=z + 3))
    seal(ax, X(x0 + 3.5 * w), Y(base + 4 * h0 + .115), .135 * s, z=z + 3)


def wordmark(ax, x, y, size, tile):
    logo_tile(ax, x, y - tile / 2, tile)
    t = ax.text(x + tile + 0.2, y - 0.02, "Research", fontfamily=DISPLAY, fontweight="bold", fontsize=size,
                color=PARCH, va="center", zorder=6)
    fig = ax.figure
    ext = t.get_window_extent(fig.canvas.get_renderer())
    x2 = ax.transData.inverted().transform((ext.x1, ext.y0))[0]
    ax.text(x2 + 0.02, y - 0.02, "RSI", fontfamily=DISPLAY, fontweight="bold", fontsize=size, color=GOLD_HI,
            va="center", zorder=6)


def lab_record(ax, x, y, w, h, fs=1.0):
    """What a run leaves: a parchment record whose rows are the round's three moves, sealed by the checks."""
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
    for i, (a, b) in enumerate((("Idea", "debated"), ("Method", "tested"), ("Paper", "audited"))):
        ty = yy - 0.37 - i * 0.26
        ax.add_patch(FancyBboxPatch((lx - 0.04, ty - 0.1), rx - lx + 0.08, 0.2,
                                    boxstyle="round,pad=0,rounding_size=0.03", fc="#F1E3BD", ec=GOLD_DK, lw=0.5,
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


def staircase(ax, x0, base, w, rise, n, labels=True, fs=1.0, z=5):
    """n rounds as steps that rise left to right; a dotted arc carries each round's lessons up to the next."""
    tops = []
    for i in range(n):
        x, top = x0 + i * w, base + rise * (i + 1)
        col = STEPS[i]
        ax.add_patch(FancyBboxPatch((x + 0.03, base), w - 0.06, top - base, boxstyle="round,pad=0,rounding_size=0.06",
                                    fc=col, ec="none", zorder=z))
        ax.plot([x + 0.06, x + w - 0.06], [top, top], color=GOLD, lw=2.4 * fs, solid_capstyle="round", zorder=z + 1)
        tops.append((x + w / 2, top))
        if labels:
            ink = PARCH if i < 2 else INK
            ax.text(x + w / 2, top - 0.2 * fs, f"Round {i + 1}", fontfamily=SERIF, fontweight="semibold",
                    fontsize=10.5 * fs, color=ink, ha="center", va="center", zorder=z + 2)
            ax.text(x + w / 2, top - 0.4 * fs, "debate, test, refine", fontfamily=SERIF, style="italic",
                    fontsize=7.2 * fs, color=ink, ha="center", va="center", zorder=z + 2)
    for (xa, ya), (xb, yb) in zip(tops, tops[1:]):
        hop(ax, xa, ya + 0.1, xb, yb + 0.1, 0.22, GOLD_HI, 1.6 * fs, z + 2)
        ax.add_patch(Circle((xa, ya + 0.1), 0.035 * fs, fc=GOLD_HI, ec="none", zorder=z + 3))
    return tops


def spaced(s):
    return " ".join(s.upper())


def banner(w=10.0, h=3.2, dpi=200):
    fig, ax = canvas(w, h, dpi, NIGHT)
    backdrop(ax, w, h, [(7.4, 1.7, 2.6, GOLD_DK, 0.30), (9.0, 1.9, 1.1, GOLD, 0.20), (0.4, 0.1, 2.4, PURPLE, 0.55),
                        (4.2, 3.3, 2.0, ROSE, 0.22)])
    frame(ax, w, h)
    ax.text(0.5, h - 0.45, spaced("Claude Code plugin  ·  36 agents, four teams"), fontfamily=DISPLAY,
            fontweight="semibold", fontsize=8.8, color=GOLD, va="center", zorder=6)
    wordmark(ax, 0.5, h - 1.0, 44, 0.7)
    for k, line in enumerate(TAG):
        ax.text(0.52, h - 1.6 - 0.27 * k, line, fontfamily=SERIF, fontsize=13.0, color=GOLD_HI, va="center",
                style="italic", zorder=6)
    ax.plot([0.52, 2.0], [h - 2.1, h - 2.1], color=GOLD_DK, lw=0.8, zorder=5)
    diamond(ax, 2.08, h - 2.1, 0.035)
    for i, s in enumerate(["A lab notebook carries each round's lessons into the next.",
                           "Ideas are debated and tested before they reach the paper.",
                           "A sealed test split and an end audit sit outside the agents."]):
        yy = h - 2.34 - 0.225 * i
        diamond(ax, 0.58, yy, 0.04, GOLD)
        ax.text(0.74, yy, s, fontfamily=SERIF, fontsize=10.6, color="#DCD3EA", va="center", zorder=6)
    # the rounds climb a staircase that stands on the independent checks, up to the sealed lab record
    base, x0, sw, rise = 0.66, 5.3, 0.9, 0.5
    tops = staircase(ax, x0, base, sw, rise, 3)
    page = (8.2, base, 1.4, 2.06)
    hop(ax, tops[-1][0], tops[-1][1] + 0.1, page[0] - 0.1, tops[-1][1] - 0.05, 0.2, GOLD_HI, 1.6, 7)
    ax.add_patch(Circle((tops[-1][0], tops[-1][1] + 0.1), 0.035, fc=GOLD_HI, ec="none", zorder=8))
    lab_record(ax, *page)
    ax.text(x0 + 0.05, tops[1][1] + 0.5, "lessons carried up\nby the lab notebook", fontfamily=SERIF, style="italic",
            fontsize=8.4, color=GOLD_HI, va="center", zorder=8, linespacing=1.3)
    ax.add_patch(FancyBboxPatch((x0 + 0.03, 0.27), page[0] + page[2] - x0 - 0.03, 0.3,
                                boxstyle="round,pad=0,rounding_size=0.06", fc="#1B1522", ec=GOLD_DK, lw=0.9, zorder=5))
    ax.text(x0 + 0.2, 0.42, "Independent checks", fontfamily=DISPLAY, fontweight="bold", fontsize=10.5, color=PARCH,
            va="center", zorder=6)
    ax.text(page[0] + page[2] - 0.15, 0.42, "sealed test split  ·  script-written evidence  ·  end audit",
            fontfamily=SERIF, style="italic", fontsize=8.2, color=GOLD_HI, va="center", ha="right", zorder=6)
    fig.savefig(OUT / "banner.png", dpi=dpi, facecolor=NIGHT)
    plt.close(fig)


def social():
    """The link preview, 1280 x 640: a large wordmark, the tagline, three facts and the staircase of rounds."""
    w, h = 6.4, 3.2
    fig, ax = canvas(w, h, 200, NIGHT)
    backdrop(ax, w, h, [(5.2, 2.6, 2.2, GOLD_DK, 0.34), (0.3, 0.1, 2.0, PURPLE, 0.6), (3.2, 0.5, 2.6, ROSE, 0.2)],
             nstars=60)
    frame(ax, w, h)
    wordmark(ax, 0.5, 2.48, 44, 0.74)
    for k, line in enumerate(TAG_SHORT):
        ax.text(0.52, 1.84 - 0.3 * k, line, fontfamily=SERIF, fontsize=13.2, color=GOLD_HI, va="center",
                style="italic", zorder=6)
    x = 0.52
    for s in ("Round by round", "Lab notebook", "Independent checks"):
        t = ax.text(x + 0.26, 1.06, s, fontfamily=SERIF, fontsize=10.2, color=PARCH, va="center", zorder=6)
        ww = t.get_window_extent(fig.canvas.get_renderer()).width / 200 + 0.4
        ax.add_patch(FancyBboxPatch((x, 0.93), ww, 0.27, boxstyle="round,pad=0,rounding_size=0.135", fc=NIGHT,
                                    ec=GOLD_DK, lw=0.9, zorder=5))
        diamond(ax, x + 0.15, 1.065, 0.035, GOLD_HI, z=6)
        x += ww + 0.1
    # a low staircase of rounds along the bottom, standing on the checks, ending at a seal
    base, sw, rise = 0.3, 0.6, 0.065
    x0 = 0.52
    ax.add_patch(FancyBboxPatch((x0, 0.24), w - 1.04, 0.06, boxstyle="round,pad=0,rounding_size=0.03", fc=GOLD_DK,
                                ec="none", zorder=4))
    tops = []
    for i in range(7):
        xx, top = x0 + i * sw, base + rise * (i + 1)
        ax.add_patch(FancyBboxPatch((xx + 0.02, base), sw - 0.04, top - base, boxstyle="round,pad=0,rounding_size=0.03",
                                    fc=STEPS[min(i * 4 // 7, 3)], ec="none", zorder=5))
        ax.plot([xx + 0.04, xx + sw - 0.04], [top, top], color=GOLD, lw=1.6, solid_capstyle="round", zorder=6)
        tops.append((xx + sw / 2, top))
    for (xa, ya), (xb, yb) in zip(tops, tops[1:]):
        hop(ax, xa, ya + 0.06, xb, yb + 0.06, 0.07, GOLD_HI, 1.2, 7)
    hop(ax, tops[-1][0], tops[-1][1] + 0.06, w - 0.98, base + 0.5, 0.1, GOLD_HI, 1.2, 7)
    seal(ax, w - 0.78, base + 0.42, 0.19)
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
