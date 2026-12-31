"""用訓練者的重拍校正平均值作為部分訓練目標。"""

import numpy as np

from gnm_predict import VARIANTS, regress


def average_predictions(x, h, w, ids, cal):
    profile = "hw" if w is not None else "h"
    keys = [f"{profile}_full_{tag}" for tag in VARIANTS]
    means = np.mean([regress(x, h, w, cal[key]) for key in keys], axis=0)
    _, idx, n = np.unique(ids, return_inverse=True, return_counts=True)
    average = np.zeros((len(n), means.shape[1]))
    np.add.at(average, idx, means)
    return average[idx] / n[idx, None]
