"""非阻斷的拍照建議。提醒使用者檢查畫面，絕不代替身形或角度標註。"""

import numpy as np

from gnm_observations import view_flags

LOWER = slice(34, 71)
MIN_EXCESS = 0.05
QUANTILE = 0.20
ALIGNMENT = (
    "側面的小腿到膝蓋輪廓較寬。請檢查是否轉滿 90°、雙腳有沒有前後錯開，"
    "以及剪影是否帶到背景。若輪廓和站姿正確，可保留照片。"
)


def check_alignment(front, side):
    """Review unusually broad lateral leg silhouettes, without estimating degrees.

    Compare the occupied width in the side image to half that in front at
    the same normalized heights. Use a lower quantile to suppress local
    defects. When the legs already overlap in front, that view needs fixing first.
    """
    if "stance" in view_flags(front, "front"):
        return False
    doubled = 2.0 * side.total[LOWER] - front.total[LOWER]
    return bool(np.quantile(doubled, QUANTILE) > MIN_EXCESS)


def preview_alignment(profile):
    """Only expose the occupied widths needed for a pre-fit comparison after swapping."""
    return {
        "widths": profile.total[LOWER].tolist(),
        "overlap": "stance" in view_flags(profile, "front"),
    }
