"""Lint a folder of paper figures before they go into the manuscript: `researchrsi fig check`. Standard library only (pypdf
or poppler's pdffonts used when present). `researchrsi fig tikz` (gs/tikzbuild.py) compiles TikZ figures.

Checks, per PDF in the folder (recursively, skipping src/, data/ and build/):
  fonts      every font is embedded and none is a Type 3 font (matplotlib: set pdf.fonttype 42); with --fonts, every
             font's name contains one of the given names (math fonts are always allowed)
  raster     the PDF holds no raster image, unless --allow-raster names it (photographs, scans, image grids)
  size       the page is not wider than the venue's text width (ICLR 2025: 5.5 in) and not taller than a page
  text       the text drawn in the PDF has no em dash
  naming     the file is fig_<name>.pdf in lower case (a warning)
  png        a PNG preview with the same stem exists (a warning)
Exit 1 on any problem; warnings do not fail.

  researchrsi fig check <figures dir> [--allow-raster fig_qualitative] [--max-width 5.5] [--fonts Times] [--json out.json]
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

MATH_FONTS = ("LatinModernMath", "LMMath", "LMRoman", "CMMI", "CMSY", "CMEX", "CMR", "MSAM", "MSBM", "Symbol")
EM_DASH = "\u2014"
NAME_RE = re.compile(r"^fig_[a-z0-9_]+$")
SKIP_DIRS = ("src", "data", "build")


def pdffonts(path):
    """[(name, type, embedded)] from poppler's pdffonts, or None when it is not available."""
    exe = shutil.which("pdffonts")
    if not exe:
        return None
    r = subprocess.run([exe, path], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return None
    rows = []
    for line in r.stdout.splitlines()[2:]:
        # name type encoding emb sub uni object ID; the type may hold spaces ("CID TrueType", "Type 3")
        m = re.match(r"^(\S+)\s+(.+?)\s+(\S+)\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+(\d+)\s+(\d+)$", line.strip())
        if m:
            rows.append((m.group(1), m.group(2), m.group(4) == "yes"))
    return rows


def pypdf_scan(path):
    """(fonts, image count, page sizes in inches) with pypdf; (None, None, None) without it."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None, None, None
    try:
        reader = PdfReader(path)
    except Exception:  # noqa: BLE001
        return None, None, None
    fonts, images, sizes = [], 0, []
    for page in reader.pages:
        box = page.mediabox
        sizes.append((float(box.width) / 72, float(box.height) / 72))
        res = page.get("/Resources") or {}
        fdict = res.get("/Font") or {}
        for k in fdict:
            f = fdict[k].get_object()
            name = str(f.get("/BaseFont", "?"))
            sub = str(f.get("/Subtype", "?"))
            desc = f.get("/FontDescriptor")
            emb = True
            if sub == "/Type0":
                try:
                    desc = f["/DescendantFonts"][0].get_object().get("/FontDescriptor")
                except Exception:  # noqa: BLE001
                    desc = None
            if desc is not None:
                emb = any(k2 in desc.get_object() for k2 in ("/FontFile", "/FontFile2", "/FontFile3"))
            elif sub != "/Type3":
                emb = False
            fonts.append((name.lstrip("/"), sub.lstrip("/"), emb))
        xo = res.get("/XObject") or {}
        for k in xo:
            try:
                if xo[k].get_object().get("/Subtype") == "/Image":
                    images += 1
            except Exception:  # noqa: BLE001
                pass
    return fonts, images, sizes


def raw_scan(path):
    """A crude scan of the PDF bytes when pypdf is missing: page sizes from MediaBox, Type 3 fonts, images."""
    with open(path, "rb") as f:
        data = f.read()
    sizes = [(float(m.group(3)) - float(m.group(1))) / 72 for m in
             re.finditer(rb"/MediaBox\s*\[\s*([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)\s*\]", data)]
    heights = [(float(m.group(4)) - float(m.group(2))) / 72 for m in
               re.finditer(rb"/MediaBox\s*\[\s*([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)\s*\]", data)]
    type3 = len(re.findall(rb"/Subtype\s*/Type3", data))
    images = len(re.findall(rb"/Subtype\s*/Image", data))
    return list(zip(sizes, heights)), type3, images


def pdf_text(path):
    try:
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(path).pages)
    except Exception:  # noqa: BLE001
        exe = shutil.which("pdftotext")
        if not exe:
            return ""
        r = subprocess.run([exe, path, "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        return r.stdout if r.returncode == 0 else ""


def check_pdf(path, allow_raster, max_width, fonts_allowed=()):
    problems, warnings = [], []
    stem = os.path.splitext(os.path.basename(path))[0]
    if not NAME_RE.match(stem):
        warnings.append(f"name: '{stem}' is not fig_<lowercase_name>")
    if not os.path.exists(os.path.splitext(path)[0] + ".png"):
        warnings.append("png: no PNG preview with the same stem")
    fonts = pdffonts(path)
    pf, images, sizes = pypdf_scan(path)
    if fonts is None:
        fonts = pf
    if images is None:
        sizes_raw, type3, images = raw_scan(path)
        sizes = sizes_raw
        if fonts is None:
            warnings.append("fonts: neither pdffonts nor pypdf is available; only Type 3 fonts were looked for")
            if type3:
                problems.append(f"fonts: {type3} Type 3 font(s) (set pdf.fonttype 42 in matplotlib)")
    if fonts is not None:
        if not fonts:
            warnings.append("fonts: no text in the PDF (labels missing, or text drawn as outlines)")
        for name, ftype, emb in fonts:
            base = name.split("+", 1)[-1]
            if not emb:
                problems.append(f"fonts: {base} is not embedded")
            if "Type 3" in ftype or ftype == "Type3":
                problems.append(f"fonts: {base} is a Type 3 font (set pdf.fonttype 42 in matplotlib)")
            if fonts_allowed and not any(x.replace(" ", "") in base.replace(" ", "")
                                         for x in tuple(fonts_allowed) + MATH_FONTS):
                problems.append(f"fonts: {base} is not one of {', '.join(fonts_allowed)} (or a math font)")
    if images:
        if stem in allow_raster:
            warnings.append(f"raster: {images} raster image(s), allowed by --allow-raster")
        else:
            problems.append(f"raster: {images} raster image(s) inside a vector figure (--allow-raster {stem} if "
                            "it is a photograph or scan)")
    if sizes:
        w, h = sizes[0]
        if w > max_width + 0.05:
            problems.append(f"size: page width {w:.2f} in exceeds the text width {max_width} in")
        if h > 9.0:
            warnings.append(f"size: page height {h:.2f} in; a figure this tall will not fit a page with its caption")
    if EM_DASH in pdf_text(path):
        problems.append("text: contains an em dash")
    return problems, warnings


def figure_pdfs(folder):
    pdfs = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        pdfs += [os.path.join(root, f) for f in files if f.lower().endswith(".pdf")]
    return sorted(pdfs)


def check_folder(folder, allow_raster=(), max_width=5.5, fonts_allowed=()):
    """{relative path: {"problems": [...], "warnings": [...]}} for every figure PDF under `folder`."""
    report = {}
    for p in figure_pdfs(folder):
        problems, warnings = check_pdf(p, set(allow_raster), max_width, fonts_allowed)
        report[os.path.relpath(p, folder).replace(os.sep, "/")] = {"problems": problems, "warnings": warnings}
    return report


def cmd_check(a):
    report = check_folder(a.folder, a.allow_raster, a.max_width, a.fonts or ())
    if not report:
        print(f"no PDF under {a.folder}")
        return 1
    bad = 0
    for rel, r in report.items():
        bad += bool(r["problems"])
        print(f"{'FAIL' if r['problems'] else 'ok  '} {rel}")
        for s in r["problems"]:
            print(f"       problem: {s}")
        for s in r["warnings"]:
            print(f"       warning: {s}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
    print(f"{len(report)} figure(s), {bad} with problems")
    return 1 if bad else 0


def add_parsers(sub):
    from . import tikzbuild
    top = sub.add_parser("fig", help="paper figures: check, tikz, kit, style, plan, plot, critique, gate",
                         description=__doc__,
                         formatter_class=argparse.RawDescriptionHelpFormatter)
    fs = top.add_subparsers(dest="fig_cmd", metavar="<subcommand>")
    fs.required = True
    p = fs.add_parser("check", help="lint the figure PDFs of a folder; exit 1 on problems")
    p.add_argument("folder")
    p.add_argument("--allow-raster", nargs="*", default=[], help="stems of figures that may hold raster images")
    p.add_argument("--max-width", type=float, default=5.5, help="text width in inches (ICLR 2025: 5.5)")
    p.add_argument("--fonts", nargs="*", help="font names every figure must use (default: any embedded font)")
    p.add_argument("--json", help="write the report here")
    p.set_defaults(fn=cmd_check)
    tikzbuild.add_subparser(fs)
    from . import figteam
    figteam.add_subparsers(fs)


if __name__ == "__main__":
    sys.exit(__import__("gs.cli").cli.main(["fig"] + sys.argv[1:]))
