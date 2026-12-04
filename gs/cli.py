"""Command-line entry point: `labcrew <command>` (bin/labcrew, and its alias bin/gs, run `python3 -m gs.cli`)."""
import argparse
import sys

from . import __version__, state


def build_parser():
    ap = argparse.ArgumentParser(prog="labcrew", description="LabCrew: the research loop's state, gates and "
                                 "evidence. Run `labcrew next` to see what to do now.")
    ap.add_argument("--version", action="version", version=f"labcrew {__version__}")
    sub = ap.add_subparsers(dest="cmd", metavar="<command>")
    sub.required = True
    state.add_parsers(sub)
    __import__("gs.init_cmd").init_cmd.add_parsers(sub)  # P2: labcrew init also writes .researchrsi/task_card.json
    __import__("gs.exp").exp.add_parsers(sub)  # P2: labcrew exp (runs, gates, seal, final)
    __import__("gs.stats").stats.add_parsers(sub)  # P2: labcrew stats (verdicts, compare.json)
    __import__("gs.design").design.add_parsers(sub)  # P2: labcrew design (the plan exp runs)
    __import__("gs.lit").lit.add_parsers(sub)  # P4: labcrew lit (search, chase, lookup, merge, recall)
    __import__("gs.fetch").fetch.add_parsers(sub)  # P4: labcrew fetch (one paper's metadata and full text)
    __import__("gs.cite").cite.add_parsers(sub)  # P4: labcrew cite (extract, verify, bibtex, texcheck)
    __import__("gs.ideas").ideas.add_parsers(sub)  # P4: labcrew ideas (limitations, check, rank by novelty)
    __import__("gs.novelty").novelty.add_parsers(sub)  # P4: labcrew novelty (reference-paper check, novelty score)
    __import__("gs.paper").paper.add_parsers(sub)  # P5: labcrew paper (register, kit, init, ingest, build, check, bump, anchor)
    __import__("gs.review").review.add_parsers(sub)  # P5: labcrew review (record, init, check, score)
    __import__("gs.rebuttal").rebuttal.add_parsers(sub)  # P5: labcrew rebuttal (plan, check)
    __import__("gs.figcheck").figcheck.add_parsers(sub)  # P5: labcrew fig (check; tikz from gs/tikzbuild.py)
    __import__("gs.paper_integrity").paper_integrity.add_parsers(sub)  # P5: labcrew integrity (I1-I4 audit evidence)
    __import__("gs.dash").dash.add_parsers(sub)  # v5 WS3: labcrew dash (live dashboard, --once snapshot)
    __import__("gs.run").run.add_parsers(sub)  # v5 WS3: labcrew run (headless scientist sessions with resume)
    __import__("gs.debate").debate.add_parsers(sub)  # v5: labcrew tourney (pair, status), labcrew debate (record)
    __import__("gs.hyp").hyp.add_parsers(sub)  # v5: labcrew hyp (list, set)
    __import__("gs.notebook").notebook.add_parsers(sub)  # v5: labcrew note (add, list)
    return ap


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a) or 0
    except state.StateError as e:
        print(f"labcrew {a.cmd}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
