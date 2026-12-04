"""Point ResearchRSI's paper links and citations at arXiv, once the paper has an identifier.

    python tools/set_arxiv_id.py 2612.01234

Updates the one constant the page reads (ARXIV_ID in tools/make_page.py), the README badge, paper link and BibTeX,
and the preferred citation in CITATION.cff. It can be run again with a corrected identifier. Then rebuild the page:

    python tools/make_page.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TITLE = "ResearchRSI: Recursive Self-Improvement of Autonomous Scientific Research Under Independent Checks"
PAPER = r'(?:docs/researchrsi\.pdf|https://arxiv\.org/abs/[\d.]+)'       # where the paper link points before and after


def sub(path, pattern, new, count=1):
    p = ROOT / path
    text, n = re.subn(pattern, lambda m: new, p.read_text(encoding="utf-8"), flags=re.S)
    if n != count:
        raise SystemExit(f"{path}: expected {count} match(es) of {pattern!r}, found {n}")
    p.write_text(text, encoding="utf-8", newline="\n")


def main(aid):
    if not re.fullmatch(r"\d{4}\.\d{4,5}", aid):
        raise SystemExit("expected an arXiv identifier such as 2612.01234")
    url = f"https://arxiv.org/abs/{aid}"
    sub("tools/make_page.py", r'ARXIV_ID = "[\d.]*"', f'ARXIV_ID = "{aid}"')
    sub("README.md", rf'<a href="{PAPER}"><img alt="[^"]*" src="https://img\.shields\.io/badge/[^"]*-8E2332"></a>',
        f'<a href="{url}"><img alt="arXiv {aid}" src="https://img.shields.io/badge/arXiv-{aid}-8E2332"></a>')
    sub("README.md", rf'<a href="{PAPER}">Paper</a>', f'<a href="{url}">Paper</a>')
    sub("README.md", r"```bibtex\n@\w+\{nguyen2026researchrsi,.*?```",
        "```bibtex\n@article{nguyen2026researchrsi,\n"
        f"  title   = {{{TITLE}}},\n  author  = {{Nguyen, Thanh-Huy and Bagci, Ulas}},\n"
        f"  journal = {{arXiv preprint arXiv:{aid}}},\n  year    = {{2026}},\n  url     = {{{url}}}\n}}\n```")
    sub("CITATION.cff", r"preferred-citation:\n(?:  [^\n]*\n)+",
        "preferred-citation:\n  type: article\n"
        f'  title: "{TITLE}"\n  authors:\n    - family-names: Nguyen\n      given-names: Thanh-Huy\n'
        "    - family-names: Bagci\n      given-names: Ulas\n  year: 2026\n"
        f'  journal: "arXiv preprint arXiv:{aid}"\n  url: "{url}"\n')
    print(f"paper links and citations now point to {url}; run python tools/make_page.py, then the tests, then commit")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
