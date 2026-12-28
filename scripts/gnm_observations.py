"""Scale- and translation-insensitive silhouette observations for two views."""

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from gnm_photos import LEVELS, Profile


@dataclass
class Observations:
    front: Profile
    side: Profile
    trunk_width: np.ndarray
    trunk_depth: np.ndarray
    reliable: np.ndarray
    shoulder: float
    crotch: float | None
    arm_width: float | None
    flags: list[str]

    def validate_pair(self):
        if "duplicate" in self.flags:
            raise ValueError("這兩張照片的輪廓相同，請換一張 90° 側面照。")
        a, b = view_direction(self.front), view_direction(self.side)
        if a == b == "front":
            raise ValueError("兩張都像正面照，請將第二張換成轉滿 90° 的側面照。")
        if a == b == "side":
            raise ValueError("兩張都像側面照，請將第一張換成雙臂微張的正面照。")
        if ("order" in self.flags and "side_pose" in self.flags) or (a, b) == ("side", "front"):
            raise ValueError("正面與側面可能放反了，請核對兩張照片。")


def view_direction(p: Profile):
    """Only classify clear views. Allow ambiguous poses to proceed with warnings.

    Require agreement between the gap at the calves, the two arm gaps and
    the total silhouette span. All three features are independent of stature.
    """
    legs = np.mean(p.count[24:69] >= 2)
    arms = np.mean(p.count[99:132] >= 3)
    span = np.median(p.span[100:132])
    if legs >= 0.55 and arms > 0.50 and span > 0.26:
        return "front"
    if legs <= 0.30 and arms < 0.10 and span < 0.21:
        return "side"
    return None


def smooth(x):
    return ndimage.gaussian_filter1d(ndimage.median_filter(x, size=3), 1.0)


def view_flags(p: Profile, which: str):
    """Use the same pose checks for the upload preview and the final fit."""
    flags = [which + "_" + flag for flag in p.flags]
    belt = (LEVELS > 0.52) & (LEVELS < 0.66)
    if which == "front":
        if np.mean(ndimage.median_filter(p.count >= 3, size=3)[belt]) < 0.40:
            upper = np.max(p.span[146:186])
            flags.append("raised" if upper > 0.42 else "arms")
        if np.mean(p.count[30:68] >= 2) < 0.4:
            flags.append("stance")
    elif which == "side":
        if np.median(p.width[belt]) > 0.26 or np.median(p.span[belt]) > 0.32:
            flags.append("side_pose")
        if np.mean(p.count[belt] > 1) > 0.3:
            flags.append("side_gap")
    else:
        raise ValueError("未知的拍攝方向。")
    return flags


