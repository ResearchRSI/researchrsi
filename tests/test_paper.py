"""Tests for `researchrsi paper` (gs/paper.py), `researchrsi fig` (gs/figcheck.py, gs/tikzbuild.py) and hook gate G5
(gs/hooks/g5_paper.py, the vendored PaperAnchor), ported from the paper-writing skill's tests and extended.

Run:  python3 -m unittest discover -s plugin/tests -p test_paper.py
Each test works in a temporary folder and needs no network. A build test runs only when a TeX engine (latexmk with
pdflatex, pdflatex, or tectonic, also looked for in ~/.local/bin) is available; it is skipped otherwise.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
FIX = os.path.join(HERE, "fixtures")
GS = [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); from gs.cli import main; "
      "sys.exit(main())", PLUGIN]
sys.path.insert(0, PLUGIN)

from gs import cli, figcheck, paper as P  # noqa: E402
from gs.hooks import g5_paper as G5  # noqa: E402


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def write(p, s):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def problems(out):
    return [ln for ln in out.splitlines() if ln.startswith("problem")]


def warnings_(out):
    return [ln for ln in out.splitlines() if ln.startswith("warning")]


def tex_env():
    """The environment with ~/.local/bin on PATH when a tectonic binary sits there."""
    env = dict(os.environ)
    local = os.path.join(os.path.expanduser("~"), ".local", "bin")
    if os.path.isfile(os.path.join(local, "tectonic")):
        env["PATH"] = local + os.pathsep + env.get("PATH", "")
    return env


def have_tex(env):
    path = env.get("PATH")
    return bool((shutil.which("latexmk", path=path) and shutil.which("pdflatex", path=path))
                or shutil.which("pdflatex", path=path) or shutil.which("tectonic", path=path))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gs-paper-"))
        self.env = dict(os.environ)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def gs(self, *args, cwd=None, env=None):
        r = subprocess.run(GS + list(args), cwd=cwd or self.tmp, env=env or self.env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        r.out = r.stdout + r.stderr
        return r

    def fresh(self, name="p", venue="article"):
        d = os.path.join(self.tmp, name, "paper", "toy-v1")
        r = self.gs("paper", "init", "--dir", d, "--venue", venue, "--name", "Gate", "--title", "Gate: A Toy Title",
                    "--kits", os.path.join(self.tmp, "kits"))
        self.assertEqual(r.returncode, 0, r.out)
        return d

    def experiment(self, name="p", slug="toy"):
        e = os.path.join(self.tmp, name, "research", "experiments", slug)
        shutil.copytree(os.path.join(FIX, "plan"), e)
        shutil.copytree(os.path.join(FIX, "analysis"), os.path.join(e, "analysis"))
        return e

    def fill_outline(self, d, claims=("C0", "C1")):
        s = read(os.path.join(d, "outline.md"))
        s = s.replace("<The task, and what \"better\" means for the people who do it.>", "Gates fix the toy baseline.")
        s = s.replace("<The limitation of the prior method G that this paper resolves, from the verified limitation "
                      "set.>", "The baseline ignores layer depth.")
        s = s.replace("<What the method does that G does not.>", "A gate per layer.")
        rows = "\n".join(f"| {c} | supports / confirmatory | Table 1 | the gain |" for c in claims)
        head = "| claim | verdict / status | where it appears | wording in the paper |\n|---|---|---|---|"
        s = s.replace(head, head + "\n" + rows)
        write(os.path.join(d, "outline.md"), s)

    def omit(self, d, row="| C2 | C2 | inconclusive | 3 seeds only | yes |"):
        write(os.path.join(d, "omitted.md"), read(os.path.join(d, "omitted.md")) + row + "\n")


class Init(Base):
    def test_article_kit(self):
        d = self.fresh()
        for f in ("main.tex", "mode.tex", "outline.md", "omitted.md", "paper.json", "references.bib",
                  "gs-article.sty", "sections/3_method.tex", "sections/5_ablations.tex", "figures/src", "inputs"):
            self.assertTrue(os.path.exists(os.path.join(d, f)), f)
        meta = jload((os.path.join(d, "paper.json")))
        self.assertEqual((meta["name"], meta["format"], meta["venue"]), ("Gate", "article", "article"))
        self.assertEqual(meta["results"], [])
        main = read(os.path.join(d, "main.tex"))
        self.assertNotIn("@@", main)
        self.assertIn("\\newcommand{\\paper}{Gate\\xspace}", main)
        self.assertIn("\\bibliography{references}", main)
        r = self.gs("paper", "init", "--dir", d, "--venue", "article", "--name", "X")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("already has a paper.json", r.out)

    def test_iclr_needs_the_fetched_kit(self):
        d = os.path.join(self.tmp, "paper", "v1")
        r = self.gs("paper", "init", "--dir", d, "--name", "Gate", "--kits", os.path.join(self.tmp, "kits"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("researchrsi paper kit --fetch iclr2025", r.out)
        self.assertFalse(os.path.exists(os.path.join(d, "paper.json")))
        r = self.gs("paper", "kit", "--kits", os.path.join(self.tmp, "kits"))
        self.assertIn("not fetched", r.out)
        self.assertIn("ships with the plugin", r.out)

    def test_fetch_checks_every_hash(self):
        src = os.path.join(self.tmp, "dl")
        for name in P.venues()["iclr2025"]["kit"]["fetch"]["files"]:
            write(os.path.join(src, name), "% not the official file\n")
        r = self.gs("paper", "kit", "--fetch", "iclr2025", "--from", src, "--kits", os.path.join(self.tmp, "kits"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("does not match the pinned", r.out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "kits", "iclr2025")))

    def test_fetched_kit_makes_an_iclr_folder(self):
        """With the pinned hashes replaced by those of stand-in files, the fetched-kit path runs end to end."""
        src = os.path.join(self.tmp, "dl")
        V = P.venues()
        files = V["iclr2025"]["kit"]["fetch"]["files"]
        for name in files:
            write(os.path.join(src, name), f"% stand-in for {name}\n")
            files[name] = hashlib.sha256(f"% stand-in for {name}\n".encode()).hexdigest()
        orig = P.venues
        P.venues = lambda: V
        try:
            kits = os.path.join(self.tmp, "kits")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["paper", "kit", "--fetch", "iclr2025", "--from", src, "--kits", kits]), 0)
                d = os.path.join(self.tmp, "paper", "v1")
                self.assertEqual(cli.main(["paper", "init", "--dir", d, "--name", "Gate", "--kits", kits,
                                           "--session", os.path.join(self.tmp, "no-session")]), 0)
        finally:
            P.venues = orig
        meta = jload((os.path.join(d, "paper.json")))
        self.assertEqual(meta["format"], "iclr2025")
        self.assertEqual(meta["page_limit"], 10)
        self.assertTrue(os.path.exists(os.path.join(d, "iclr2025_conference.sty")))
        self.assertFalse(os.path.exists(os.path.join(d, "manifest.json")))
        main = read(os.path.join(d, "main.tex"))
        self.assertIn("\\usepackage{iclr2025_conference,times}", main)
        self.assertIn("\\bibliographystyle{iclr2025_conference}", main)

    def test_bump(self):
        d = self.fresh()
        self.fill_outline(d)
        write(os.path.join(d, "figures", "fig_x.pdf"), "x")
        write(os.path.join(d, "reviews", "round-1", "review.md"), "r")
        d2 = os.path.join(os.path.dirname(d), "toy-v2")
        r = self.gs("paper", "bump", "--dir", d, "--to", d2)
        self.assertEqual(r.returncode, 0, r.out)
        self.assertTrue(os.path.exists(os.path.join(d2, "figures", "fig_x.pdf")))
        self.assertFalse(os.path.exists(os.path.join(d2, "reviews")))
        meta = jload((os.path.join(d2, "paper.json")))
        self.assertEqual(meta["previous_version"], d)
        self.assertIn("researchrsi paper bump", read(os.path.join(d2, "outline.md")))
        self.assertNotEqual(self.gs("paper", "bump", "--dir", d, "--to", d2).returncode, 0)


class Ingest(Base):
    def test_digest_pool_and_results(self):
        e = self.experiment()
        d = self.fresh()
        r = self.gs("paper", "ingest", "--dir", d, "--experiments", e)
        self.assertEqual(r.returncode, 0, r.out)
        dg = read(os.path.join(d, "inputs", "toy", "digest.md"))
        self.assertIn("| C1 | main |", dg)
        self.assertIn("| headline |", dg)
        self.assertRegex(dg, r"\| C2 \|.*\| inconclusive \| exploratory \| omit or discuss")
        pool = jload((os.path.join(d, "inputs", "numbers.json")))
        self.assertIn(84.5, pool["pool"])
        self.assertIn("80.0", pool["quoted"])
        self.assertTrue(os.path.exists(os.path.join(d, "inputs", "toy", "tables.tex")))
        meta = jload((os.path.join(d, "paper.json")))
        self.assertEqual(meta["results"], [os.path.join(e, "analysis", "verdicts.json")])

    def test_verdict_of_record(self):
        e = self.experiment()
        shutil.copy(os.path.join(FIX, "analysis-record", "plan_rules.json"), os.path.join(e, "analysis"))
        d = self.fresh()
        self.gs("paper", "ingest", "--dir", d, "--experiments", e)
        dg = read(os.path.join(d, "inputs", "toy", "digest.md"))
        self.assertIn("Verdict of record: `plan_rules.json`", dg)
        self.assertRegex(dg, r"\| C1 \| main \|.*\| counts against \| confirmatory \| negative result.*overrides researchrsi stats")
        self.assertRegex(dg, r"\| C2 \|.*\| not evaluated \|.*omit; record in omitted.md \(not evaluated\)")
        self.assertRegex(dg, r"\| C0 \|.*\| supports \| confirmatory \| headline")
        pool = jload((os.path.join(d, "inputs", "numbers.json")))
        self.assertIn(0.4, pool["pool"])
        self.fill_outline(d, claims=("C0", "C1"))
        self.omit(d, "| toy:C2 | C2 | not evaluated | C1 counted against | yes |")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertFalse([p for p in problems(r.out) if "uses claim" in p], r.out)

    def test_needs_an_analysis(self):
        d = self.fresh()
        e = os.path.join(self.tmp, "empty")
        os.makedirs(e)
        r = self.gs("paper", "ingest", "--dir", d, "--experiments", e)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no analysis/ folder", r.out)


class Check(Base):
    def ready(self):
        e = self.experiment()
        d = self.fresh()
        self.gs("paper", "ingest", "--dir", d, "--experiments", e)
        self.fill_outline(d)
        self.omit(d)
        return e, d

    def test_numbers(self):
        _, d = self.ready()
        exp = os.path.join(d, "sections", "4_experiments.tex")
        write(exp, "\\section{Experiments}\n\\label{sec:experiments}\nGate reaches 84.5 against 80.6 (gain 3.9, 95\\% CI "
                   "[3.1, 4.7]).\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertFalse([p for p in problems(r.out) if "not traceable" in p], r.out)
        write(exp, "\\section{Experiments}\nGate reaches 91.3 against 80.6.\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([p for p in problems(r.out) if "not traceable" in p and "91.3" in p], r.out)
        write(exp, "\\section{Experiments}\nPrior work reports \\quoted{91.3} on another split.\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertFalse([p for p in problems(r.out) if "not traceable" in p], r.out)
        self.assertTrue([w for w in warnings_(r.out) if "quoted from the literature" in w], r.out)
        write(exp, "\\section{Experiments}\nThe gain is 4.7\\% on D1.\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertFalse([p for p in problems(r.out) if "not traceable" in p], r.out)
        write(exp, "\\section{Experiments}\nGate reaches 91.3\\src{acc} on D1.\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([p for p in problems(r.out) if "91.3" in p], "a \\src tag does not hide the number")

    def test_style(self):
        _, d = self.ready()
        intro = os.path.join(d, "sections", "1_introduction.tex")
        write(intro, "\\section{Introduction}\nA sentence \u2014 with an em dash.\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([p for p in problems(r.out) if "em dash" in p], r.out)
        write(intro, "\\section{Introduction}\nA sentence --- with a TeX em dash. % a comment --- here is fine\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertEqual(sum("em dash" in p for p in problems(r.out)), 1, r.out)
        write(intro, "\\section{Introduction}\nOur novel method is very good and clearly the best.\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([w for w in warnings_(r.out) if "words that need evidence" in w and "novel" in w], r.out)
        write(intro, "\\section{Introduction}\nWe build on prior work~\\citep{nobody2020}.\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([p for p in problems(r.out) if "not in references.bib" in p and "nobody2020" in p], r.out)
        write(os.path.join(d, "references.bib"), "@article{nobody2020, title={T}, author={A}, journal={J}, year={2020}}\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertFalse([p for p in problems(r.out) if "citation keys" in p], r.out)
        write(intro, "\\section{Introduction}\n\\begin{figure}\\includegraphics{figures/fig_missing}\\end{figure}\n")
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([p for p in problems(r.out) if "figure file not found" in p and "fig_missing" in p], r.out)

    def test_todo_count(self):
        d = self.fresh()
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertIn("TODO markers: 9", r.out)
        self.assertFalse([w for w in warnings_(r.out) if w.startswith("warning  main.tex")], r.out)

    def test_outline_and_omitted(self):
        e = self.experiment()
        d = self.fresh()
        self.gs("paper", "ingest", "--dir", d, "--experiments", e)
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertEqual(sum("outline.md: '" in p for p in problems(r.out)), 3, r.out)
        self.fill_outline(d, claims=("C0", "C1"))
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([p for p in problems(r.out) if "neither used" in p and "toy:C2" in p], r.out)
        self.omit(d)
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertFalse([p for p in problems(r.out) if "omitted.md" in p], r.out)
        self.fill_outline(d, claims=("C2",))
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([p for p in problems(r.out) if "uses claim toy:C2" in p], r.out)
        shutil.copytree(e, os.path.join(os.path.dirname(e), "toy2"))
        self.gs("paper", "ingest", "--dir", d, "--experiments", os.path.join(os.path.dirname(e), "toy2"))
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([p for p in problems(r.out) if "ambiguous" in p], r.out)

    def test_format_against_the_session(self):
        root = os.path.join(self.tmp, "proj")
        os.makedirs(root)
        self.assertEqual(self.gs("init", "--problem", "toy", cwd=root, env=dict(self.env, GS_STATE=os.path.join(
            self.tmp, "hookstate"))).returncode, 0)
        d = os.path.join(root, "paper", "v1")
        self.gs("paper", "init", "--dir", d, "--venue", "article", "--name", "Gate", cwd=root)
        r = self.gs("paper", "check", "--dir", d, "--no-build", cwd=root)
        self.assertTrue([p for p in problems(r.out) if "is not the session's 'iclr2025'" in p], r.out)


class Build(Base):
    def test_no_engine_is_reported(self):
        d = self.fresh()
        env = dict(self.env, PATH=os.path.join(self.tmp, "empty-bin"))
        r = subprocess.run(GS + ["paper", "build", "--dir", d], cwd=self.tmp, env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no TeX engine found", r.stdout + r.stderr)

    def test_build(self):
        env = tex_env()
        if not have_tex(env):
            self.skipTest("no TeX engine (latexmk with pdflatex, pdflatex, or tectonic)")
        d = self.fresh()
        r = self.gs("paper", "build", "--dir", d, env=env)
        self.assertEqual(r.returncode, 0, r.out)
        self.assertTrue(os.path.exists(os.path.join(d, "Gate.pdf")))
        r = self.gs("paper", "build", "--dir", d, "--mode", "final", env=env)
        self.assertEqual(jload((os.path.join(d, "paper.json")))["mode"], "final")


def minimal_pdf(path, w_pt, h_pt, image=False, type3=False):
    """A small valid PDF: one page of the given size, optionally with an image XObject and a Type 3 font."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>", None,
            "<< /Length 15 >>\nstream\n0 0 m 10 10 l S\nendstream"]
    res = []
    if type3:
        objs.append("<< /Type /Font /Subtype /Type3 /FontBBox [0 0 1 1] /FontMatrix [1 0 0 1 0 0] /CharProcs << >> "
                    "/Encoding << /Differences [] >> /FirstChar 0 /LastChar 0 /Widths [0] /Resources << >> >>")
        res.append(f"/Font << /F1 {len(objs)} 0 R >>")
    if image:
        objs.append("<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray "
                    "/BitsPerComponent 8 /Length 1 >>\nstream\n\x00\nendstream")
        res.append(f"/XObject << /Im1 {len(objs)} 0 R >>")
    objs[2] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w_pt} {h_pt}] /Resources << {' '.join(res)} >> "
               "/Contents 4 0 R >>")
    out = "%PDF-1.4\n"
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out.encode("latin-1")))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    x = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n"
    with open(path, "wb") as f:
        f.write(out.encode("latin-1"))


