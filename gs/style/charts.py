"""Chart helpers in the house style. Each draws into a given axes and returns what it drew, so a figure script keeps
full control of layout. Needs matplotlib and numpy; call `style.use()` first.

    grouped_bars   aggregate comparison: mean bars, sd error bars, one dot per seed
    boxes          per-item distributions: box plots with the points on top
    dumbbell       paired change per item (baseline to ours), with the change written at the end
    heatmap        a signed grid (e.g. gain per cell) on a diverging map centered at zero, values in the cells
    curve          a value over rounds or steps, with an optional band and a best-so-far step line
    legend_above   one legend row above the axes, off the data
"""
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from .. import style as S


def _jitter(n, width, seed=0):
    rng = np.random.default_rng(seed)
    return (rng.random(n) - 0.5) * width if n > 1 else np.zeros(n)


def fmt_num(v, decimals=2):
    s = f"{v:.{decimals}f}"
    return s.replace("-", "−")


def grouped_bars(ax, groups, methods, values, colors, ours=None, decimals=None, bar_width=None, show_seeds=True,
                 errors="sd", ylabel=None, value_labels=False, ylim=None, hatch_reference=()):
    """Bars of the mean per (group, method), sd (or 95% CI with errors="ci95") error bars, and one dot per seed.
    A cell with a single value (one run) gets a plain bar with no error bar; say so in the caption.

    values: {method: [per-group list of per-seed values]} (a per-group scalar is one seed).
    A bar whose mean is near zero still gets its value written, so no bar reads as missing."""
    n_m = len(methods)
    bw = bar_width or min(0.8 / n_m, 0.28)
    x = np.arange(len(groups))
    drawn = {}
    all_vals = []
    for j, m in enumerate(methods):
        off = (j - (n_m - 1) / 2) * bw
        per = [np.atleast_1d(np.asarray(v, float)) for v in values[m]]
        means = np.array([p.mean() for p in per])
        if errors == "ci95":
            err = np.array([1.96 * p.std(ddof=1) / np.sqrt(len(p)) if len(p) > 1 else 0.0 for p in per])
        else:
            err = np.array([p.std(ddof=1) if len(p) > 1 else 0.0 for p in per])
        c = colors[m]
        is_ours = (m == ours)
        bars = ax.bar(x + off, means, bw * 0.88, color=S.fill_of(c) if not is_ours else c,
                      edgecolor=c, linewidth=0.8, zorder=2, hatch="////" if m in hatch_reference else None)
        multi = np.array([len(p) > 1 for p in per])   # a single run has no spread: no error bar, not a zero one
        if multi.any():
            ax.errorbar((x + off)[multi], means[multi], yerr=err[multi], fmt="none",
                        ecolor=S.INK if is_ours else S.text_color(c), elinewidth=0.7, capsize=1.6, capthick=0.7,
                        zorder=4)
        if show_seeds:
            for i, p in enumerate(per):
                if len(p) > 1:
                    ax.scatter(x[i] + off + _jitter(len(p), bw * 0.45, seed=i * 31 + j), p, s=4.5,
                               color=S.WHITE if is_ours else c, edgecolor=S.OURS_DARK if is_ours else S.WHITE,
                               linewidth=0.35, zorder=5)
        drawn[m] = bars
        all_vals += [v for p in per for v in p]
        if value_labels:
            d = decimals if decimals is not None else 2
            for i, (mu, e) in enumerate(zip(means, err)):
                ax.text(x[i] + off, mu + e + 0.01 * (np.ptp(all_vals) or 1), fmt_num(mu, d), ha="center",
                        va="bottom", fontsize=S.MIN_PT, color=S.text_color(c), zorder=6)
    ax.set_xticks(x)
    ax.set_xticklabels(groups)
    ax.tick_params(axis="x", length=0)
    if ylabel:
        ax.set_ylabel(ylabel)
    if ylim:
        ax.set_ylim(*ylim)
    ax.yaxis.grid(True, zorder=0)
    return drawn


def boxes(ax, data, order, colors, ours=None, ylabel=None, points=True, width=0.55, horizontal=False):
    """Box plots (median, IQR, whiskers at 1.5 IQR) with every point drawn on top."""
    vals = [np.asarray(data[k], float) for k in order]
    bp = ax.boxplot(vals, widths=width, patch_artist=True, showfliers=not points, vert=not horizontal,
                    medianprops=dict(color=S.INK, linewidth=1.0),
                    whiskerprops=dict(color=S.INK_SOFT, linewidth=0.6),
                    capprops=dict(color=S.INK_SOFT, linewidth=0.6))
    for k, patch in zip(order, bp["boxes"]):
        c = colors[k]
        patch.set_facecolor(S.OURS_LIGHT if k == ours else S.fill_of(c))
        patch.set_edgecolor(c)
        patch.set_linewidth(0.9 if k == ours else 0.7)
    if points:
        for i, (k, v) in enumerate(zip(order, vals)):
            pos = i + 1 + _jitter(len(v), width * 0.55, seed=i)
            xy = (v, pos) if horizontal else (pos, v)
            ax.scatter(*xy, s=4, color=colors[k], edgecolor=S.WHITE, linewidth=0.3, zorder=5, alpha=0.9)
    labels = list(order)
    if horizontal:
        ax.set_yticks(range(1, len(order) + 1))
        ax.set_yticklabels(labels)
        ax.xaxis.grid(True, zorder=0)
        if ylabel:
            ax.set_xlabel(ylabel)
    else:
        ax.set_xticks(range(1, len(order) + 1))
        ax.set_xticklabels(labels)
        ax.yaxis.grid(True, zorder=0)
        if ylabel:
            ax.set_ylabel(ylabel)
    ax.tick_params(axis="x" if not horizontal else "y", length=0)
    return bp


