"""Scan a release tree for strings that must not ship: private paths and names, Windows-only command lines,
affiliations, non-commercial licenses, email addresses, and domain wording outside its pack.

Run: python tools/make_release_scan.py [ROOT]      (default: the plugin root; exit 1 on any hit)

Names that would identify people or machines are stored base64-encoded so that this file does not publish them.
"""
import base64
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules"}
BINARY = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".ttf", ".otf", ".woff", ".woff2", ".zip", ".gz", ".pyc"}
PACK_ONLY = "packs/medai/"
AUTHOR_FILES = ("CITATION.cff", "tools/page_template.html", "docs/index.html")   # where the authors are named
FONT_LICENSES = ("tools/fonts/LICENSE-DejaVu.txt", "docs/fonts/LICENSE-DejaVu.txt")  # third-party text, kept verbatim


def _b(s):
    return re.escape(base64.b64decode(s).decode())


# (rule, regex, flags, allowed: path prefixes where the rule does not apply)
RULES = [
    ("windows py launcher", r"\bpy -3\b", 0, ("bin/researchrsi.cmd", "bin/rsi.cmd", "bin/labcrew.cmd", "bin/gs.cmd")),
    ("windows drive path", r"\b[Hh]:\\", 0, ()),
    ("PowerShell", r"powershell", re.I, ()),
    ("home path", r"/home/", 0, ()),
    ("private name", "|".join(_b(x) for x in ("YmxhbTU=", "bWVkYWl2bg==", "c2FzdWtlcG4=", "WWl3ZW4=",
                                              "ZmlndXJlczRwYXBlcnM=")), re.I, ()),
    ("affiliation", r"\b(?:" + _b("Tm9ydGh3ZXN0ZXJu") + r"|google)\b", re.I, AUTHOR_FILES),
    ("model name", r"\b" + _b("RmFibGU=") + r"\b", 0, ()),
    ("non-commercial license", r"CC[ -]BY-NC", re.I, ()),
    ("email address", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}", 0, FONT_LICENSES),
    ("clinical task card outside the pack", r"clinical task card", re.I, (PACK_ONLY,)),
    ("MedAI outside the pack", r"MedAI", 0, (PACK_ONLY,)),
]
COMPILED = [(name, re.compile(rx, fl), allowed) for name, rx, fl, allowed in RULES]


def files(root):
    for f in sorted(root.rglob("*")):
        if f.is_file() and not SKIP_DIRS.intersection(f.relative_to(root).parts) and f.suffix.lower() not in BINARY:
            yield f


def scan(root=ROOT):
    """[(relative path, line number, rule, matched text)] for every hit under root."""
    root = Path(root).resolve()
    me = Path(__file__).resolve()
    hits = []
    for f in files(root):
        if f.resolve() == me:
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        rel = f.relative_to(root).as_posix()
        for name, rx, allowed in COMPILED:
            if any(rel == a or rel.startswith(a) for a in allowed):
                continue
            for m in rx.finditer(text):
                hits.append((rel, text.count("\n", 0, m.start()) + 1, name, m.group(0)))
    return hits


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    root = Path(argv[0]) if argv else ROOT
    hits = scan(root)
    for rel, line, name, text in hits:
        print(f"HIT {rel}:{line}: {name}: {text!r}")
    print(f"scan: {len(hits)} hit(s) in {root}" if hits else f"scan: clean ({root})")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