class Figures(Base):
    def test_check(self):
        fd = os.path.join(self.tmp, "figures")
        os.makedirs(os.path.join(fd, "src"))
        minimal_pdf(os.path.join(fd, "fig_ok.pdf"), 300, 200)
        minimal_pdf(os.path.join(fd, "fig_wide.pdf"), 720, 200)
        minimal_pdf(os.path.join(fd, "fig_photo.pdf"), 300, 200, image=True)
        minimal_pdf(os.path.join(fd, "fig_t3.pdf"), 300, 200, type3=True)
        minimal_pdf(os.path.join(fd, "Bad Name.pdf"), 300, 200)
        minimal_pdf(os.path.join(fd, "src", "fig_source.pdf"), 900, 200)
        rep = figcheck.check_folder(fd, allow_raster=(), max_width=5.5)
        self.assertNotIn("src/fig_source.pdf", rep)
        self.assertEqual(rep["fig_ok.pdf"]["problems"], [])
        self.assertTrue(any("png" in w for w in rep["fig_ok.pdf"]["warnings"]))
        self.assertTrue(any(p.startswith("size") for p in rep["fig_wide.pdf"]["problems"]), rep["fig_wide.pdf"])
        self.assertTrue(any(p.startswith("raster") for p in rep["fig_photo.pdf"]["problems"]), rep["fig_photo.pdf"])
        self.assertTrue(any("Type 3" in p for p in rep["fig_t3.pdf"]["problems"]), rep["fig_t3.pdf"])
        self.assertTrue(any(w.startswith("name") for w in rep["Bad Name.pdf"]["warnings"]))
        rep = figcheck.check_folder(fd, allow_raster=("fig_photo",), max_width=5.5)
        self.assertEqual(rep["fig_photo.pdf"]["problems"], [])
        r = self.gs("fig", "check", fd, "--json", os.path.join(self.tmp, "rep.json"))
        self.assertEqual(r.returncode, 1, r.out)
        self.assertIn("FAIL fig_wide.pdf", r.out)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "rep.json")))

    def test_paper_check_runs_figcheck(self):
        d = self.fresh()
        minimal_pdf(os.path.join(d, "figures", "fig_wide.pdf"), 720, 200)
        r = self.gs("paper", "check", "--dir", d, "--no-build")
        self.assertTrue([p for p in problems(r.out) if p.startswith("problem  figures: fig_wide.pdf: size")], r.out)

    def test_tikz(self):
        tex = os.path.join(PLUGIN, "templates", "paper", "fig", "fig_example_pipeline.tex")
        env = tex_env()
        have = any(shutil.which(e, path=env.get("PATH")) for e in ("lualatex", "pdflatex", "xelatex", "tectonic"))
        r = self.gs("fig", "tikz", tex, "--out", os.path.join(self.tmp, "out"), env=env)
        if not have:
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("no TeX engine found", r.out)
            return
        self.assertEqual(r.returncode, 0, r.out)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "out", "fig_example_pipeline.pdf")))


