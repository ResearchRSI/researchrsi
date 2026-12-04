"""Build a synthetic research session that exercises every panel of `researchrsi dash` (debates, hypotheses, the lab
notebook, the activity log, figures with critiques). Used by the tests and for the README snapshot.

  python3 tools/dash_demo.py <empty dir> [--snapshot out.html]
"""
import argparse
import json
import os
import struct
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))


def png(w, h, rgb):
    """A plain one-color PNG (standard library only)."""
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def wj(root, rel, obj):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)


def wt(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def compare(gain, lo, hi, sup):
    return {"metric": "dice", "gain": gain, "ci": [lo, hi], "p": 0.003 if sup else 0.4, "higher_is_better": True,
            "strictly_superior": sup, "candidate_values": [0.8] * 5, "baseline_values": [0.78] * 5}


def label(lab, exp, gain=None, reason=""):
    return {"label": lab, "critic": lab, "reason": reason, "experiments": exp, "evidence": exp + "/compare.json",
            "gain": gain, "when": "2026-11-23 10:00:00", "seq": 1}


def build(root, rich=True, now=None):
    """Write the session; with rich=False, only the fields a v4 session has (no debate, hypotheses, notebook)."""
    now = now or time.time()
    ex = "research/experiments"
    ideas = {
        "h0": {"card": "research/ideas/demo/cards/h0.md", "source": "initial", "round": 0, "novelty_score": 3.0,
               "evolved_from": None, "labels": {"subset": [label("Bad", ex + "/h0_subset", -0.004,
                                                                  "Boundary loss alone hurts thin structures.")]},
               "reason": "Worse than the baseline on thin structures; the boundary term dominates early training.",
               "seq": 3},
        "s1": {"card": "research/ideas/demo/cards/s1.md", "source": "seed", "round": 0, "novelty_score": 4.0,
               "stance": "theorist", "evolved_from": None,
               "labels": {"subset": [label("Good", ex + "/s1_subset", 0.012)],
                          "full": [label("Engineer", ex + "/s1_full"), label("Good", ex + "/s1_eng1_full", 0.009)]},
               "reason": "Consistent gain on the full set after the warm-up fix.", "seq": 4},
        "s2": {"card": "research/ideas/demo/cards/s2.md", "source": "seed", "round": 1, "novelty_score": 3.5,
               "stance": "contrarian", "evolved_from": None,
               "labels": {"subset": [label("Engineer", ex + "/s2_subset", 0.001)]}, "seq": 5},
        "e1": {"card": "research/ideas/demo/cards/e1.md", "source": "evolved", "round": 1, "novelty_score": 4.0,
               "evolved_from": ["s1=Good", "h0=Bad"], "labels": {"subset": [label("Good", ex + "/e1_subset", 0.015)]},
               "seq": 9},
        "s3": {"card": "research/ideas/demo/cards/s3.md", "source": "seed", "round": None, "novelty_score": 2.5,
               "stance": "empiricist", "evolved_from": None, "labels": {}, "seq": 6},
    }
    titles = {"h0": "Boundary-aware loss for thin structures", "s1": "Shape prior from a learned atlas",
              "s2": "Drop augmentation, train longer", "e1": "Atlas prior with a boundary warm-up",
              "s3": "Test-time adaptation on intensity statistics"}
    for i, t in titles.items():
        wt(root, f"research/ideas/demo/cards/{i}.md", f"---\nid: {i}\ntitle: {t}\n---\n\n# {t}\n")
    for f, c in {"h0_subset": compare(-0.004, -0.009, 0.001, False), "s1_subset": compare(0.012, 0.006, 0.018, True),
                 "s1_full": compare(0.003, -0.001, 0.007, False), "s1_eng1_full": compare(0.009, 0.004, 0.014, True),
                 "s2_subset": compare(0.001, -0.004, 0.006, False), "e1_subset": compare(0.015, 0.009, 0.021, True)}.items():
        wj(root, f"{ex}/{f}/compare.json", c)
    if rich:
        ideas["s1"]["hypotheses"] = [
            {"id": "H1", "statement": "The atlas prior fixes topology errors on small organs.",
             "prediction": "Fewer connected components per organ than the baseline on the subset.",
             "falsifier": "Component count unchanged or higher.", "status": "supported",
             "evidence": ex + "/s1_subset/compare.json", "reason": "Components drop on every seed."},
            {"id": "H2", "statement": "The gain does not come from longer training.",
             "prediction": "The baseline trained for the same steps stays below the prior.",
             "falsifier": "A matched-steps baseline closes the gap.", "status": "open", "evidence": None,
             "reason": None}]
        ideas["e1"]["hypotheses"] = [
            {"id": "H1", "statement": "Warming up the boundary term avoids the early collapse seen in h0.",
             "prediction": "Training loss of the boundary term stays bounded in the first epoch.",
             "falsifier": "The same collapse appears.", "status": "testing", "evidence": None, "reason": None}]
        ideas["s2"]["hypotheses"] = [
            {"id": "H1", "statement": "Augmentation hides an undertrained model.", "prediction": "Longer training "
             "without augmentation matches the baseline.", "falsifier": "It falls below the baseline.",
             "status": "refuted", "evidence": ex + "/s2_subset/compare.json", "reason": "It falls below by 0.004."}]
    st = {"schema": 1, "slug": "demo-seg", "stage": "evaluate", "round": 1, "created": "2026-11-23 08:00:00",
          "problem": "Improve multi-organ CT segmentation on thin and small structures", "seq": 42,
          "limitations": {"rounds": [{"round": 1, "count": 7, "verify": {"verdict": "sufficient"}}]},
          "baseline": {"experiments": ex + "/baseline", "reproduced": True}, "ideas": ideas,
          "seed_order": ["s1", "h0", "s2", "s3"],
          "validations": {"x": {"experiments": ex + "/s1_subset", "status": "pass"}},
          "best": {}, "review": {"papers": [], "scores": []}, "review_history": [], "meta": {"verdicts": []},
          "audit": {}, "budget": {"used_h": 6.4, "ledgers": {ex + "/baseline": 0.8, ex + "/h0_subset": 0.6,
                                                              ex + "/s1_subset": 0.7, ex + "/s1_full": 1.6,
                                                              ex + "/s1_eng1_full": 1.7, ex + "/s2_subset": 0.5,
                                                              ex + "/e1_subset": 0.5}},
          "log": [{"when": "2026-11-23 08:00:00", "stage": "framing", "text": "initialized"},
                  {"when": "2026-11-23 08:30:00", "stage": "limitations", "text": "limitations round 1: 7 added"},
                  {"when": "2026-11-23 09:00:00", "stage": "seeds", "text": "4 seeds registered"},
                  {"when": "2026-11-23 09:20:00", "stage": "baseline", "text": "baseline reproduced"},
                  {"when": "2026-11-23 11:40:00", "stage": "evaluate", "text": "s1 labeled Good on the full set"}]}
    if rich:
        st["log"].insert(3, {"when": "2026-11-23 09:10:00", "stage": "debate", "text": "tournament round 2 done"})
        st["tournament"] = {
            "ratings": {"s1": 1268, "h0": 1190, "s2": 1221, "s3": 1121},
            "rounds": [{"round": 1, "pairs": [["s1", "s3"], ["h0", "s2"]]}, {"round": 2, "pairs": [["s1", "s2"], ["h0", "s3"]]}],
            "debates": [
                {"id": "d1", "round": 1, "a": "s1", "b": "s3", "winner": "s1",
                 "verdict": "The atlas prior attacks the failure the limitations name; test-time adaptation does not.",
                 "synthesis": "Keep the prior; adapt only its intensity model at test time.",
                 "transcript": "research/ideas/demo/debates/d1.md"},
                {"id": "d2", "round": 1, "a": "h0", "b": "s2", "winner": "s2",
                 "verdict": "The skeptic showed the boundary loss was tried in two cited papers without gain.",
                 "synthesis": None},
                {"id": "d3", "round": 2, "a": "s1", "b": "s2", "winner": "s1",
                 "verdict": "s2 predicts nothing new about thin structures.", "synthesis": None},
                {"id": "d4", "round": 2, "a": "h0", "b": "s3", "winner": "h0",
                 "verdict": "h0 is cheaper to test and its failure would still teach something.", "synthesis": None}]}
        notes = [
            ("finding", "s1", "The atlas prior removes most spurious islands on the pancreas, and the gain holds on every seed.", "analyst"),
            ("failure", "h0", "Boundary loss collapses predictions to empty masks in the first 200 steps; a warm-up should fix it.", "diagnostician"),
            ("finding", "s2", "Without augmentation, longer training overfits by epoch 60; augmentation was not hiding undertraining.", "analyst"),
            ("decision", None, "Evolve from s1 and the h0 failure: atlas prior plus a boundary warm-up (e1).", "idea-evolver")]
        with open(os.path.join(root, ".researchrsi", "notebook.jsonl") if os.path.isdir(os.path.join(root, ".researchrsi")) else
                  _mk(root, ".researchrsi/notebook.jsonl"), "w", encoding="utf-8") as f:
            for k, (kind, idea, text, who) in enumerate(notes):
                f.write(json.dumps({"seq": k + 1, "when": f"2026-11-23 1{k}:05:00", "kind": kind, "idea": idea,
                                    "text": text, "evidence": None, "author": who}) + "\n")
        acts, t = [], now - 5400
        for agent, desc, dur in (("subset-coder", "Implement s1 on the subset", 1500),
                                 ("subset-critic", "Judge s1 against the baseline", 300),
                                 ("fullset-coder", "Scale s1 to the full set", 1800),
                                 ("fullset-critic", "Judge s1 on the full set", 240),
                                 ("idea-evolver", "Evolve from round 0 traces", 420)):
            acts.append({"t": t, "event": "start", "id": "tu_" + agent, "agent": agent, "description": desc,
                         "background": False})
            acts.append({"t": t + dur, "event": "stop", "id": "tu_" + agent, "agent_id": "a_" + agent})
            t += dur + 60
        acts.append({"t": now - 700, "event": "start", "id": "tu_bg1", "agent": "subset-coder",
                     "description": "Implement e1 on the subset", "background": True})
        acts.append({"t": now - 699, "event": "launched", "id": "tu_bg1", "agent_id": "a_bg1"})
        acts.append({"t": now - 640, "event": "start", "id": "tu_bg2", "agent": "referee",
                     "description": "Referee s3 vs e1", "background": True})
        os.makedirs(os.path.join(root, ".researchrsi"), exist_ok=True)
        with open(os.path.join(root, ".researchrsi", "activity.jsonl"), "w", encoding="utf-8") as f:
            for a in acts:
                f.write(json.dumps(a) + "\n")
        wt(root, "paper/v1/paper.json", json.dumps({"name": "demo", "title": "Atlas Priors for Thin Structures"}))
        wt(root, "paper/v1/demo.pdf", "%PDF-1.4\n% placeholder\n")
        for stem, rgb, ok in (("fig_teaser", (236, 230, 244), True), ("fig_method", (245, 240, 230), True),
                              ("fig_results", (221, 235, 221), False)):
            p = os.path.join(root, "paper/v1/figures", stem + ".png")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(png(160, 120, rgb))
            wj(root, f"paper/v1/figures/critique/{stem}.json",
               {"pass": ok, "summary": "Clean." if ok else "Legend covers the bars at the right."})
    os.makedirs(os.path.join(root, ".researchrsi"), exist_ok=True)
    wj(root, ".researchrsi/state.json", st)
    wj(root, ".researchrsi/config.json", {"schema": 1, "root": root, "budget_h": 40.0, "max_rounds": 3, "review_threshold": 8,
                                      "paths": {"paper_root": "paper", "ideas": "research/ideas/demo"}})
    wj(root, ".researchrsi/task_card.json", {"schema": 1, "locked": True, "sealed": ["data/test"]})
    wt(root, "data/test/labels.json", "{\"secret\": true}\n")
    wt(root, "data/val/readme.md", "validation split\n")
    return root


def _mk(root, rel):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--snapshot")
    a = ap.parse_args()
    root = os.path.abspath(a.dir)
    os.makedirs(root, exist_ok=True)
    build(root)
    if a.snapshot:
        sys.path.insert(0, os.path.dirname(HERE))
        from gs import cli
        return cli.main(["dash", "--dir", root, "--once", a.snapshot])
    return 0


if __name__ == "__main__":
    sys.exit(main())
