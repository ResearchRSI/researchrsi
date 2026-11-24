"""Booktabs tables in the house style, from numbers a script read out of result files. Standard library only.

    from gs.style import tables
    tex = tables.table(
        columns=[tables.Col("Method", kind="text"),
                 tables.Col("Objective", decimals=4, better="lower", sd=True),
                 tables.Col("Gain vs ROCP", decimals=4, better="higher", signed=True)],
        rows=[["ROCP", (0.2738, 0.0001), 0.0], ["Ours", (0.2717, 0.0001), 0.0021]],
        ours="Ours", caption="...", label="tab:main")
    open("tables/tab_main.tex", "w").write(tex)

Rules it applies: a gray header, our row shaded, the best value per column in bold (by the column's `better`), the
same decimals down a column, mean +- sd as "0.27 $\\pm$ 0.01", minus signs as math minus, and no placeholder cells:
a missing value raises an error instead of printing "-" (restructure the table or report the 0).
"""

PM = r" $\pm$ "


class Col:
    def __init__(self, name, kind="num", decimals=2, better=None, sd=False, signed=False, align=None, scale=1.0,
                 percent=False):
        self.name = name
        self.kind = kind              # "num" or "text"
        self.decimals = decimals
        self.better = better          # "higher", "lower" or None (no bold)
        self.sd = sd                  # cells are (mean, sd)
        self.signed = signed          # write a + on positive values
        self.align = align or ("l" if kind == "text" else "r")
        self.scale = scale
        self.percent = percent


class MissingCell(ValueError):
    pass


def esc(s):
    """Escape LaTeX specials in plain text; text that already holds math or a command is kept as written."""
    s = str(s)
    if "$" in s or "\\" in s:
        return s
    for a, b in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("_", r"\_"), ("#", r"\#")):
        s = s.replace(a, b)
    return s


def num(v, d, signed=False):
    s = f"{v:.{d}f}"
    if s.startswith("-"):
        if float(s) == 0:
            s = s[1:]
        else:
            return "$-$" + s[1:]
    if signed and float(s) > 0:
        return "$+$" + s
    return s


def _mean(cell):
    return cell[0] if isinstance(cell, (tuple, list)) else cell


def table(columns, rows, ours=None, caption=None, label=None, placement="t", note=None, size=r"\small",
          second=False, header_better=True):
    """A complete table environment as LaTeX text."""
    for i, r in enumerate(rows):
        if len(r) != len(columns):
            raise MissingCell(f"row {i} has {len(r)} cells for {len(columns)} columns")
        for c, v in zip(columns, r):
            if v is None or (isinstance(v, str) and v.strip() in ("", "-", "--", "n/a")):
                raise MissingCell(f"row {i}, column {c.name!r}: no value. Restructure the table or report the 0; "
                                  "placeholder cells are not allowed")
    best, runner = {}, {}
    for j, c in enumerate(columns):
        if c.kind != "num" or not c.better:
            continue
        vals = sorted({round(_mean(r[j]) * c.scale, c.decimals) for r in rows}, reverse=(c.better == "higher"))
        if vals:
            best[j] = vals[0]
        if len(vals) > 1:
            runner[j] = vals[1]
    out = [r"\begin{table}[" + placement + "]", r"\centering", size]
    if caption:
        out.append(r"\caption{" + caption + "}")
    if label:
        out.append(r"\label{" + label + "}")
    out.append(r"\begin{tabular}{" + "".join(c.align for c in columns) + "}")
    out.append(r"\toprule")
    heads = []
    for c in columns:
        h = esc(c.name)
        if header_better and c.better == "lower":
            h += r"\gslower"
        elif header_better and c.better == "higher":
            h += r"\gshigher"
        heads.append(h)
    out.append(r"\gsheader " + " & ".join(heads) + r" \\")
    out.append(r"\midrule")
    for r in rows:
        cells = []
        for j, (c, v) in enumerate(zip(columns, r)):
            if c.kind == "text":
                cells.append(esc(v))
                continue
            m = _mean(v) * c.scale
            s = num(m, c.decimals, c.signed)
            if c.percent:
                s += r"\%"
            if c.sd and isinstance(v, (tuple, list)):
                s += PM + num(v[1] * c.scale, c.decimals)
            key = round(m, c.decimals)
            if j in best and key == best[j]:
                s = r"\gsbest{" + s + "}"
            elif second and j in runner and key == runner[j]:
                s = r"\gssecond{" + s + "}"
            cells.append(s)
        line = " & ".join(cells) + r" \\"
        if ours is not None and str(r[0]) == str(ours):
            line = r"\gsoursrow " + line
        out.append(line)
    out.append(r"\bottomrule")
    out.append(r"\end{tabular}")
    if note:
        out.append(r"\par\smallskip{\footnotesize " + note + "}")
    out.append(r"\end{table}")
    return "\n".join(out) + "\n"