# ---------------------------------------------------------------- G5 (PaperAnchor)

RECIPES = '''
@source("acc", means="test accuracy of the method, percent")
def acc():
    d = load("results/metrics.json")
    return 100 * d["test_acc"]
'''


class G5Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="gs-g5-")))
        self.root = self.tmp / "proj"
        self.st = self.tmp / "hookstate"
        (self.root / "results").mkdir(parents=True)
        (self.root / "results" / "metrics.json").write_text(json.dumps({"test_acc": 0.8452}))
        self.main = self.root / "paper" / "v1" / "main.tex"
        self.main.parent.mkdir(parents=True)
        self.main.write_text("\\section{Results}\nThe method works.\n")
        (self.root / "paper" / "v1" / "inputs").mkdir()
        (self.root / "paper" / "v1" / "inputs" / "tables.tex").write_text("83.9 & 84.5\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def edit(self, new):
        return {"file_path": str(self.main), "old_string": "The method works.", "new_string": new}

    def on(self):
        (self.root / "paper" / "sources.py").write_text(RECIPES)
        G5.start(self.root, self.st)

    def test_inactive_without_sources(self):
        G5.start(self.root, self.st)
        self.assertIsNone(G5.pre_check(self.root, self.st, "Edit", self.edit("It reaches 91.3."), str(self.root)))
        self.assertEqual(G5.stop_problems(self.root, self.st), [])
        self.assertFalse((self.st / "paperanchor" / "baseline.json").exists())

    def test_edit_needs_a_recipe(self):
        self.on()
        hit = G5.pre_check(self.root, self.st, "Edit", self.edit("It reaches 84.5\\% accuracy."), str(self.root))
        self.assertEqual(hit[0], "G5")
        self.assertIn("\\src{key}", hit[1])
        ok = G5.pre_check(self.root, self.st, "Edit", self.edit("It reaches 84.5\\%\\src{acc} accuracy."),
                          str(self.root))
        self.assertIsNone(ok)
        hit = G5.pre_check(self.root, self.st, "Edit", self.edit("It reaches 85.1\\%\\src{acc} accuracy."),
                           str(self.root))
        self.assertEqual(hit[0], "G5")
        self.assertIn("does not round to 85.1", hit[1])

    def test_scope(self):
        self.on()
        other = {"file_path": str(self.root / "paper" / "v1" / "inputs" / "tables.tex"), "old_string": "83.9",
                 "new_string": "99.9"}
        self.assertIsNone(G5.pre_check(self.root, self.st, "Edit", other, str(self.root)))
        notes = {"file_path": str(self.root / "notes.tex"), "content": "91.3"}
        self.assertIsNone(G5.pre_check(self.root, self.st, "Write", notes, str(self.root)))
        sec = {"file_path": str(self.root / "paper" / "v1" / "sections" / "4_experiments.tex"),
               "content": "It reaches 91.3."}
        self.assertEqual(G5.pre_check(self.root, self.st, "Write", sec, str(self.root))[0], "G5")

    def test_shell_writes(self):
        self.on()
        bad = G5.pre_check(self.root, self.st, "Bash", {"command": "sed -i s/works/fails/ paper/v1/main.tex"},
                           str(self.root))
        self.assertEqual(bad[0], "G5")
        self.assertIsNone(G5.pre_check(self.root, self.st, "Bash", {"command": "researchrsi paper build --dir paper/v1"},
                                       str(self.root)))
        self.assertIsNone(G5.pre_check(self.root, self.st, "Bash", {"command": "ls paper"}, str(self.root)))
        self.main.write_text("\\section{Results}\nIt reaches 91.3.\n")
        msgs = G5.post_messages(self.root, self.st, "Bash", {"command": "python3 x.py"}, str(self.root), "gate")
        self.assertIn("reverted", msgs[0])
        self.assertIn("The method works.", self.main.read_text())
        mode = self.root / "paper" / "v1" / "mode.tex"
        mode.write_text("% mode review\n")
        G5.start(self.root, self.st)
        mode.write_text("% mode final\n\\iclrfinalcopy\n")
        msgs = G5.post_messages(self.root, self.st, "Bash", {"command": "researchrsi paper build --mode final"}, str(self.root),
                                "gate")
        self.assertEqual(msgs, [])
        self.assertIn("iclrfinalcopy", mode.read_text(), "a shell change with no number is kept")
        new = self.root / "paper" / "v2" / "main.tex"
        new.parent.mkdir()
        new.write_text("It reaches 91.3.\n")
        msgs = G5.post_messages(self.root, self.st, "Bash", {"command": "researchrsi paper bump"}, str(self.root), "gate")
        self.assertTrue(new.exists() and "91.3" in new.read_text(), "a file a command created is not reverted")
        self.assertTrue(msgs and "created by a shell command" in msgs[0], msgs)

    def test_stop_report(self):
        self.on()
        self.assertEqual(G5.stop_problems(self.root, self.st), [])
        self.main.write_text("\\section{Results}\nIt reaches 91.3.\n")
        G5.post_messages(self.root, self.st, "Edit", {"file_path": str(self.main)}, str(self.root), "feedback")
        probs = G5.stop_problems(self.root, self.st)
        self.assertEqual(len(probs), 1)
        self.assertIn("paper/v1/main.tex", probs[0])
        self.main.write_text("\\section{Results}\nIt reaches 84.5\\src{acc}.\n")
        self.assertEqual(G5.stop_problems(self.root, self.st), [])

    def test_recipe_may_not_read_new_files(self):
        self.on()
        (self.root / "results" / "late.json").write_text(json.dumps({"test_acc": 0.913}))
        (self.root / "paper" / "sources.py").write_text(RECIPES + '''
@source("late", means="a file written during the session")
def late():
    return 100 * load("results/late.json")["test_acc"]
''')
        hit = G5.pre_check(self.root, self.st, "Edit", self.edit("It reaches 91.3\\src{late}."), str(self.root))
        self.assertEqual(hit[0], "G5")
        self.assertIn("did not exist when the session started", hit[1])

    def test_anchor_commands(self):
        r = subprocess.run(GS + ["paper", "anchor", "--init"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.root / "paper" / "sources.py").exists())
        (self.root / "paper" / "sources.py").write_text(RECIPES)
        self.main.write_text("It reaches 84.5\\src{acc} and 91.3 untagged.\n")
        r = subprocess.run(GS + ["paper", "anchor", "--check"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS paper/v1/main.tex:1 84.5 acc", r.stdout)
        self.main.write_text("It reaches 85.0\\src{acc}.\n")
        r = subprocess.run(GS + ["paper", "anchor", "--check"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("FAIL", r.stdout)


class Vendored(unittest.TestCase):
    def test_paperanchor_is_vendored_with_its_license(self):
        v = os.path.join(PLUGIN, "vendor", "paperanchor")
        for name in ("__init__.py", "numtrace.py", "sources.py", "gate.py", "hook.py", "cli.py", "LICENSE"):
            self.assertTrue(os.path.exists(os.path.join(v, name)), name)
        self.assertIn("MIT License", read(os.path.join(v, "LICENSE")))

    def test_no_official_iclr_files_ship(self):
        shipped = [f for _, _, fs in os.walk(PLUGIN) for f in fs]
        self.assertFalse([f for f in shipped if re.match(r"iclr2025_conference\.(sty|bst)$", f)])


if __name__ == "__main__":
    unittest.main()
