"""`researchrsi init` also writes .researchrsi/task_card.json, the card the integrity hooks read (see gs/exp_seal.py).

state.py registers `init`; this module adds the card's options to that parser and runs the card writer after it.
Register it after state.add_parsers(sub).
"""
from . import exp_seal


def add_parsers(sub):
    p = sub.choices.get("init")
    if p is None:
        raise RuntimeError("researchrsi init is not registered: call state.add_parsers(sub) first")
    exp_seal.add_card_options(p)
    init = p.get_default("fn")

    def fn(a):
        code = init(a)
        exp_seal.after_init(a)
        return code

    p.set_defaults(fn=fn)
