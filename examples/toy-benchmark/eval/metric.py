"""The benchmark's metric (protected after `researchrsi exp seal`): accuracy per dataset, and their unweighted mean."""
import numpy as np


def accuracy(y_true, y_pred):
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    if y_true.shape != y_pred.shape:
        raise ValueError(f"{len(y_pred)} predictions for {len(y_true)} rows")
    return float((y_true == y_pred).mean())


def summarize(per_dataset):
    return {"accuracy_mean": float(np.mean(list(per_dataset.values()))), "per_dataset": per_dataset}
