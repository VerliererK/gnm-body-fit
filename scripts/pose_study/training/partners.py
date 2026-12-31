"""同一人的跨次拍攝配對，只用於有體重且兩次橫向尺度相同的訓練資料。"""

import numpy as np


def pair_indices(ids, rng):
    """隨機排列每人的照片，取下一列作配對。單次拍攝保留原圖。"""
    order = np.lexsort((rng.random(len(ids)), ids))
    successor = np.roll(order, -1)
    change = ids[order] != ids[successor]
    change[-1] = True
    successor[change] = order[np.roll(change, 1)]
    partner = np.empty_like(order)
    partner[order] = successor
    return partner
