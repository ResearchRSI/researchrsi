"""Read-only access to the session configuration and domain packs for the literature and idea tools.

The tools in lit, cite, ideas and novelty work with or without a gated-scientist session. When one exists (a `.gs/`
folder with config.json above the working directory, or the folder given with --session) they read these
optional keys from its config.json; each falls back to the ScientistTwo default (arXiv 2609.19644, App. A.2):

  max_limitation_rounds      Limitation Extractor / Verifier rounds                    default 16
  novelty_refs               reference papers a novelty check compares the idea with   default 2
  pack.dir                   the domain pack, whose venues.json cite adds to its venue list

This module never writes the session; gs/state.py owns it.
"""
import json
import os

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKS = os.path.join(PLUGIN_ROOT, "packs")
SESSION_DIRNAME = ".gs"
DEFAULTS = {"max_limitation_rounds": 16, "novelty_refs": 2}
ALLOW_ZERO = {"novelty_refs"}


def find_session(session=None, start=None):
    """The session folder holding config.json, or None."""
    if session:
        d = os.path.abspath(session)
        return d if os.path.isfile(os.path.join(d, "config.json")) else None
    cur = os.path.abspath(start or os.getcwd())
    while True:
        cand = os.path.join(cur, SESSION_DIRNAME)
        if os.path.isfile(os.path.join(cand, "config.json")):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def session_config(session=None, start=None):
    d = find_session(session, start)
    if not d:
        return {}
    try:
        with open(os.path.join(d, "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def session_state(session=None, start=None):
    """The session's state.json (read only), or {}."""
    d = find_session(session, start)
    if not d:
        return {}
    try:
        with open(os.path.join(d, "state.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def setting(key, override=None, session=None, start=None):
    """An integer setting: the explicit override, else the session config, else the A.2 default."""
    if override is not None:
        return int(override)
    v = session_config(session, start).get(key)
    if isinstance(v, int) and not isinstance(v, bool) and v >= (0 if key in ALLOW_ZERO else 1):
        return v
    return DEFAULTS[key]


def pack_dir(spec=None, session=None, start=None):
    """The pack folder: `spec` (a built-in name under packs/ or a folder), else the session's pack, else None."""
    if spec:
        for d in (spec, os.path.join(PACKS, spec)):
            if os.path.isdir(d):
                return os.path.abspath(d)
        raise SystemExit(f"unknown pack {spec!r}: give a built-in pack name or a folder")
    pack = session_config(session, start).get("pack") or {}
    d = pack.get("dir") if isinstance(pack, dict) else None
    return d if d and os.path.isdir(d) else None


def pack_file(name, spec=None, session=None, start=None):
    """A JSON data file from the pack folder, or None when there is no pack or no such file."""
    d = pack_dir(spec, session, start)
    p = os.path.join(d, name) if d else None
    if not p or not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)
