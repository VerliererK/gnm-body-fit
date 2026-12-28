"""從現有去背結果挑一處軀幹邊界供放大查看。不更動剪影或建模。"""

import numpy as np

# Distances are fractions of the apparent standing height, measured down
# from the head. Use the same grid for the front and side, even after swapping.
SETTINGS = {
    "algorithm": "PP-MattingV2 threshold proximity, squared row sums v1",
    "width": 0.30,
    "height": 0.125,
    "first": 0.23,
    "last": 0.55,
    "step": 0.01,
    "control": 0.39,
    "horizontal_reach": 0.18,
    "horizontal_fade": 0.065,
    "vertical_centre": 0.385,
    "vertical_sd": 0.08,
    "vertical_floor": 0.10,
}


def candidates(profile, shape):
    """Return (x, y, width, height) windows, clipped to the original mask."""
    rows, cols = shape
    h = profile.height_px
    x0 = profile.left
    s = SETTINGS
    width = min(cols, max(1, round(h * s["width"])))
    height = min(rows, max(1, round(h * s["height"])))
    x = min(cols - width, max(0, round(x0 - width / 2)))
    centres = np.arange(s["first"], s["last"] + 0.5 * s["step"], s["step"])
    top = profile.top + np.rint(h * centres - height / 2).astype(int)
    return [(x, int(y), width, height) for y in np.unique(top.clip(0, rows - height))]


def waist_window(profile, boxes):
    """Fixed review window of the same size, used only for the benchmark."""
    y = profile.top + SETTINGS["control"] * profile.height_px
    return min(boxes, key=lambda box: abs(box[1] + box[3] / 2 - y))


def boundary_window(profile, alpha, threshold):
    """Locate a strip of uncertain edges, not a probability or a physical waist.

    Score pixels near the existing decision threshold, favoring contiguous
    uncertainty across a row. The soft field is never sent to the browser.
    """
    if not 0 < threshold < 1:
        raise ValueError("去背門檻須介於 0 與 1 之間。")
    boxes = candidates(profile, alpha.shape)
    _, top, _, height = boxes[0]
    last = boxes[-1][1] + height
    a = alpha[top:last]
    margin = np.minimum(a / threshold, (1 - a) / (1 - threshold)).clip(0, 1)
    h, s = profile.height_px, SETTINGS
    dx = (np.arange(alpha.shape[1]) + 0.5 - profile.left) / h
    dy = (np.arange(top, last) + 0.5 - profile.top) / h
    across = ((s["horizontal_reach"] - abs(dx)) / s["horizontal_fade"]).clip(0, 1)
    down = s["vertical_floor"] + np.exp(
        -0.5 * ((dy - s["vertical_centre"]) / s["vertical_sd"]) ** 2
    )
    rows = (margin * across).sum(axis=1) ** 2 * down
    # Accumulate only the candidate strip, including when the mask touches an edge.
    integral = np.r_[0.0, np.cumsum(rows)]
    start = np.array([y - top for _, y, _, _ in boxes])
    score = integral[start + height] - integral[start]
    if not np.isfinite(score).all() or score.max() <= 0:
        return None
    return boxes[int(score.argmax())]
