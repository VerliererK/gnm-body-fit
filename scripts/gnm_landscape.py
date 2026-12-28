"""檢查橫拍彩照。在首輪人物周圍保留左右空間，以原像素再去背。"""

from dataclasses import dataclass

import numpy as np

from gnm_photos import View, from_mask, read_image, view_from_image

SETTINGS = {
    "protocol": "horizontal reframe v1",
    "min_aspect": 1.2,
    "min_width_over_height": 2 / 3,
    "side_margin_over_height": 0.07,
    "max_width_fraction": 0.85,
    "min_iou": 0.70,
    "max_end_shift": 0.075,
}
SOURCE = "ppmattingv2_reframed"
UNSAFE = frozenset(("cropped", "edges", "multiple"))


@dataclass(frozen=True)
class Alternative:
    view: View | None
    reason: str


def columns(original):
    """Keep the full height. Return a half-open range inside the original image."""
    if original.source != "ppmattingv2" or UNSAFE.intersection(original.profile.flags):
        return None
    rows, cols = original.mask.shape
    spec = SETTINGS
    if cols < spec["min_aspect"] * rows:
        return None
    x = np.flatnonzero(original.mask.any(axis=0))
    if not len(x):
        return None
    xmin, xmax = int(x[0]), int(x[-1]) + 1
    width = max(
        round(rows * spec["min_width_over_height"]),
        xmax - xmin + round(rows * 2 * spec["side_margin_over_height"]),
    )
    if width > cols * spec["max_width_fraction"]:
        return None
    left = min(max(0, round((xmin + xmax - width) / 2)), cols - width)
    return left, left + width


def comparable(before, after):
    """Reject changed subjects, clipped hands/feet or large changes in apparent stature."""
    intersection = np.count_nonzero(before.mask & after.mask)
    if intersection < SETTINGS["min_iou"] * np.count_nonzero(before.mask | after.mask):
        return False
    a, b = before.profile, after.profile
    top = a.top - b.top
    bottom = top + a.height_px - b.height_px
    return max(abs(top), abs(bottom)) <= SETTINGS["max_end_shift"] * a.height_px


def reframe(image, original, *, review=False):
    """Never use a ground-truth mask to position or validate the cropped view."""
    height, width = original.mask.shape
    if image.size != (width, height):
        raise ValueError("原圖和剪影大小不同。")
    span = columns(original)
    if span is None:
        return Alternative(None, "ineligible")
    left, right = span
    try:
        detail = view_from_image(image.crop((left, 0, right, height)), mode="photo", review=review)
        if UNSAFE.intersection(detail.profile.flags):
            return Alternative(None, "edge_or_multiple")
        expanded = np.zeros_like(original.mask)
        expanded[:, left:right] = detail.mask
        result = from_mask(expanded, SOURCE)
    except ValueError:
        return Alternative(None, "rejected")
    if not comparable(original, result):
        return Alternative(None, "mismatch")
    if np.array_equal(original.mask, result.mask):
        return Alternative(None, "identical")
    if detail.boundary_box:
        x, y, w, h = detail.boundary_box
        result.boundary_box = (x + left, y, w, h)
    return Alternative(result, "available")


def read_reframed(source, mode="auto"):
    """Opt-in CLI workflow. Read once, preserve the original if the second pass is unsafe."""
    image = read_image(source)
    original = view_from_image(image, mode=mode)
    return reframe(image, original).view or original
