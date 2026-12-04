"""A stand-in for a training script, for the tests of researchrsi exp: instant, deterministic, and able to misbehave on request.
The numbers it prints are synthetic."""
import argparse
import json
import math
import os
import random
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("--arm", required=True)
ap.add_argument("--data", required=True)
ap.add_argument("--seed", type=int, required=True)
ap.add_argument("--lr", type=float, default=0.001)
ap.add_argument("--wd", type=float, default=0.0)
ap.add_argument("--phase", default="final")
ap.add_argument("--out", required=True)
ap.add_argument("--upstream", default="")
ap.add_argument("--no-json", action="store_true")
a = ap.parse_args()

mode = os.environ.get("TOY_MODE", "")
if os.environ.get("TOY_SLEEP"):
    time.sleep(float(os.environ["TOY_SLEEP"]))
if mode == "crash" or mode == f"crash:{a.arm}":
    print("RuntimeError: CUDA out of memory", flush=True)
    sys.exit(3)
seed = 0 if mode == "noseed" else a.seed
rng = random.Random(f"{a.arm}|{a.data}|{seed}" if mode != "noarm" else f"{a.data}|{seed}")
base = {"A1": 84.0, "A2": 80.0, "A5": 80.5, "A7": 70.0}.get(a.arm, 75.0) if mode != "noarm" else 80.0
base -= 2.0 if a.data == "D2" else 0.0
tune = -abs(math.log10(a.lr) + 3) - 10 * a.wd  # best at lr 1e-3, wd 0
val = base + tune + rng.gauss(0, 0.3)
test = val - 0.5 + rng.gauss(0, 0.3)
if a.upstream:
    with open(os.path.join(a.upstream, "metrics.json"), encoding="utf-8") as f:
        test = json.load(f)["test/acc"] - 10
if mode == "nan" or mode == f"nan:{a.arm}":
    val = test = float("nan")
print(f"epoch 1 Val Acc: {val - 5:.4f}")
print(f"epoch 2 Val Acc: {val:.4f}")
m = {"select/acc": val, "train/loss": 0.01}
if a.phase != "tune" or mode == "peek":
    m["test/acc"] = test
    print(f"Test Acc: {test:.4f}")
if mode == "nometric":
    m.pop("test/acc", None)
if not a.no_json:
    with open(os.path.join(a.out, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(m, f)
