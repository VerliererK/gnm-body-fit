"""側面軀幹細縫的編輯建議。預設建模與去背不做任何補縫。"""

import numpy as np
from scipy import ndimage

from gnm_observations import view_direction
from gnm_photos import View

MAX_WIDTH = 0.012  # apparent stature, strict upper limit
MIN_ROWS = 0.02
LIMIT = 4096


def side_gaps(view: View) -> list[list[int]]:
    """Propose bounded background runs in a cleaned silhouette.

    Narrow spaces can be real gaps around arms. The wearer reviews the
    actual added pixels before committing. The proposal never changes the
    uploaded image, the mask used for fitting, or either view's measurements.
    Ranges use the original pixel grid and a half-open interval [left,right).
    """
    p = view.profile
    if view_direction(p) == "front":
        return []
    h = p.height_px
    top = p.top + round(h * 0.23)
    trunk = view.mask[top : top + round(h * 0.39)]
    if not len(trunk):
        return []
    # Only search between foreground pixels. An open outside border must
    # remain exactly unchanged, even for a subject touching the frame.
    y, x = np.nonzero(np.diff(~trunk, axis=1, prepend=False, append=False))
    start, end = x[::2], x[1::2]
    selected = (start > 0) & (end < trunk.shape[1]) & (end - start < round(h * MAX_WIDTH))
    rows = y[::2][selected]
    minimum = max(4, h * MIN_ROWS)
    if len(rows) > LIMIT or np.unique(rows).size < minimum:
        return []
    # A short taper at the end of a real arm gap must not become eligible
    # just because an unrelated crack happens to be elsewhere in the image.
    left, right = start[selected], end[selected]
    candidates = np.zeros_like(trunk)
    for row, lo, hi in zip(rows, left, right, strict=True):
        candidates[row, lo:hi] = True
    labels, _ = ndimage.label(candidates, np.ones((3, 3), bool))
    keep = np.array(
        [False] + [ys.stop - ys.start >= minimum for ys, _ in ndimage.find_objects(labels)]
    )
    return np.column_stack([rows + top, left, right])[keep[labels[rows, left]]].tolist()


def preview_mask(view: View, ranges):
    """Reproduce the editor's proposed additions for research comparisons only."""
    candidate = view.mask.copy()
    for y, left, right in ranges:
        candidate[y, left:right] = True
    return candidate
