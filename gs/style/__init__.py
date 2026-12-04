"""House style for every figure of a paper: palette, fonts, sizes and chart helpers.

Figure scripts do

    from gs import style
    style.use()                      # fonts and rcParams (imports matplotlib)
    from gs.style import charts      # grouped bars, box plots, dumbbells, heatmaps, curves
    colors = style.method_colors(["ROCP", "RAC", "Ours"], ours="Ours")

This module itself imports only the standard library, so the `gs` package keeps working without matplotlib; `use()`, `save()`
and `charts` need matplotlib and numpy. `researchrsi fig style --print` lists the tokens for agents.

The look: a deep purple for our method and every part that learns, deep saturated inks for baselines (navy, brass,
oxblood, hunter, slate teal, walnut), gray only for an untrained reference, parchment panels, warm near-black text,
Source Serif 4 for labels and every digit, Cormorant Garamond for titles that hold no digits.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(HERE, "fonts")

# ---------------------------------------------------------------- palette
INK = "#1F1A17"          # text, axes
INK_SOFT = "#3A322C"     # secondary lines
MUTED = "#5E544B"        # secondary text (>= 4.5:1 on parchment)
GRID = "#E6DECF"
WHITE = "#FFFFFF"
PARCHMENT = "#F5EFE3"    # panels
PARCH_EDGE = "#D3C29E"
PARCH_DEEP = "#EADFC8"   # header strips on parchment panels

OURS = "#4E2A84"         # our method and every part that learns
OURS_LIGHT = "#B6ACD1"
OURS_FILL = "#F1EEF7"
OURS_EDGE = "#8C7BB8"
OURS_DARK = "#3A1F63"

REFERENCE = "#6E6A64"    # reserved for an untrained reference model
REFERENCE_FILL = "#EFEDEA"
HIGHLIGHT = "#C8401E"    # error regions, a callout that must catch the eye (vermilion)

# Baseline inks: (graphic shade, text shade, light fill). Text shades are >= 4.5:1 on white, parchment and the fill.
INKS = {
    "navy":    ("#2D4B73", "#2D4B73", "#E3EAF3"),
    "brass":   ("#9A6A1F", "#73501A", "#F6EBD5"),
    "oxblood": ("#8E2332", "#8E2332", "#F5E1E3"),
    "hunter":  ("#2F5D3A", "#2F5D3A", "#E1EEE3"),
    "teal":    ("#2F5D62", "#2F5D62", "#E0ECEC"),
    "walnut":  ("#7A5233", "#664429", "#F1E6DA"),
}
BASELINE_ORDER = ("navy", "brass", "oxblood", "hunter", "teal", "walnut")
NAVY, BRASS, OXBLOOD, HUNTER, TEAL, WALNUT = (INKS[k][0] for k in BASELINE_ORDER)

# Diverging map for signed gains: oxblood (worse) through parchment to purple (better).
DIVERGING = (OXBLOOD, "#C98A8F", "#F7F2EA", OURS_LIGHT, OURS)
SEQUENTIAL = ("#F7F2EA", OURS_FILL, OURS_LIGHT, OURS_EDGE, OURS, OURS_DARK)

# ---------------------------------------------------------------- type
SERIF = "Source Serif 4"         # labels, ticks, legends and every number
DISPLAY = "Cormorant Garamond"   # titles and panel headers without digits
DISPLAY_SCALE = 1.28             # Cormorant's x-height is small; scale it to sit with Source Serif
FONT_FILES = ("SourceSerif4-Regular", "SourceSerif4-Italic", "SourceSerif4-SemiBold",
              "CormorantGaramond-SemiBold", "CormorantGaramond-Bold", "CormorantGaramond-SemiBoldItalic")
MIN_PT = 6.2                     # smallest text at print size

# Text widths in inches; ICLR, NeurIPS and ICML are one-column at 5.5 in.
TEXT_WIDTH = {"iclr2025": 5.5, "neurips": 5.5, "icml": 6.75, "cvpr": 6.875, "miccai": 4.8, "article": 6.5}
COLUMN_WIDTH = {"icml": 3.25, "cvpr": 3.25}

# ---------------------------------------------------------------- contrast


def _rgb(c):
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _hex(rgb):
    return "#" + "".join(f"{max(0, min(255, round(v * 255))):02X}" for v in rgb)


def luminance(c):
    """WCAG relative luminance of a hex color."""
    def lin(v):
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in _rgb(c))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    """WCAG contrast ratio between two hex colors (1 to 21)."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def mix(a, b, t):
    """Blend hex colors: t = 0 gives a, t = 1 gives b."""
    return _hex(tuple(x + (y - x) * t for x, y in zip(_rgb(a), _rgb(b))))


