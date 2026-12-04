"""Write the toy benchmark's splits: four small classification datasets, 60/20/20 train/val/test, fixed seed."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.datasets import load_breast_cancer, load_digits, load_wine, make_classification

ROOT = Path(__file__).resolve().parents[1] / "data"


def sets():
    bc = load_breast_cancer()
    wi = load_wine()
    dg = load_digits()
    X, y = make_classification(n_samples=1500, n_features=20, n_informative=8, n_redundant=4, n_classes=3,
                               n_clusters_per_class=2, flip_y=0.05, class_sep=0.9, random_state=7)
    return {"breast_cancer": (bc.data, bc.target), "wine": (wi.data, wi.target), "digits": (dg.data, dg.target),
            "synthetic": (X, y)}


def sealed():
    """Splits that `researchrsi exp seal` has sealed for this project. They are never written again."""
    card = ROOT.parent / ".gs" / "task_card.json"
    if not card.exists():
        return set()
    return {Path(s).name for s in json.loads(card.read_text()).get("sealed", []) if Path(s).parent.name == "data"}


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    skip = sealed()
    rng = np.random.default_rng(0)
    for name, (X, y) in sets().items():
        idx = rng.permutation(len(y))
        a, b = int(0.6 * len(y)), int(0.8 * len(y))
        for split, sel in (("train", idx[:a]), ("val", idx[a:b]), ("test", idx[b:])):
            if split in skip:
                continue
            df = pd.DataFrame(X[sel], columns=[f"f{i:02d}" for i in range(X.shape[1])]).round(5)
            df["label"] = y[sel]
            (ROOT / split).mkdir(parents=True, exist_ok=True)
            df.to_csv(ROOT / split / f"{name}.csv", index=False)
    print("wrote", ROOT, f"(sealed, not written: {', '.join(sorted(skip))})" if skip else "")


if __name__ == "__main__":
    main()
