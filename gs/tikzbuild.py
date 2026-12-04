"""Compile a TikZ figure into a PDF and a PNG preview: `researchrsi fig tikz`. Standard library only.

  researchrsi fig tikz <figure.tex ...> [--out <figures dir>] [--dpi 200] [--engine lualatex|pdflatex|xelatex|tectonic] [--keep]

The .tex file is a `standalone` document. The neutral preamble in templates/paper/fig/preamble.tex is on the search
path, so a figure may start with `\\documentclass[tikz,border=3pt]{standalone}` and `\\input{preamble}`. It compiles in
a temporary folder, so no .aux or .log files land in the figures folder; the log is printed on failure. Output:
<out>/<stem>.pdf and <stem>.png (the PNG needs poppler's pdftoppm).
"""
import os
import shutil
import subprocess
import tempfile

from . import state as S

HERE = os.path.dirname(os.path.abspath(__file__))
FIG_TEMPLATES = os.path.join(os.path.dirname(HERE), "templates", "paper", "fig")
FONT_DIR = os.path.join(HERE, "style", "fonts")
# XeTeX-based engines first: the house preamble needs fontspec for its fonts (pdfLaTeX falls back to TeX Gyre).
ENGINES = ("lualatex", "xelatex", "tectonic", "pdflatex")


def pick_engine(want=None):
    if want:
        return want, shutil.which(want)
    for e in ENGINES:
        if shutil.which(e):
            return e, shutil.which(e)
    return None, None


def write_fontdir(work):
    """gsfontdir.tex in the build folder: the path of the style kit's fonts for fontspec (XeTeX, LuaTeX)."""
    path = FONT_DIR.replace(os.sep, "/").rstrip("/") + "/"
    with open(os.path.join(work, "gsfontdir.tex"), "w", encoding="utf-8") as f:
        f.write("\\def\\gsfontdir{" + path + "}\n")


def build(tex, out_dir, dpi=200, keep=False, engine=None):
    tex = os.path.abspath(tex)
    if not os.path.isfile(tex):
        S.die(f"{tex} not found")
    stem = os.path.splitext(os.path.basename(tex))[0]
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    name, exe = pick_engine(engine)
    if not exe:
        S.die(f"{engine} not found" if engine else "no TeX engine found (lualatex, pdflatex, xelatex or tectonic)")
    work = tempfile.mkdtemp(prefix="tikz-")
    try:
        env = dict(os.environ)
        sep = ";" if os.name == "nt" else ":"
        write_fontdir(work)
        # the figure's own folder first (for \input of data or sibling files), then the house preamble and icons,
        # then the build folder (gsfontdir.tex, which points the preamble at the style kit's fonts)
        env["TEXINPUTS"] = sep.join([os.path.dirname(tex), FIG_TEMPLATES, work, ""]) + env.get("TEXINPUTS", "")
        if name == "tectonic":
            cmd = [exe, "--keep-logs", "--outdir", work, "-Z", f"search-path={os.path.dirname(tex)}",
                   "-Z", f"search-path={FIG_TEMPLATES}", "-Z", f"search-path={work}", tex]
        else:
            cmd = [exe, "-interaction=nonstopmode", "-halt-on-error", f"-output-directory={work}", tex]
        r = subprocess.run(cmd, cwd=os.path.dirname(tex), env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        pdf = os.path.join(work, stem + ".pdf")
        if r.returncode != 0 or not os.path.exists(pdf):
            log = os.path.join(work, stem + ".log")
            lines = S.read(log).splitlines() if os.path.exists(log) else (r.stdout + r.stderr).splitlines()
            errs = [i for i, ln in enumerate(lines) if ln.startswith("!")]
            start = max(0, (errs[0] - 2) if errs else len(lines) - 40)
            S.die(f"{name} failed for {tex}\n" + "\n".join(lines[start:start + 40]))
        out_pdf = os.path.join(out_dir, stem + ".pdf")
        shutil.copy(pdf, out_pdf)
        png = rasterize(out_pdf, dpi)
        print(f"wrote {out_pdf}" + (f" and {png}" if png else " (no PNG: pdftoppm not found)"))
        return out_pdf
    finally:
        if keep:
            print(f"build folder kept: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


def rasterize(pdf, dpi=200):
    """A PNG preview next to the PDF with pdftoppm. Returns the PNG path or None."""
    exe = shutil.which("pdftoppm")
    if not exe:
        return None
    stem = os.path.splitext(pdf)[0]
    r = subprocess.run([exe, "-png", "-r", str(dpi), "-singlefile", pdf, stem], capture_output=True, text=True)
    return stem + ".png" if r.returncode == 0 else None


def cmd_tikz(a):
    for t in a.tex:
        build(t, a.out, a.dpi, a.keep, a.engine)
    return 0


def add_subparser(fs):
    """`researchrsi fig tikz`, added to the `researchrsi fig` parser of gs/figcheck.py."""
    p = fs.add_parser("tikz", help="compile TikZ figures into PDF and PNG", description=__doc__)
    p.add_argument("tex", nargs="+")
    p.add_argument("--out", default="figures")
    p.add_argument("--dpi", type=int, default=200)
    p.add_argument("--engine", choices=ENGINES)
    p.add_argument("--keep", action="store_true", help="keep the temporary build folder")
    p.set_defaults(fn=cmd_tikz)
