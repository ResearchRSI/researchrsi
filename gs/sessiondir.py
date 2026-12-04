"""The name of a project's session folder. Standard library only, and no imports from the package, so that the hook
scripts (run as plain files) can load it too.

New sessions live in `.researchrsi/`. Sessions made under the plugin's earlier names live in `.labcrew/` or `.gs/` and
keep working: every reader asks this module which folder a project uses instead of naming one itself.
"""
import os

NAME = ".researchrsi"
LEGACY = (".labcrew", ".gs")       # earlier names of the session folder, read as fallbacks
NAMES = (NAME,) + LEGACY
MARKERS = ("state.json", "task_card.json", "config.json")


def at(root):
    """The session folder name at `root`: the one that holds a session (state, card or config), else an existing
    folder of either name (a runner's runs/ made before `researchrsi init`), else NAME for a new session."""
    root = str(root)
    for n in NAMES:
        if any(os.path.isfile(os.path.join(root, n, m)) for m in MARKERS):
            return n
    for n in NAMES:
        if os.path.isdir(os.path.join(root, n)):
            return n
    return NAME


def path(root, *parts):
    """<root>/<session folder>/<parts...>."""
    return os.path.join(str(root), at(root), *parts)


def is_name(name):
    return name in NAMES


def holding(start, marker):
    """The nearest folder at or above `start` whose session folder holds `marker` (e.g. state.json), as
    (root, session folder path); (None, None) when there is none."""
    cur = os.path.abspath(str(start) if start else os.getcwd())
    while True:
        for n in NAMES:
            cand = os.path.join(cur, n)
            if os.path.isfile(os.path.join(cand, marker)):
                return cur, cand
        parent = os.path.dirname(cur)
        if parent == cur:
            return None, None
        cur = parent


def under(rel):
    """True when a root-relative path lies in a session folder of either name."""
    rel = rel.replace("\\", "/")
    return any(rel == n or rel.startswith(n + "/") for n in NAMES)
