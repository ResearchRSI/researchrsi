"""Command-line entry point: `researchrsi <command>` (bin/researchrsi and its short alias bin/rsi run `python3 -m gs.cli`;
bin/labcrew and bin/gs, the older names, run it too)."""
import argparse
import sys

from . import __version__, state


def build_parser():
    ap = argparse.ArgumentParser(prog="researchrsi", description="ResearchRSI: the research loop's state, gates and "
                                 "evidence. Run `researchrsi next` to see what to do now.")
    ap.add_argument("--version", action="version", version=f"researchrsi {__version__}")
    sub = ap.add_subparsers(dest="cmd", metavar="<command>")
    sub.required = True
    state.add_parsers(sub)
    __import__("gs.init_cmd").init_cmd.add_parsers(sub)  # P2: researchrsi init also writes .researchrsi/task_card.json
    __import__("gs.exp").exp.add_parsers(sub)  # P2: researchrsi exp (runs, gates, seal, final)
    __import__("gs.stats").stats.add_parsers(sub)  # P2: researchrsi stats (verdicts, compare.json)
    __import__("gs.design").design.add_parsers(sub)  # P2: researchrsi design (the plan exp runs)
    __import__("gs.lit").lit.add_parsers(sub)  # P4: researchrsi lit (search, chase, lookup, merge, recall)
    __import__("gs.fetch").fetch.add_parsers(sub)  # P4: researchrsi fetch (one paper's metadata and full text)
    __import__("gs.cite").cite.add_parsers(sub)  # P4: researchrsi cite (extract, verify, bibtex, texcheck)
    __import__("gs.ideas").ideas.add_parsers(sub)  # P4: researchrsi ideas (limitations, check, rank by novelty)
    __import__("gs.novelty").novelty.add_parsers(sub)  # P4: researchrsi novelty (reference-paper check, novelty score)
    __import__("gs.paper").paper.add_parsers(sub)  # P5: researchrsi paper (register, kit, init, ingest, build, check, bump, anchor)
    __import__("gs.review").review.add_parsers(sub)  # P5: researchrsi review (record, init, check, score)
    __import__("gs.rebuttal").rebuttal.add_parsers(sub)  # P5: researchrsi rebuttal (plan, check)
    __import__("gs.figcheck").figcheck.add_parsers(sub)  # P5: researchrsi fig (check; tikz from gs/tikzbuild.py)
    __import__("gs.paper_integrity").paper_integrity.add_parsers(sub)  # P5: researchrsi integrity (I1-I4 audit evidence)
    __import__("gs.dash").dash.add_parsers(sub)  # v5 WS3: researchrsi dash (live dashboard, --once snapshot)
    __import__("gs.run").run.add_parsers(sub)  # v5 WS3: researchrsi run (headless scientist sessions with resume)
    __import__("gs.debate").debate.add_parsers(sub)  # v5: researchrsi tourney (pair, status), researchrsi debate (record)
    __import__("gs.hyp").hyp.add_parsers(sub)  # v5: researchrsi hyp (list, set)
    __import__("gs.notebook").notebook.add_parsers(sub)  # v5: researchrsi note (add, list)
    return ap


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a) or 0
    except state.StateError as e:
        print(f"researchrsi {a.cmd}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
