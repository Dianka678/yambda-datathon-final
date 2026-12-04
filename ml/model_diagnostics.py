"""Aggregate probability calibration and pairwise feature associations."""

import numpy as np
from scipy.stats import rankdata


def feature_correlations(features):
    labels = list(features)
    rows = []
    for left in labels:
        row = []
        for right in labels:
            a, b = features[left], features[right]
            valid = np.isfinite(a) & np.isfinite(b)
            a, b = a[valid], b[valid]
            rho = None
            if len(a) >= 2 and np.ptp(a) and np.ptp(b):
                rho = float(np.corrcoef(rankdata(a), rankdata(b))[0, 1])
            row.append({"rho": rho, "n": int(len(a))})
        rows.append(row)
    return {"features": labels, "rows": rows}