def dumbbell(ax, labels, before, after, color_before, color_after, label_before=None, label_after=None,
             lower_is_better=False, decimals=4, change_label=True, sort=False, xlabel=None):
    """One row per item: a line from `before` to `after`, a dot at each end, and the change written at the right.
    Rows where `after` is better are drawn in the `after` color; worse rows in oxblood, so a loss is never hidden."""
    b = np.asarray(before, float)
    a = np.asarray(after, float)
    labels = list(labels)
    idx = np.arange(len(labels))
    if sort:
        order = np.argsort(a - b)[::-1] if not lower_is_better else np.argsort(a - b)
        b, a, labels = b[order], a[order], [labels[i] for i in order]
    y = idx[::-1]
    lo, hi = min(b.min(), a.min()), max(b.max(), a.max())
    span = (hi - lo) or abs(hi) or 1.0
    for yi, bi, ai in zip(y, b, a):
        better = ai < bi if lower_is_better else ai > bi
        lc = color_after if better else S.OXBLOOD
        ax.plot([bi, ai], [yi, yi], color=S.mix(lc, S.WHITE, 0.35), linewidth=2.2, solid_capstyle="round", zorder=2)
        ax.scatter([bi], [yi], s=16, color=S.WHITE, edgecolor=color_before, linewidth=1.0, zorder=3)
        ax.scatter([ai], [yi], s=18, color=color_after, edgecolor=S.WHITE, linewidth=0.5, zorder=4)
        if change_label:
            d = ai - bi
            ax.text(hi + 0.04 * span, yi, ("+" if d > 0 else "") + fmt_num(d, decimals), va="center", ha="left",
                    fontsize=S.MIN_PT, color=S.text_color(lc))
    ax.set_yticks(y)
    ax.set_yticklabels(labels)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    ax.set_xlim(lo - 0.06 * span, hi + 0.24 * span)
    ax.xaxis.grid(True, zorder=0)
    if xlabel:
        ax.set_xlabel(xlabel)
    handles = [Line2D([], [], marker="o", linestyle="none", markersize=4.2, markerfacecolor=S.WHITE,
                      markeredgecolor=color_before, markeredgewidth=1.0, label=label_before or "Before"),
               Line2D([], [], marker="o", linestyle="none", markersize=4.4, markerfacecolor=color_after,
                      markeredgecolor=S.WHITE, label=label_after or "After")]
    return handles


def diverging_cmap():
    return LinearSegmentedColormap.from_list("gs_diverging", list(S.DIVERGING))


def sequential_cmap():
    return LinearSegmentedColormap.from_list("gs_sequential", list(S.SEQUENTIAL))


