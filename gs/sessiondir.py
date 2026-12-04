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


def root_of(session_dir, recorded):
    """The project root of a session: the `root` its config recorded, unless the project was copied or moved since.
    A session folder that no longer lies inside its recorded root belongs to the copy that holds it (`cp -a` of a
    project would otherwise read and write the original): for a folder of a standard name its parent, for another
    name the ancestor at which the original root holds the same relative path."""
    d = os.path.abspath(str(session_dir))
    if not recorded:
        return recorded
    r = os.path.normcase(os.path.realpath(str(recorded)))
    if os.path.normcase(os.path.realpath(d)).startswith(r.rstrip(os.sep) + os.sep):
        return recorded
    if os.path.basename(d) in NAMES:
        return os.path.dirname(d)
    cur = os.path.dirname(d)
    while os.path.dirname(cur) != cur:
        if os.path.isdir(os.path.join(str(recorded), os.path.relpath(d, cur))):
            return cur
        cur = os.path.dirname(cur)
    return recorded


def under(rel):
    """True when a root-relative path lies in a session folder of either name."""
    rel = rel.replace("\\", "/")
    return any(rel == n or rel.startswith(n + "/") for n in NAMES)
