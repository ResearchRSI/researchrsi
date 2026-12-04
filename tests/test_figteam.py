"""Tests for the figure team: the style kit (gs/style), the table writer, the figure plan and critiques
(gs/figteam.py), the register gate in scientist and scientisttwo mode, and the TikZ kit.

Run:  python3 -m unittest discover -s plugin/tests -p test_figteam.py
No network. The TikZ build test runs only when a TeX engine is found (lualatex, xelatex, tectonic or pdflatex,
also looked for in ~/.local/bin and in the gs-tex conda environment); it is skipped otherwise.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
sys.path.insert(0, PLUGIN)
sys.path.insert(0, HERE)

from gs import figteam, stages, style  # noqa: E402
from gs.style import tables  # noqa: E402
from test_paper import minimal_pdf  # noqa: E402


def write(p, s):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def jdump(p, obj):
    write(p, json.dumps(obj, indent=1))


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def good_critique(fig, png="figures/x.png"):
    return {"fig": fig, "verdict": "pass", "png": png,
            "scores": {k: 5 for k in figteam.SCORES}, "issues": [{"severity": "minor", "what": "tight", "fix": "pad"}],
            "summary": "clean"}


def bad_critique(fig):
    c = good_critique(fig)
    c.update(verdict="fail", scores={k: 3 for k in figteam.SCORES},
             issues=[{"severity": "major", "what": "legend on data", "fix": "charts.header"}])
    return c


class StyleKit(unittest.TestCase):
    def test_import_needs_no_matplotlib(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import gs.style, gs.style.tables, gs.figteam; "
                "print('matplotlib' in sys.modules)")
        r = subprocess.run([sys.executable, "-I", "-c", code, PLUGIN], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "False")

    def test_contrast(self):
        self.assertAlmostEqual(style.contrast("#000000", "#FFFFFF"), 21.0, places=3)
        self.assertAlmostEqual(style.contrast("#4E2A84", "#4E2A84"), 1.0, places=6)
        for name, (graphic, text, fill) in style.INKS.items():
            for panel in (style.WHITE, style.PARCHMENT, fill):
                self.assertGreaterEqual(style.contrast(text, panel), 4.5, (name, panel))
        for c in (style.INK, style.MUTED, style.OURS):
            self.assertGreaterEqual(style.contrast(c, style.PARCHMENT), 4.5, c)
            self.assertGreaterEqual(style.contrast(c, style.OURS_FILL), 4.5, c)

    def test_text_color_darkens_until_readable(self):
        pale = "#E0B060"
        self.assertLess(style.contrast(pale, style.PARCHMENT), 4.5)
        out = style.text_color(pale, style.PARCHMENT)
        self.assertGreaterEqual(style.contrast(out, style.PARCHMENT), 4.5)
        self.assertEqual(style.text_color(style.BRASS), style.INKS["brass"][1])

    def test_method_colors_are_stable(self):
        tmp = tempfile.mkdtemp()
        try:
            reg = os.path.join(tmp, "figures", "colors.json")
            a = style.method_colors(["ROCP", "RAC", "Ours", "Untrained"], ours="Ours", reference="Untrained",
                                    registry=reg)
            self.assertEqual(a["Ours"], style.OURS)
            self.assertEqual(a["Untrained"], style.REFERENCE)
            self.assertEqual(a["ROCP"], style.NAVY)
            self.assertEqual(a["RAC"], style.BRASS)
            b = style.method_colors(["New", "RAC", "Ours", "ROCP"], ours="Ours", registry=reg)
            self.assertEqual(b["RAC"], a["RAC"])
            self.assertEqual(b["ROCP"], a["ROCP"])
            self.assertNotIn(b["New"], (a["RAC"], a["ROCP"], style.OURS, style.REFERENCE))
            many = style.method_colors([f"m{i}" for i in range(9)])
            self.assertEqual(len(set(many.values())), 9)
        finally:
            shutil.rmtree(tmp)

    def test_tokens_and_cli(self):
        t = style.tokens()
        self.assertEqual(t["ours"]["color"], "#4E2A84")
        for f in style.FONT_FILES:
            self.assertTrue(os.path.exists(os.path.join(style.FONT_DIR, f + ".ttf")), f)
        for lic in ("OFL-SourceSerif4.txt", "OFL-CormorantGaramond.txt"):
            self.assertTrue(os.path.exists(os.path.join(style.FONT_DIR, lic)), lic)
        r = subprocess.run([sys.executable, "-m", "gs.cli", "fig", "style", "--json"], cwd=PLUGIN,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["ours"]["color"], "#4E2A84")

    def test_title_keeps_digits_out_of_the_display_face(self):
        self.assertTrue(style.has_digit("Round 3"))
        self.assertFalse(style.has_digit("Every seed improves"))

    def test_preamble_matches_the_palette(self):
        with open(os.path.join(PLUGIN, "templates", "paper", "fig", "preamble.tex"), encoding="utf-8") as f:
            pre = f.read()
        for name, hexc in (("gsours", style.OURS), ("gsnavy", style.NAVY), ("gsbrass", style.BRASS),
                           ("gsoxblood", style.OXBLOOD), ("gsink", style.INK), ("gsparch", style.PARCHMENT)):
            self.assertIn("\\definecolor{%s}{HTML}{%s}" % (name, hexc.lstrip("#").upper()), pre, name)


class Tables(unittest.TestCase):
    COLS = [tables.Col("Method", kind="text"), tables.Col("Objective", decimals=4, better="lower", sd=True),
            tables.Col("Gain", decimals=2, better="higher", signed=True)]

    def test_best_bold_ours_shaded_math_minus(self):
        tex = tables.table(self.COLS, [["ROCP", (0.27382, 0.001), -0.5], ["Ours", (0.27172, 0.0012), 2.1]],
                           ours="Ours", caption="c", label="tab:x")
        self.assertIn(r"\gsheader Method", tex)
        self.assertIn(r"\gsoursrow Ours & \gsbest{0.2717 $\pm$ 0.0012} & \gsbest{$+$2.10}", tex)
        self.assertIn("$-$0.50", tex)
        self.assertIn(r"\toprule", tex)
        self.assertNotIn("|", tex)

    def test_no_placeholder_cells(self):
        for bad in (None, "-", "--", "", "n/a"):
            with self.assertRaises(tables.MissingCell):
                tables.table(self.COLS, [["ROCP", (0.27, 0.01), bad]])

    def test_header_math_is_kept(self):
        cols = [tables.Col("A_b", kind="text"), tables.Col(r"Gain ($\times 10^{-3}$)", decimals=1)]
        tex = tables.table(cols, [["x_y", 1.0]])
        self.assertIn(r"Gain ($\times 10^{-3}$)", tex)
        self.assertIn(r"A\_b", tex)
        self.assertIn(r"x\_y", tex)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gs-fig-"))
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(self.root)
        self.env = dict(os.environ, PYTHONPATH=PLUGIN + os.pathsep + os.environ.get("PYTHONPATH", ""),
                        GS_STATE=os.path.join(self.tmp, "hook-state"))
        self.paper = os.path.join(self.root, "paper", "v1")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def gs(self, *args):
        r = subprocess.run([sys.executable, "-m", "gs.cli"] + [str(a) for a in args], cwd=self.root,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=self.env)
        r.out = r.stdout + r.stderr
        return r

    def plan(self, **change):
        """A complete plan whose sources exist, with every output drawn as a small valid PDF."""
        write(os.path.join(self.root, "research", "exp", "compare.json"), json.dumps({"gain": 0.1}))
        src = "research/exp/compare.json"
        figs = []
        for fid, role, kind in (("fig_teaser", "teaser", "diagram"), ("fig_method", "method", "diagram"),
                                ("fig_main", "main_result", "plot"), ("tab_ablation", "ablation", "table"),
                                ("fig_cells", "diagnostic", "plot")):
            owner, sx, ox = figteam.KINDS[kind]
            out = ("tables/" if kind == "table" else "figures/") + fid + ox
            figs.append({"id": fid, "role": role, "kind": kind, "owner": owner, "placement": "figure",
                         "message": f"The {role} shows one clear thing.", "form": "a clear form",
                         "sources": [] if kind == "diagram" else [src], "source_file": f"figures/src/{fid}{sx}",
                         "output": out})
            p = os.path.join(self.paper, out)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if ox == ".pdf":
                minimal_pdf(p, 300, 200)
                write(p[:-4] + ".png", "png")
            else:
                write(p, "\\begin{table}\\end{table}\n")
        plan = {"venue": "iclr2025", "figures": figs}
        for k, v in change.items():
            plan[k] = v
        jdump(os.path.join(self.paper, "figures", "plan.json"), plan)
        return plan

    def critique(self, fig, c):
        p = os.path.join(self.paper, "figures", "critique", f"{fig}.json")
        jdump(p, c)
        return self.gs("fig", "critique", "record", "--dir", self.paper, "--fig", fig, "--file", p)

    def pass_all(self, plan):
        for e in plan["figures"]:
            r = self.critique(e["id"], good_critique(e["id"]))
            self.assertEqual(r.returncode, 0, r.out)


class Plan(Base):
    def test_kit_skeleton_is_incomplete(self):
        write(os.path.join(self.paper, "paper.json"), json.dumps({"name": "Toy", "format": "iclr2025"}))
        r = self.gs("fig", "kit", "--dir", self.paper)
        self.assertEqual(r.returncode, 0, r.out)
        self.assertTrue(os.path.exists(os.path.join(self.paper, "gs-tables.sty")))
        r = self.gs("fig", "plan", "check", "--dir", self.paper)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no message", r.out)
        self.assertIn("names the result files it reads", r.out)

    def test_complete_plan_passes(self):
        self.plan()
        r = self.gs("fig", "plan", "check", "--dir", self.paper)
        self.assertEqual(r.returncode, 0, r.out)

    def test_plan_problems(self):
        plan = self.plan()
        plan["figures"] = [e for e in plan["figures"] if e["role"] != "diagnostic"]
        plan["figures"][0]["owner"] = "plotter"
        plan["figures"][1]["message"] = "One. Two."
        plan["figures"][2]["sources"] = ["research/missing.json"]
        plan["figures"][3]["id"] = "fig_ablation"
        jdump(os.path.join(self.paper, "figures", "plan.json"), plan)
        _, P, _ = figteam.check_plan(self.paper, self.root)
        text = "\n".join(P)
        for want in ("made by the diagrammer", "2 sentences", "research/missing.json not found",
                     "a table's id starts with tab_", "no diagnostic or qualitative figure"):
            self.assertIn(want, text)


class Critique(Base):
    def test_validation(self):
        c = good_critique("fig_main")
        c["scores"]["contrast"] = 3
        self.assertTrue(any("every score" in p for p in figteam.validate_critique(c, "fig_main")))
        c = good_critique("fig_main")
        c["issues"].append({"severity": "major", "what": "x", "fix": "y"})
        self.assertTrue(any("major" in p for p in figteam.validate_critique(c, "fig_main")))
        c = bad_critique("fig_main")
        c["issues"] = []
        self.assertTrue(any("lists the issues" in p for p in figteam.validate_critique(c, "fig_main")))
        self.assertTrue(any("not 'fig_x'" in p for p in figteam.validate_critique(good_critique("fig_main"),
                                                                                    "fig_x")))
        self.assertEqual(figteam.validate_critique(good_critique("fig_main"), "fig_main"), [])

    def test_record_hash_and_staleness(self):
        plan = self.plan()
        r = self.critique("fig_main", good_critique("fig_main"))
        self.assertEqual(r.returncode, 0, r.out)
        st = dict((f, (n, v, s)) for f, n, v, s in figteam.figure_status(self.paper, plan))
        self.assertEqual(st["fig_main"], (1, "pass", "current"))
        self.assertEqual(st["fig_teaser"][2], "no critique")
        minimal_pdf(os.path.join(self.paper, "figures", "fig_main.pdf"), 310, 200)
        st = dict((f, (n, v, s)) for f, n, v, s in figteam.figure_status(self.paper, plan))
        self.assertTrue(st["fig_main"][2].startswith("stale"))

    def test_three_fails_then_replan(self):
        plan = self.plan()
        for i in range(3):
            r = self.critique("fig_main", bad_critique("fig_main"))
            self.assertEqual(r.returncode, 0, r.out)
        r = self.critique("fig_main", bad_critique("fig_main"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("figure-planner changes its form or message", r.out)
        plan["figures"][2]["form"] = "a dumbbell instead"
        jdump(os.path.join(self.paper, "figures", "plan.json"), plan)
        r = self.critique("fig_main", good_critique("fig_main"))
        self.assertEqual(r.returncode, 0, r.out)
        self.assertIn("round 1, pass", r.out)

    def test_unknown_figure_and_pages(self):
        self.plan()
        r = self.critique("fig_other", good_critique("fig_other"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not in figures/plan.json", r.out)
        r = self.critique("pages", good_critique("pages"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("paper PDF", r.out)
        write(os.path.join(self.paper, "paper.json"), json.dumps({"name": "Toy", "format": "iclr2025"}))
        minimal_pdf(os.path.join(self.paper, "Toy.pdf"), 612, 792)
        r = self.critique("pages", good_critique("pages"))
        self.assertEqual(r.returncode, 0, r.out)


class RegisterGate(Base):
    def session(self, **cfg_change):
        r = self.gs("init", "--problem", "toy")
        self.assertEqual(r.returncode, 0, r.out)
        d = os.path.join(self.root, ".researchrsi")
        st = jload(os.path.join(d, "state.json"))
        st["stage"] = "draft"
        jdump(os.path.join(d, "state.json"), st)
        cfg = jload(os.path.join(d, "config.json"))
        cfg.update(cfg_change)
        jdump(os.path.join(d, "config.json"), cfg)
        write(os.path.join(self.paper, "paper.json"), json.dumps({"name": "Toy", "format": "iclr2025"}))
        minimal_pdf(os.path.join(self.paper, "Toy.pdf"), 612, 792)

    def test_scientist_mode_refuses_until_the_team_is_done(self):
        self.session()
        r = self.gs("paper", "register", "--dir", "paper/v1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no figure plan", r.out)
        plan = self.plan()
        r = self.gs("paper", "register", "--dir", "paper/v1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no critique by the visual-critic", r.out)
        self.pass_all(plan)
        r = self.gs("paper", "register", "--dir", "paper/v1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("pages: no critique", r.out)
        self.assertEqual(self.critique("pages", good_critique("pages")).returncode, 0)
        minimal_pdf(os.path.join(self.paper, "figures", "fig_main.pdf"), 720, 200)   # too wide, and now stale
        r = self.gs("paper", "register", "--dir", "paper/v1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("fig_main: changed after its last critique", r.out)
        self.assertIn("figures/fig_main.pdf: size", r.out)
        minimal_pdf(os.path.join(self.paper, "figures", "fig_main.pdf"), 300, 200)
        r = self.gs("fig", "gate", "--dir", "paper/v1")
        self.assertEqual(r.returncode, 0, r.out)
        r = self.gs("paper", "register", "--dir", "paper/v1")
        self.assertEqual(r.returncode, 0, r.out)

    def test_scientisttwo_mode_needs_no_figure_team(self):
        self.session(mode="scientisttwo")
        r = self.gs("paper", "register", "--dir", "paper/v1")
        self.assertEqual(r.returncode, 0, r.out)

    def test_explicit_switch_wins(self):
        self.session(mode="scientisttwo", figure_team=True)
        r = self.gs("paper", "register", "--dir", "paper/v1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no figure plan", r.out)

    def test_next_lists_the_team_only_when_on(self):
        self.session()
        n = json.loads(self.gs("next", "--json").stdout)
        self.assertIn(stages.qualified("visual-critic"), n["allowed_agents"])
        self.assertIn(stages.qualified("drafter"), n["allowed_agents"])
        cfg = jload(os.path.join(self.root, ".researchrsi", "config.json"))
        cfg["figure_team"] = False
        jdump(os.path.join(self.root, ".researchrsi", "config.json"), cfg)
        n = json.loads(self.gs("next", "--json").stdout)
        self.assertEqual(n["allowed_agents"], [stages.qualified("drafter")])


def tex_engine_env():
    env = dict(os.environ)
    extra = [os.path.join(os.path.expanduser("~"), ".local", "bin"),
             os.path.join(os.path.expanduser("~"), ".miniconda3", "envs", "gs-tex", "bin")]
    env["PATH"] = os.pathsep.join([p for p in extra if os.path.isdir(p)] + [env.get("PATH", "")])
    have = any(shutil.which(e, path=env["PATH"]) for e in ("lualatex", "xelatex", "tectonic", "pdflatex"))
    return env, have


class TikzKit(unittest.TestCase):
    def test_icons_and_preamble_compile(self):
        env, have = tex_engine_env()
        if not have:
            self.skipTest("no TeX engine")
        tmp = tempfile.mkdtemp(prefix="gs-tikz-")
        try:
            tex = os.path.join(tmp, "fig_icons.tex")
            icons = ("dataset", "network", "chart", "magnifier", "document", "gear", "checklist", "agent",
                     "monitor", "scale", "bulb", "flask", "lock", "check", "cross")
            body = "\n".join(f"\\pic[gs icon=gsours] at ({i * 1.1},1) {{gs {n}}};" for i, n in enumerate(icons))
            write(tex, "\\documentclass[tikz,border=3pt]{standalone}\n\\input{preamble}\n\\input{icons}\n"
                       "\\begin{document}\\begin{tikzpicture}\n\\gspanel{(-0.6,0)}{17}{2.2}{Icons}\n" + body +
                       "\n\\node[gs step] at (0,0.3) {1};\\draw[gs arrow ours] (1,0.3) -- (2,0.3);\n"
                       "\\end{tikzpicture}\\end{document}\n")
            r = subprocess.run([sys.executable, "-m", "gs.cli", "fig", "tikz", tex, "--out", tmp], cwd=PLUGIN,
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(os.path.exists(os.path.join(tmp, "fig_icons.pdf")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class AgentsAndSkill(unittest.TestCase):
    def test_team_is_wired(self):
        for a in stages.FIGURE_TEAM:
            self.assertIn(a, stages.AGENTS)
            self.assertIn(a, stages.SPEC["draft"]["agents"])
            with open(os.path.join(PLUGIN, "agents", a + ".md"), encoding="utf-8") as f:
                self.assertIn("researchrsi:figures", f.read())
        self.assertIn("diagrammer", stages.OPUS_AGENTS)
        self.assertIn("visual-critic", stages.OPUS_AGENTS)
        with open(os.path.join(PLUGIN, "skills", "figures", "SKILL.md"), encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("---\nname: figures"))


if __name__ == "__main__":
    unittest.main()