def text_color(color, panel=WHITE, min_ratio=4.5):
    """`color` darkened toward INK until it reads on `panel` (WCAG ratio >= min_ratio)."""
    for k in INKS.values():
        if color.upper() == k[0].upper() and contrast(k[1], panel) >= min_ratio:
            color = k[1]
            break
    t = 0.0
    out = color
    while contrast(out, panel) < min_ratio and t < 1.0:
        t += 0.05
        out = mix(color, INK, t)
    return out


txt = text_color


def fill_of(color):
    """The light fill that goes with a graphic color (panels, bar interiors, bands)."""
    if color.upper() == OURS.upper():
        return OURS_FILL
    if color.upper() == REFERENCE.upper():
        return REFERENCE_FILL
    for g, _, f in INKS.values():
        if color.upper() == g.upper():
            return f
    return mix(color, WHITE, 0.85)


# ---------------------------------------------------------------- method colors

def method_colors(names, ours=None, reference=(), registry=None):
    """{name: color}: ours in purple, references in gray, baselines in BASELINE_ORDER. With `registry` (a JSON file,
    e.g. figures/colors.json) a name keeps its color across every figure of the paper, whatever order it comes in."""
    reg = {}
    if registry and os.path.exists(registry):
        try:
            with open(registry, encoding="utf-8") as f:
                reg = json.load(f)
        except ValueError:
            reg = {}
    ours = {ours} if isinstance(ours, str) else set(ours or ())
    reference = {reference} if isinstance(reference, str) else set(reference)
    out = {}
    used = {v for k, v in reg.items() if k not in ours and k not in reference}
    free = [INKS[k][0] for k in BASELINE_ORDER if INKS[k][0] not in used]
    for n in names:
        if n in ours:
            out[n] = OURS
        elif n in reference:
            out[n] = REFERENCE
        elif n in reg:
            out[n] = reg[n]
        else:
            if not free:
                free = [mix(INKS[k][0], INK, 0.35) for k in BASELINE_ORDER]
            out[n] = reg[n] = free.pop(0)
    if registry:
        for n in names:
            reg.setdefault(n, out[n])
        os.makedirs(os.path.dirname(os.path.abspath(registry)), exist_ok=True)
        with open(registry, "w", encoding="utf-8") as f:
            json.dump(reg, f, indent=1, sort_keys=True)
    return out


def tokens():
    """Every token as plain data: what `researchrsi fig style --print` shows."""
    return {
        "ours": {"color": OURS, "light": OURS_LIGHT, "fill": OURS_FILL, "edge": OURS_EDGE, "dark": OURS_DARK},
        "baselines (graphic, text, fill)": {k: list(INKS[k]) for k in BASELINE_ORDER},
        "reference": {"color": REFERENCE, "fill": REFERENCE_FILL},
        "highlight": HIGHLIGHT,
        "text": {"ink": INK, "soft": INK_SOFT, "muted": MUTED},
        "panels": {"parchment": PARCHMENT, "edge": PARCH_EDGE, "header": PARCH_DEEP, "grid": GRID},
        "diverging": list(DIVERGING), "sequential": list(SEQUENTIAL),
        "fonts": {"labels and numbers": SERIF, "titles without digits": DISPLAY, "display scale": DISPLAY_SCALE,
                  "minimum size pt": MIN_PT, "files": FONT_DIR},
        "text width in": TEXT_WIDTH, "column width in": COLUMN_WIDTH,
        "tikz": {"preamble": "\\input{preamble}", "icons": "\\input{icons}",
                 "colors": ["gsink", "gsmuted", "gsours", "gsourslight", "gsoursfill", "gsoursedge", "gsnavy",
                            "gsbrass", "gsoxblood", "gshunter", "gsteal", "gswalnut", "gsref", "gsparch",
                            "gsparchedge", "gshighlight"]},
    }


# ---------------------------------------------------------------- matplotlib (lazy)

def register_fonts():
    from matplotlib import font_manager
    for f in FONT_FILES:
        p = os.path.join(FONT_DIR, f + ".ttf")
        if os.path.exists(p):
            font_manager.fontManager.addfont(p)