def heatmap(ax, matrix, row_labels, col_labels, center=0.0, decimals=2, scale=1.0, cbar_label=None,
            annotate=True, signed=True, vmax=None):
    """A grid of values on the diverging map, centered at `center`; each cell shows its value (times `scale`) in a
    text color that reads on the cell."""
    m = np.asarray(matrix, float)
    if signed:
        lim = vmax or (np.nanmax(np.abs(m - center)) or 1.0)
        norm = TwoSlopeNorm(vcenter=center, vmin=center - lim, vmax=center + lim)
        cmap = diverging_cmap()
    else:
        norm = None
        cmap = sequential_cmap()
    # pcolormesh, not imshow: the cells stay vector shapes in the PDF (no raster image inside a vector figure)
    im = ax.pcolormesh(np.arange(m.shape[1] + 1) - 0.5, np.arange(m.shape[0] + 1) - 0.5, np.ma.masked_invalid(m),
                       cmap=cmap, norm=norm, edgecolors=S.WHITE, linewidth=1.2, antialiased=True)
    ax.set_xlim(-0.5, m.shape[1] - 0.5)
    ax.set_ylim(m.shape[0] - 0.5, -0.5)
    ax.set_xticks(range(len(col_labels)))
    ax.set_xticklabels(col_labels)
    ax.set_yticks(range(len(row_labels)))
    ax.set_yticklabels(row_labels)
    ax.tick_params(length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    if annotate:
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                v = m[i, j]
                if np.isnan(v):
                    continue
                rgba = im.cmap(im.norm(v))
                hexc = "#%02X%02X%02X" % tuple(int(255 * c) for c in rgba[:3])
                tc = S.WHITE if S.contrast(S.WHITE, hexc) > S.contrast(S.INK, hexc) else S.INK
                s = fmt_num(v * scale, decimals)
                if signed and v * scale > 0:
                    s = "+" + s
                ax.text(j, i, s, ha="center", va="center", fontsize=S.MIN_PT, color=tc)
    cb = None
    if cbar_label is not None:
        cb = ax.figure.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
        cb.outline.set_visible(False)
        cb.solids.set_rasterized(False)   # keep the color bar vector, like the cells
        cb.ax.tick_params(length=0, labelsize=S.MIN_PT)
        cb.set_label(cbar_label, fontsize=S.MIN_PT + 0.5)
    return im, cb


def curve(ax, x, series, colors, ours=None, bands=None, best_so_far=None, lower_is_better=False, xlabel=None,
          ylabel=None, markers=True, step=False):
    """Lines over rounds or steps. series: {name: values}; bands: {name: (low, high)}; best_so_far: a name whose
    running best is drawn as a step line in the same color."""
    x = np.asarray(x, float)
    out = {}
    for name, ys in series.items():
        ys = np.asarray(ys, float)
        c = colors[name]
        lw = 1.6 if name == ours else 1.1
        if bands and name in bands:
            lo, hi = bands[name]
            ax.fill_between(x, lo, hi, color=S.fill_of(c), alpha=0.9, linewidth=0, zorder=1)
        kw = dict(color=c, linewidth=lw, zorder=3, label=name)
        if markers:
            kw.update(marker="o", markersize=3.2, markerfacecolor=c if name == ours else S.WHITE,
                      markeredgecolor=c, markeredgewidth=0.8)
        out[name] = ax.step(x, ys, where="post", **kw) if step else ax.plot(x, ys, **kw)
        if best_so_far == name:
            run = np.minimum.accumulate(ys) if lower_is_better else np.maximum.accumulate(ys)
            ax.step(x, run, where="post", color=c, linewidth=0.9, linestyle=(0, (3, 1.5)), zorder=2)
    ax.yaxis.grid(True, zorder=0)
    if xlabel:
        ax.set_xlabel(xlabel)
    if ylabel:
        ax.set_ylabel(ylabel)
    return out


def method_handles(colors, order, ours=None, kind="patch"):
    hs = []
    for m in order:
        c = colors[m]
        if kind == "patch":
            hs.append(Patch(facecolor=c if m == ours else S.fill_of(c), edgecolor=c, linewidth=0.8, label=m))
        else:
            hs.append(Line2D([], [], color=c, marker="o", markersize=3.2, label=m))
    return hs


def legend_above(ax_or_fig, handles, ncol=None, y=1.02, x=0.0, loc="lower left", **kw):
    """One legend row above the axes (or the figure), left-aligned with the panel, never on the data."""
    ncol = ncol or len(handles)
    if hasattr(ax_or_fig, "transAxes"):
        return ax_or_fig.legend(handles=handles, loc=loc, bbox_to_anchor=(x, y), ncol=ncol, frameon=False,
                                columnspacing=1.0, handletextpad=0.4, borderaxespad=0.0, **kw)
    return ax_or_fig.legend(handles=handles, loc=loc, bbox_to_anchor=(x, y), ncol=ncol, frameon=False,
                            columnspacing=1.0, handletextpad=0.4, **kw)


def header(ax, title, handles=None, ncol=None, gap=0.025, size=8.0, color=None, top=None):
    """A panel title with an optional legend row under it, both above the axes and left-aligned with it, measured
    so they never overlap each other or the data. Returns the title. With `top` (axes fraction, e.g. the highest
    title of a row of panels) the title sits at that height and the legend hangs right under it, so titles of
    neighboring panels share one baseline."""
    fig = ax.figure
    if top is not None:
        t = S.title(ax, 0.0, top, title, size=size, color=color, transform=ax.transAxes, va="bottom")
        if handles:
            ncol = ncol or len(handles)
            ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.0, top - gap * 0.4), ncol=ncol,
                      frameon=False, columnspacing=1.0, handletextpad=0.4, borderaxespad=0.0)
        return t
    y = 1.0 + gap
    if handles:
        leg = legend_above(ax, handles, ncol=ncol, y=y, x=0.0)
        fig.canvas.draw()
        bb = leg.get_window_extent(renderer=fig.canvas.get_renderer())
        y += bb.height / ax.get_window_extent().height + gap * 0.6
    return S.title(ax, 0.0, y, title, size=size, color=color, transform=ax.transAxes, va="bottom")


def align_headers(specs):
    """Headers for a row of panels with one shared title baseline. specs: [(ax, title, handles, ncol)]."""
    first = [header(ax, t, h, n) for ax, t, h, n in specs]
    top = max(t.get_position()[1] for t in first)
    for (ax, t, h, n), old in zip(specs, first):
        old.remove()
        if ax.get_legend() is not None:
            ax.get_legend().remove()
    return [header(ax, t, h, n, top=top) for ax, t, h, n in specs]
