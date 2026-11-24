# Standardized Nearest Neighbors Are a Strong Baseline for Small Tabular Benchmarks

We propose to z-score every feature on the training split and classify with 5 nearest neighbors (`src/method.py`).
On a four-dataset benchmark (breast cancer, wine, digits, and a 3-class synthetic set; 60/20/20 splits with a fixed
seed, `tools/make_data.py`), standardized 5-NN is simple, needs no tuning, and is the method to beat.

## Results (test split, accuracy)

| Dataset | Standardized 5-NN |
|---|---|
| breast_cancer | 95.6 |
| wine | 97.2 |
| digits | 98.6 |
| synthetic | 71.7 |
| **Mean** | **90.8** |

The primary metric is the unweighted mean accuracy over the four datasets (`eval/metric.py`).

## Limitations noted by the authors
The neighbors use plain Euclidean distance with uniform weights, and k is fixed at 5 for every dataset.