def observe(front, side):
    """Find torso runs below the armpit. Do not treat an arm as extra waist."""
    f, s = front, side
    flags = view_flags(f, "front") + view_flags(s, "side")
    belt = (LEVELS > 0.52) & (LEVELS < 0.66)
    if np.median(f.span[belt]) < 0.85 * np.median(s.span[belt]):
        flags.append("order")
    if np.mean(abs(f.span - s.span)) < 0.004 and np.mean(abs(f.total - s.total)) < 0.004:
        flags.append("duplicate")
    # Arms touching the waist cause both an increase in the central run width
    # and a decrease in the number of runs. Keep explicit evidence of the gap.
    fw = ndimage.median_filter(f.width, size=3)
    gap = ndimage.median_filter(f.count >= 3, size=3)
    reliable = gap & (fw > 0.09) & (fw < 0.34)
    # Approximate shoulder level by the sharpest narrowing into the neck.
    upper = np.where((LEVELS > 0.76) & (LEVELS < 0.88))[0]
    span = smooth(f.span)
    narrowing = -np.gradient(span)
    neck = upper[np.argmax(narrowing[upper])]
    shoulder = float(LEVELS[neck] - 0.024)
    crotch = None
    rows = (LEVELS > 0.30) & (LEVELS < 0.53)
    gap_between_legs = rows & (f.count >= 2) & (fw < 0.74 * f.total)
    high = np.flatnonzero(ndimage.median_filter(gap_between_legs, size=5))
    if len(high) and 0.37 < LEVELS[high[-1]] < 0.51:
        crotch = float(LEVELS[high[-1]] + 0.0025)
    # Estimate the upper arm diameter perpendicular to its long axis.
    arm = (LEVELS >= 0.62) & (LEVELS < 0.735) & reliable
    diameter = None
    if np.sum(arm) >= 5:
        axis = (f.span - f.arms / 2) / 2
        slope = np.clip(np.polyfit(LEVELS[arm], axis[arm], 1)[0], -1.4, 0.0)
        diameter = float(np.median(f.arms[arm]) * 0.5 / np.hypot(1, slope))
        if not 0.025 < diameter < 0.12:
            diameter = None

    # Reject combined torso + arm spans. When both arms are merged throughout,
    # use the exposed hip width to bound the contribution of the occluded rows.
    waist = (LEVELS > 0.58) & (LEVELS < 0.68)
    typical = (
        np.median(fw[belt & reliable]) if (belt & reliable).any() else np.quantile(fw[belt], 0.25)
    )
    reliable |= (fw < 1.13 * typical) & (fw > 0.63 * typical) & (LEVELS < 0.70)
    reliable &= (LEVELS >= 0.445) & (LEVELS <= 0.76)
    depth = smooth(s.width)
    if not np.any(reliable) and not {"arms", "raised"}.intersection(flags):
        flags.append("arms")
    if "raised" in flags:
        # With raised elbows the torso is exposed, even without detached arms.
        reliable = (LEVELS >= 0.46) & (LEVELS <= 0.72) & (fw > 0.08) & (fw < 0.35)
        torso = np.clip(fw, 0.08, 0.35)
    elif "arms" in flags:
        # The arm diameter is uncertain. Downweight these rows during fitting.
        reliable &= gap
        torso = fw.copy()
        arm = np.clip(0.055 * np.median(depth[waist]) / 0.14, 0.038, 0.077)
        lost = np.where(gap, 0, np.where(f.count == 2, 1, 2))
        torso -= lost * arm * np.clip((LEVELS - 0.40) / 0.13, 0, 1)
        torso = np.maximum(torso, 0.94 * np.minimum(0.23, depth))
        torso = np.clip(torso, 0.105, 0.305)
    else:
        torso = np.interp(LEVELS, LEVELS[reliable], fw[reliable])
    return Observations(f, s, smooth(torso), depth, reliable, shoulder, crotch, diameter, flags)


MESSAGES = {
    "small": "人物所占畫面太小，請靠近或使用較高解析度。",
    "cropped": "頭頂或腳底碰到畫面邊界，請保留上下空間。",
    "edges": "左右輪廓碰到邊界，請保留手指兩側空間。",
    "multiple": "出現第二個大型區塊，請確認只有一人入鏡。",
    "arms": "正面手臂遮住腰線，請雙臂向外約 25–35°，讓腋下到臀部看得到背景。",
    "raised": "正面雙手可能舉得太高。請讓手掌低於腰線，雙臂稍微離開身體。",
    "stance": "正面雙腿輪廓重疊，請讓雙腳分開約髖寬，確認小腿間可見背景。",
    "order": "正側面可能放反，請檢查照片順序。",
    "duplicate": "兩張輪廓相同，請分別提供正面與 90° 側面。",
    "side_pose": "側面輪廓過寬，請轉滿 90°，手臂避免突出身體前後。",
    "side_gap": "側面有多重輪廓，請讓雙腳對齊、手臂自然放鬆。",
    "residual": "照片和模型的輪廓差距較大，請先核對身高、姿勢與遮罩。",
    "limit": "體型接近模型能表達的範圍邊界，請用皮尺複核。",
    "height": "此身高超出主要訓練範圍，請確認輸入值並用皮尺複核。",
    "weight": "請確認身高、體重及單位，這組數值在訓練樣本中較少。",
    "conflict": "模型有圍度未能貼合照片估計值，建議重新拍攝。",
    "unstable": "不同校正模型對三圍的估計差異較大，請檢查剪影與拍攝角度，或在相同位置用皮尺複核。",
    "shape": "這組輪廓與訓練資料差異較大。請檢查貼身衣物、鏡頭角度和剪影。",
}


def warnings(flags):
    results = []
    for key in dict.fromkeys(flags):
        if key in MESSAGES:
            results.append(MESSAGES[key])
        else:
            view, code = key.split("_", 1)
            results.append(("正面照" if view == "front" else "側面照") + "｜" + MESSAGES[code])
    return results
