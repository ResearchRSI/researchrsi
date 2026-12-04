"""Run the method on the benchmark and write metrics.json.

python src/run.py --split val --datasets subset --seed 0 --out runs/x/metrics.json
python src/run.py --split test --test-dir <sealed folder> --datasets full --out <dir>/metrics.json
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.metric import accuracy, summarize  # noqa: E402

BENCH = json.loads((ROOT / "benchmark.json").read_text())


def load_method(path):
    spec = importlib.util.spec_from_file_location("method", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["val", "test"], default="val")
    ap.add_argument("--datasets", default="subset", help="subset, full, or a comma list")
    ap.add_argument("--test-dir", default=None, help="the sealed test folder (researchrsi exp final passes it)")
    ap.add_argument("--method", default=str(ROOT / "src" / "method.py"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    names = BENCH[a.datasets] if a.datasets in ("subset", "full") else a.datasets.split(",")
    fit_predict = load_method(a.method).fit_predict
    target_dir = Path(a.test_dir) if a.split == "test" else ROOT / "data" / a.split
    if a.split == "test" and not a.test_dir:
        sys.exit("the test split is sealed; it is scored only through `researchrsi exp final`")
    per = {}
    for n in names:
        tr = pd.read_csv(ROOT / "data" / "train" / f"{n}.csv")
        te = pd.read_csv(target_dir / f"{n}.csv")
        pred = fit_predict(tr.drop(columns="label").to_numpy(), tr["label"].to_numpy(),
                           te.drop(columns="label").to_numpy(), a.seed)
        per[n] = accuracy(te["label"].to_numpy(), pred)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    res = {**summarize(per), "split": a.split, "datasets": names, "seed": a.seed}
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps(res))


if __name__ == "__main__":
    main()