def use(venue="iclr2025", base=7.5):
    """Register the fonts and set rcParams for print-size figures. `base` is the label size in points."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    register_fonts()
    small = max(MIN_PT, base - 0.8)
    plt.rcParams.update({
        "font.family": "serif", "font.serif": [SERIF, "DejaVu Serif"], "font.size": base,
        "mathtext.fontset": "custom", "mathtext.rm": SERIF, "mathtext.it": f"{SERIF}:italic",
        "mathtext.bf": f"{SERIF}:semibold", "mathtext.cal": SERIF, "mathtext.sf": SERIF,
        "mathtext.tt": "DejaVu Sans Mono", "font.cursive": [SERIF], "font.fantasy": [SERIF],
        "mathtext.default": "regular", "axes.unicode_minus": True,
        "axes.titlesize": base + 0.5, "axes.titleweight": "normal", "axes.labelsize": base,
        "axes.labelweight": "normal", "axes.labelcolor": INK, "axes.edgecolor": INK_SOFT, "axes.linewidth": 0.6,
        "axes.spines.top": False, "axes.spines.right": False, "axes.grid": False, "axes.axisbelow": True,
        "axes.facecolor": WHITE, "figure.facecolor": WHITE, "savefig.facecolor": WHITE,
        "grid.color": GRID, "grid.linewidth": 0.5,
        "xtick.labelsize": small, "ytick.labelsize": small, "xtick.color": INK_SOFT, "ytick.color": INK_SOFT,
        "xtick.labelcolor": INK, "ytick.labelcolor": INK,
        "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.major.size": 2.5, "ytick.major.size": 2.5,
        "legend.fontsize": small, "legend.frameon": False, "legend.handlelength": 1.2, "legend.borderaxespad": 0.2,
        "lines.linewidth": 1.3, "lines.markersize": 3.5, "patch.linewidth": 0.6,
        "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none", "savefig.dpi": 300,
        "text.color": INK, "errorbar.capsize": 1.8,
    })
    return plt


def figsize(width="full", height=2.2, venue="iclr2025"):
    """(w, h) in inches: width is "full", "half", "column" or a number."""
    tw = TEXT_WIDTH.get(venue, 5.5)
    w = {"full": tw, "half": tw * 0.485, "column": COLUMN_WIDTH.get(venue, tw * 0.485)}.get(width, width)
    return (float(w), float(height))


def has_digit(s):
    return any(ch.isdigit() for ch in str(s))


def title(ax, x, y, text, size=8.0, color=None, transform=None, **kw):
    """A panel title. Cormorant Garamond SemiBold (scaled) unless the text holds a digit: Cormorant's old-style
    numerals read badly, so titles with numbers stay in Source Serif SemiBold."""
    kw.setdefault("ha", "left")
    kw.setdefault("va", "baseline")
    if transform is None:
        transform = ax.transAxes
    if has_digit(text):
        return ax.text(x, y, text, fontsize=size, family=SERIF, weight="semibold", color=color or INK,
                       transform=transform, **kw)
    return ax.text(x, y, text, fontsize=size * DISPLAY_SCALE, family=DISPLAY, weight="semibold",
                   color=color or INK, transform=transform, **kw)


def panel_title(ax, text, size=8.0, color=None, pad=0.04):
    """Title at the top-left of an axes, in the same place on every panel."""
    return title(ax, 0.0, 1.0 + pad, text, size=size, color=color, transform=ax.transAxes)


def letter(ax, s, x=-0.02, y=1.04):
    """Panel letter (a, b, ...), regular weight."""
    return ax.text(x, y, s, transform=ax.transAxes, fontsize=8.5, family=SERIF, ha="right", va="baseline",
                   color=INK)


def save(fig, stem, dpi=220, pad=0.03, venue="iclr2025"):
    """Write <stem>.pdf (fonts embedded as TrueType) and a <stem>.png preview; returns both paths. The bounding box is
    trimmed to the drawing; a warning goes to stderr when the trimmed figure is wider than the venue's text width
    (a label or panel letter sticking out), since a figure is printed at its own size."""
    import sys
    import matplotlib.pyplot as plt
    d = os.path.dirname(os.path.abspath(stem))
    os.makedirs(d, exist_ok=True)
    fig.canvas.draw()
    bb = fig.get_tightbbox(fig.canvas.get_renderer())
    width = bb.width + 2 * pad
    limit = TEXT_WIDTH.get(venue, 5.5)
    if width > limit + 0.02:
        sys.stderr.write(f"warning: {os.path.basename(stem)} is {width:.2f} in wide after trimming; the text width "
                         f"is {limit} in. Pull labels inside the figure or shrink figsize.\n")
    out = []
    for ext in ("pdf", "png"):
        p = f"{stem}.{ext}"
        fig.savefig(p, dpi=dpi if ext == "png" else None, bbox_inches="tight", pad_inches=pad,
                    metadata={"CreationDate": None} if ext == "pdf" else None)
        out.append(p)
    plt.close(fig)
    return out
