"""Render the style gallery: sample paper figures in the house style, drawn from a real research session's results.

    python tools/style_gallery.py --session <project with research/experiments and its session folder> [--out examples/style_gallery]

The sample data is the risk-optimal conformal prediction session of the validation runs (its research/experiments
folder). Needs matplotlib and numpy; the TikZ figures in <out>/src are built with `researchrsi fig tikz` (a TeX engine), and
the table with `researchrsi fig tikz` too (a standalone wrapper).
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from gs import style  # noqa: E402

OURS = "CalROCP (ours)"
NAMES = {"EN": OURS, "ENT": "Temperature only", "ENR": "Raw softmax", "SH": "No fallback", "FB": "No shrinkage",
         "ENM": "Released selection rule", "ENI": "In-sample fit", "ROCP": "ROCP", "E2": "First version"}


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def per_seed(exp):
    d = jload(os.path.join(exp, "e2_ablation", "analysis", "per_cell.json"))
    return d


def fig_main(exp, out, plt, charts):
    """Main result: every validation seed improves over ROCP, and the gain comes from the base loss matrix."""
    d = per_seed(exp)["per_data_seed"]
    seeds = sorted(d["ROCP"]["seeds"], key=int)
    rocp = [d["ROCP"]["seeds"][s]["objective"] for s in seeds]
    ours = [d["EN"]["seeds"][s]["objective"] for s in seeds]
    colors = style.method_colors(["ROCP", "Temperature only", "Raw softmax", OURS], ours=OURS,
                                 registry=os.path.join(out, "colors.json"))
    fig = plt.figure(figsize=style.figsize("full", 2.45))
    gs_ = fig.add_gridspec(1, 2, width_ratios=[1.1, 1], wspace=0.5, left=0.13, right=0.99, top=0.74, bottom=0.17)
    ax = fig.add_subplot(gs_[0])
    handles = charts.dumbbell(ax, [f"Seed {s}" for s in seeds], rocp, ours, colors["ROCP"], colors[OURS],
                              label_before="ROCP", label_after=OURS, lower_is_better=True, decimals=4,
                              xlabel="Objective (lower is better)")
    ax.xaxis.set_major_locator(plt.MaxNLocator(4))
    ax_a, handles_a = ax, handles

    ax = fig.add_subplot(gs_[1])
    groups = ["Base loss", "Tenfold loss"]
    methods = ["Temperature only", "Raw softmax", OURS]
    arms = {"Temperature only": "ENT", "Raw softmax": "ENR", OURS: "EN"}
    vals = {m: [[1e3 * d[arms[m]]["seeds"][s]["gain_vs_rocp_by_loss"][k] for s in seeds] for k in ("base", "x10")]
            for m in methods}
    charts.grouped_bars(ax, groups, methods, vals, colors, ours=OURS, ylabel=r"Gain over ROCP ($\times 10^{-3}$)")
    ax.axhline(0, color=style.INK_SOFT, linewidth=0.6, zorder=3)
    ta, tb = charts.align_headers([(ax_a, "Every validation seed improves", handles_a, None),
                                   (ax, "The gain sits in the base loss",
                                    charts.method_handles(colors, methods, ours=OURS), 2)])
    style.letter(ax_a, "a", x=-0.2, y=ta.get_position()[1])
    style.letter(ax, "b", x=-0.2, y=tb.get_position()[1])
    return style.save(fig, os.path.join(out, "fig_main"))


def fig_ablation(exp, out, plt, charts):
    """Ablation: what each component is worth, as the objective lost when it is removed, per data seed."""
    d = per_seed(exp)["per_data_seed"]
    seeds = sorted(d["EN"]["seeds"], key=int)
    comps = [("ENT", "Matrix scaling (vs one temperature)"), ("ENR", "Recalibration (vs raw softmax)"),
             ("ENM", "Exact selection and fallback"), ("SH", "Per-cell fallback"), ("FB", "Shrinkage")]
    import numpy as np
    rows = []
    for arm, label in comps:
        diff = np.array([1e3 * (d[arm]["seeds"][s]["objective"] - d["EN"]["seeds"][s]["objective"]) for s in seeds])
        rows.append((label, diff))
    fig, ax = plt.subplots(figsize=style.figsize("full", 1.95))
    fig.subplots_adjust(left=0.36, right=0.84, top=0.82, bottom=0.2)
    y = np.arange(len(rows))[::-1]
    tags = []
    for yi, (label, diff) in zip(y, rows):
        m, sd = diff.mean(), diff.std(ddof=1)
        t = m / (sd / np.sqrt(len(diff))) if sd > 0 else 0
        carries = abs(t) > 2.26   # 95% paired t with 9 df
        c = style.OURS if carries else style.BRASS
        ax.barh(yi, m, height=0.56, color=c if carries else style.fill_of(c), edgecolor=c, linewidth=0.8, zorder=2)
        ax.errorbar(m, yi, xerr=sd, fmt="none", ecolor=style.INK, elinewidth=0.7, capsize=1.6, zorder=4)
        jit = (np.random.default_rng(int(yi)).random(len(diff)) - 0.5) * 0.32
        ax.scatter(diff, yi + jit, s=4.5, color=style.WHITE if carries else c, edgecolor=style.OURS_DARK if carries
                   else style.WHITE, linewidth=0.35, zorder=5)
        tag = "carries gain" if carries else "no clear effect"
        tags.append((yi, tag, c))
    ax.set_yticks(y)
    ax.set_yticklabels([r[0] for r in rows])
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    ax.axvline(0, color=style.INK_SOFT, linewidth=0.6, zorder=3)
    ax.xaxis.grid(True, zorder=0)
    lo = min(r[1].min() for r in rows)
    hi = max(r[1].max() for r in rows)
    ax.set_xlim(min(lo, 0) - 0.3, hi + 0.3)
    for yi, tag, c in tags:
        ax.text(1.015, yi, tag, va="center", ha="left", fontsize=style.MIN_PT + 0.4, color=style.text_color(c),
                transform=ax.get_yaxis_transform())
    ax.set_xlabel(r"Objective lost when the component is removed ($\times 10^{-3}$)")
    style.panel_title(ax, "Every component but shrinkage carries part of the gain", pad=0.06)
    return style.save(fig, os.path.join(out, "fig_ablation"))


def fig_diagnostic(exp, out, plt, charts):
    """Diagnostic: where the gain sits across loss matrices and miscoverage levels."""
    import numpy as np
    cells = per_seed(exp)["cells"]
    alphas = ["0.001", "0.005", "0.01", "0.02", "0.03", "0.05", "0.1"]
    rows = [("base", "Base loss"), ("x10", "Tenfold loss")]

    def grid(arm):
        return np.array([[1e3 * cells[arm][f"{k}/alpha_{a}"]["gain_vs_rocp"] for a in alphas] for k, _ in rows])

    g_ours, g_temp = grid("EN"), grid("ENT")
    lim = max(np.abs(g_ours).max(), np.abs(g_temp).max())
    fig, axes = plt.subplots(1, 2, figsize=style.figsize("full", 1.55), sharey=True)
    fig.subplots_adjust(left=0.12, right=0.9, top=0.74, bottom=0.25, wspace=0.08)
    for ax, g, name in ((axes[0], g_ours, OURS), (axes[1], g_temp, "Temperature only")):
        im, _ = charts.heatmap(ax, g, [r[1] for r in rows], alphas, decimals=1, vmax=lim)
        ax.set_xlabel(r"Miscoverage level $\alpha$")
        style.panel_title(ax, name, pad=0.07, color=style.text_color(style.OURS if name == OURS else style.NAVY))
    cax = fig.add_axes([0.915, 0.25, 0.012, 0.49])
    cb = fig.colorbar(im, cax=cax)
    cb.outline.set_visible(False)
    cb.solids.set_rasterized(False)
    cb.ax.tick_params(length=0, labelsize=style.MIN_PT)
    cb.set_label(r"Gain over ROCP ($\times 10^{-3}$)", fontsize=style.MIN_PT + 0.3)
    return style.save(fig, os.path.join(out, "fig_diagnostic"))


def fig_search(session, out, plt, charts):
    """The search: every idea the loop tried, in order, with its verdict and the best so far."""
    import numpy as np
    st = jload(os.path.join(session, ".gs", "state.json"))
    pts = []
    for iid, idea in st["ideas"].items():
        for phase, labs in idea.get("labels", {}).items():
            for lab in labs:
                ev = lab.get("evidence")
                p = os.path.join(session, ev) if ev else None
                if not p or not os.path.exists(p):
                    continue
                g = jload(p).get("gain")
                if g is None:
                    continue
                pts.append((lab["seq"], iid, phase, lab["label"], 1e3 * g))
    pts.sort()
    x = np.arange(1, len(pts) + 1)
    gains = np.array([p[4] for p in pts])
    colors = {"Good": style.OURS, "Engineer": style.BRASS, "Bad": style.OXBLOOD}
    fig, ax = plt.subplots(figsize=style.figsize("full", 2.0))
    fig.subplots_adjust(left=0.1, right=0.98, top=0.72, bottom=0.21)
    best = np.maximum.accumulate(np.where(np.array([p[3] for p in pts]) == "Good", gains, -np.inf))
    best = np.where(np.isfinite(best), best, np.nan)
    ax.axhline(0, color=style.INK_SOFT, linewidth=0.6, zorder=1)
    ax.step(x, best, where="post", color=style.OURS, linewidth=1.1, linestyle=(0, (3, 1.5)), zorder=2)
    for xi, (_, iid, phase, lab, g) in zip(x, pts):
        c = colors[lab]
        ax.scatter([xi], [g], s=26 if lab == "Good" else 18, color=c if lab != "Bad" else style.WHITE, edgecolor=c,
                   linewidth=1.0, zorder=4, marker="o" if phase == "subset" else "D")
        name = iid + (" full" if phase == "full" else "")
        if g < -24.0:
            continue
        below = g < 0 or phase == "full"
        ax.annotate(name, (xi, g), xytext=(0, -10 if below else 6), textcoords="offset points", ha="center",
                    fontsize=style.MIN_PT, color=style.MUTED)
    ax.set_xticks(x)
    ax.set_xlabel("Evaluation, in the order the loop ran them")
    ax.set_ylabel(r"Gain ($\times 10^{-3}$)")
    ax.yaxis.grid(True, zorder=0)
    floor = -24.0
    ax.set_ylim(floor, gains.max() + 4.0)
    for xi, (_, iid, phase, lab, g) in zip(x, pts):
        if g < floor:
            ax.annotate(f"{iid}, {charts.fmt_num(g, 1)}", (xi, floor), xytext=(0, 9), textcoords="offset points",
                        ha="center", fontsize=style.MIN_PT, color=style.text_color(style.OXBLOOD),
                        arrowprops=dict(arrowstyle="-|>", color=style.OXBLOOD, lw=0.8, shrinkA=0, shrinkB=0,
                                        mutation_scale=6))
    from matplotlib.lines import Line2D
    hs = [Line2D([], [], marker="o", linestyle="none", markersize=4.5, markerfacecolor=colors["Good"],
                 markeredgecolor=colors["Good"], label="Good"),
          Line2D([], [], marker="o", linestyle="none", markersize=4.5, markerfacecolor=colors["Engineer"],
                 markeredgecolor=colors["Engineer"], label="Engineer"),
          Line2D([], [], marker="o", linestyle="none", markersize=4.5, markerfacecolor=style.WHITE,
                 markeredgecolor=colors["Bad"], label="Bad"),
          Line2D([], [], marker="D", linestyle="none", markersize=4, markerfacecolor=style.WHITE,
                 markeredgecolor=style.INK_SOFT, label="Full benchmark"),
          Line2D([], [], color=style.OURS, linewidth=1.1, linestyle=(0, (3, 1.5)), label="Best so far")]
    n_ideas = len({p[1] for p in pts})
    n_good = len({p[1] for p in pts if p[3] == "Good" and p[2] == "full"})
    words = {1: "One", 2: "Two", 3: "Three"}.get(n_good, str(n_good))
    names = {8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve"}
    charts.header(ax, f"{words} idea{'s' if n_good != 1 else ''} in {names.get(n_ideas, n_ideas)} survive"
                  f"{'s' if n_good == 1 else ''} the search", hs, ncol=5)
    return style.save(fig, os.path.join(out, "fig_search"))


def fig_teaser_inset(exp, out, plt, charts):
    """A small chart for the TikZ teaser: the objective of ROCP and ours on every validation seed."""
    import numpy as np
    d = per_seed(exp)["per_data_seed"]
    seeds = sorted(d["ROCP"]["seeds"], key=int)
    gain = np.array([1e3 * (d["ROCP"]["seeds"][s]["objective"] - d["EN"]["seeds"][s]["objective"]) for s in seeds])
    fig, ax = plt.subplots(figsize=(1.75, 1.05))
    fig.subplots_adjust(left=0.2, right=0.98, top=0.95, bottom=0.27)
    ax.bar(np.arange(len(gain)), gain, 0.62, color=style.OURS, edgecolor=style.OURS, zorder=2)
    ax.axhline(0, color=style.INK_SOFT, linewidth=0.6)
    ax.set_xticks([])
    ax.set_xlabel("Validation seeds", labelpad=2)
    ax.set_ylabel(r"Gain ($\times 10^{-3}$)", labelpad=2)
    ax.yaxis.grid(True, zorder=0)
    ax.set_ylim(0, gain.max() * 1.15)
    return style.save(fig, os.path.join(out, "src", "teaser_inset"))


def table_ablation(exp, out):
    from gs.style import tables
    d = per_seed(exp)["per_data_seed"]
    seeds = sorted(d["EN"]["seeds"], key=int)
    import statistics as stt
    rows = []
    for arm in ("ROCP", "ENR", "ENT", "FB", "SH", "ENM", "EN"):
        obj = [d[arm]["seeds"][s]["objective"] for s in seeds]
        gain = [1e3 * d[arm]["seeds"][s]["gain_vs_rocp"] for s in seeds]
        rows.append([NAMES[arm], (stt.mean(obj), stt.stdev(obj)), (stt.mean(gain), stt.stdev(gain))])
    cols = [tables.Col("Variant", kind="text"),
            tables.Col("Objective", decimals=4, better="lower", sd=True),
            tables.Col(r"Gain over ROCP ($\times 10^{-3}$)", decimals=2, better="higher", sd=True, signed=True)]
    tex = tables.table(cols, rows, ours=OURS, caption=None, label=None)
    body = tex.split(r"\begin{tabular}", 1)[1].split(r"\end{tabular}", 1)[0]
    os.makedirs(os.path.join(out, "src"), exist_ok=True)
    with open(os.path.join(out, "src", "tab_ablation.tex"), "w", encoding="utf-8") as f:
        f.write("\\documentclass[border=4pt]{standalone}\n\\usepackage{gs-tables}\n"
                "\\usepackage{fontspec}\\InputIfFileExists{gsfontdir.tex}{}{}\n"
                "\\setmainfont{SourceSerif4}[Path=\\gsfontdir, Extension=.ttf, UprightFont=*-Regular, "
                "ItalicFont=*-Italic, BoldFont=*-SemiBold]\n\\begin{document}\\small\n"
                "\\begin{tabular}" + body + "\\end{tabular}\n\\end{document}\n")
    return tex


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session", required=True, help="project folder with research/experiments and its session folder")
    ap.add_argument("--out", default=os.path.join(ROOT, "examples", "style_gallery"))
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args(argv)
    exp = os.path.join(a.session, "research", "experiments")
    os.makedirs(os.path.join(a.out, "src"), exist_ok=True)
    plt = style.use()
    from gs.style import charts
    jobs = {"main": lambda: fig_main(exp, a.out, plt, charts),
            "ablation": lambda: fig_ablation(exp, a.out, plt, charts),
            "diagnostic": lambda: fig_diagnostic(exp, a.out, plt, charts),
            "search": lambda: fig_search(a.session, a.out, plt, charts),
            "inset": lambda: fig_teaser_inset(exp, a.out, plt, charts),
            "table": lambda: table_ablation(exp, a.out)}
    for k, fn in jobs.items():
        if a.only and k not in a.only:
            continue
        r = fn()
        print(k, r if isinstance(r, list) else "written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
