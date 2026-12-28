"""從相片取得外輪廓與逐列觀測。所有像素運算都在本機執行。"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from scipy import ndimage

from gnm_boundary import boundary_window
from gnm_weights import MATTE

register_heif_opener(thumbnails=False, depth_images=False, aux_images=False)
FORMATS = ("JPEG", "PNG", "WEBP", "HEIF", "AVIF")

# PP-MattingV2 STDC1 human 512 (PaddleSeg, Apache-2.0), converted by t04glovern.
FIXED = {
    "sha256": MATTE.sha256,
    "long_side": 960,
    "threshold": 0.35,
    "guided_radius": 2,
    "guided_epsilon": 0.005,
}
MATTING = {
    **FIXED,
    # (photo long side, alpha threshold, weight of the luminance-guided output)
    "resolution_curve": [[320, 0.23, 0], [480, 0.15, 0], [640, 0.15, 0], [960, 0.35, 1]],
}
BASELINE = {"sha256": MATTE.sha256, "long_side": 768, "threshold": 0.50, "guided_radius": 0}
MAX_PIXELS = 50_000_000
LEVELS = (np.arange(200) + 0.5) / 200  # 由腳往上，單位為身高比例


@lru_cache(maxsize=1)
def matting_session():
    """Only downloads public weights. Never send the photo or its name."""
    import onnxruntime as ort

    ort.disable_telemetry_events()
    weights = MATTE.resolve()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    return ort.InferenceSession(str(weights), options, providers=["CPUExecutionProvider"])


def read_image(source):
    """Read paths or binary streams, honour phone orientation, discard metadata."""
    return read_oriented(source)[0]


def read_oriented(source):
    """Return clean pixels and whether a browser may need a normalized preview."""
    try:
        # Pillow's JPEG plugin detects MPO phone photos internally. MPO
        # cannot be passed as a standalone decoder for an unknown file.
        with Image.open(source, formats=FORMATS) as src:
            if src.width * src.height > MAX_PIXELS or min(src.size) < 48:
                raise ValueError("照片長寬至少需 48 px，總像素須在 5,000 萬以內。")
            if getattr(src, "n_frames", 1) != 1 and src.format != "MPO":
                raise ValueError("請使用單張靜態相片。")
            src.draft("RGB", (1600, 1600))
            im = ImageOps.exif_transpose(src)
            # Read after loading. PNG may carry EXIF after its image data.
            transformed = src.getexif().get(274, 1) in range(2, 9)
            im.thumbnail((1800, 1800))
            # Retain palette transparency for mask detection, discard embedded
            # metadata before the optional browser preview is encoded.
            if "transparency" in im.info:
                im = im.convert("RGBA")
            # exif_transpose may populate a separate, decoded Exif cache. Clearing
            # info alone leaves that cache readable via getexif() after rotations.
            clean = im.copy()
            clean.info.clear()
            clean.format = src.format
            return clean, transformed
    except (OSError, KeyError, Image.DecompressionBombError, UnidentifiedImageError) as error:
        raise ValueError("無法讀取照片，請使用完整的 JPEG、PNG、WebP、HEIC 或 AVIF。") from error


def refine_alpha(matte, image, radius, epsilon):
    """Local linear guided filter. Preserve the high-resolution photo edges."""
    luminance = np.asarray(image.convert("L"), dtype=np.float32) / 255
    alpha = np.asarray(matte, dtype=np.float32) / 255

    def box(x):
        return ndimage.uniform_filter(x, size=2 * radius + 1)

    mu, mean = box(luminance), box(alpha)
    var = box(luminance * luminance) - mu * mu
    slope = (box(luminance * alpha) - mu * mean) / (var + epsilon)
    return (box(mean - slope * mu) + box(slope) * luminance).clip(0, 1)


def _matte(matte, image, config):
    """Avoid a second smoothing pass when the input was already enlarged for ONNX.

    A radius of two input pixels can seal a real gap on a small image. Blend
    continuously into the original guided filter as native detail increases.
    """
    if not config["guided_radius"]:
        return matte, None, None
    threshold, blend = config["threshold"], 1.0
    if "resolution_curve" in config:
        grid, levels, weights = np.asarray(config["resolution_curve"]).T
        side = max(image.size)
        threshold = float(np.interp(side, grid, levels))
        blend = float(np.interp(side, grid, weights))
    if blend > 0:
        alpha = refine_alpha(matte, image, config["guided_radius"], config["guided_epsilon"])
    if blend < 1:
        raw = np.asarray(matte, dtype=np.float32) / 255
        alpha = raw if not blend else (1 - blend) * raw + blend * alpha
    return Image.fromarray(np.uint8(alpha >= threshold) * 255), alpha, threshold


def matte_mask(matte, image, config=MATTING):
    return _matte(matte, image, config)[0]


def _segment(image, mode, config):
    """Keep the soft output available only until the preview box is computed."""
    if mode not in ("auto", "mask", "photo"):
        raise ValueError("未知的輸入類型。")
    if mode == "auto" and ("A" in image.getbands() or "transparency" in image.info):
        alpha = image.convert("RGBA").getchannel("A")
        if alpha.getextrema()[0] < 32:
            return alpha, "alpha", None, None
    if mode != "photo":
        gray = image.convert("L")
        pixels = np.asarray(gray)
        # Accept NumPy's common uint8 0/1 mask convention, either polarity.
        if pixels.max() == 1:
            gray = Image.fromarray(pixels * np.uint8(255))
            pixels = np.asarray(gray)
        # Resampling a large mask introduces a small antialiased edge band.
        if mode == "mask" or np.mean((pixels < 4) | (pixels > 251)) > 0.982:
            border = np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]])
            mask = ImageOps.invert(gray) if np.median(border) > 127 else gray
            return mask, "mask", None, None
    mask, alpha, level = _matte(predict_matte(image, config), image, config)
    return mask, "ppmattingv2", alpha, level


def segment(image, mode="auto", *, baseline=False, matting=MATTING):
    """Return a mask at the input resolution. Alpha/mask inputs bypass ONNX."""
    return _segment(image, mode, BASELINE if baseline else matting)[:2]


def predict_matte(image, config=MATTING):
    """PP-MattingV2's unthresholded, 8-bit prediction on the original pixel grid."""
    session = matting_session()
    w, h = image.size
    size = config["long_side"]
    scale = min(size / max(w, h), (size * 2 / 3) / min(w, h))
    dims = tuple(max(32, 32 * round(axis * scale / 32)) for axis in (w, h))
    rgb = image.convert("RGB").resize(dims, Image.Resampling.LANCZOS)
    x = (np.asarray(rgb, np.float32) / 127.5 - 1).transpose(2, 0, 1)[None]
    alpha = session.run(None, {"img": x})[0][0, 0]
    matte = Image.fromarray(np.uint8(np.round(np.clip(alpha, 0, 1) * 255)))
    return matte.resize((w, h), Image.Resampling.BILINEAR)


@dataclass
class Profile:
    # All lengths are in fractions of the apparent standing height. Array row k
    # corresponds to LEVELS[k]. Gaps between a limb and the torso are retained.
    width: np.ndarray  # widest connected run (torso at trunk levels)
    span: np.ndarray  # extreme-to-extreme width, including arms
    total: np.ndarray  # occupied width, excluding gaps
    centre: np.ndarray  # midpoint of widest run, relative to mid torso
    arms: np.ndarray  # combined width of detached runs
    count: np.ndarray  # number of significant runs
    height_px: int
    top: int
    left: float
    facing: int  # side view, +1 means pointing right
    flags: tuple[str, ...]

    def at(self, values, levels):
        return np.interp(levels, LEVELS, values)


@dataclass
class View:
    mask: np.ndarray
    profile: Profile
    source: str
    boundary_box: tuple[int, int, int, int] | None = None


def clean_mask(mask):
    """Discard detached background, but preserve spaces at armpits and crotch."""
    mask = np.asarray(mask, dtype=bool)
    if mask.ndim != 2 or min(mask.shape) < 16:
        raise ValueError("遮罩應為二維影像。")
    labels, count = ndimage.label(mask, structure=np.ones((3, 3), bool))
    if not count:
        raise ValueError("找不到人物，請確認光線及背景，讓全身清楚入鏡。")
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    best = int(sizes.argmax())
    area = sizes[best]
    if area < 0.004 * labels.size or area > 0.85 * labels.size:
        raise ValueError("人物範圍異常，請讓單人從頭到腳完整入鏡。")
    flags = []
    if count > 1 and np.partition(sizes, -2)[-2] > 0.2 * area:
        flags.append("multiple")
    return labels == best, flags


def profile(mask, flags=()):
    """Measure at the centres of horizontal strips, preserving aspect ratio."""
    flags = list(flags)
    rows = mask.sum(axis=1)
    valid = np.flatnonzero(rows >= max(2, round(mask.shape[0] * 0.003)))
    if len(valid) < 60:
        raise ValueError("人物太小，請靠近並讓全身占畫面高度約八成。")
    top, bottom = int(valid[0]), int(valid[-1])
    height = bottom - top + 1
    if height < 250 or height < mask.shape[0] * 0.35:
        flags.append("small")
    if top < 2 or bottom >= mask.shape[0] - 2:
        flags.append("cropped")
    if mask[:, :2].any() or mask[:, -2:].any():
        flags.append("edges")
    lines = mask[bottom - np.floor(LEVELS * height).astype(int)]
    # Horizontal closing below 0.4% of height removes small internal cracks.
    gap = max(1, round(height * 0.004))
    if gap > 1:
        lines = ndimage.maximum_filter1d(lines, gap, axis=1, origin=-(gap % 2 == 0))
        lines = ndimage.minimum_filter1d(lines, gap, axis=1)
    indices, edges = np.nonzero(np.diff(lines, axis=1, prepend=False, append=False))
    start, end = edges[::2], edges[1::2]
    idx = indices[::2]
    ok = end - start >= max(1, int(0.005 * height))
    start, end, idx = start[ok], end[ok], idx[ok]
    width = end - start
    n = len(LEVELS)
    count = np.bincount(idx, minlength=n)
    total = np.bincount(idx, width, minlength=n)
    lows = np.full(n, mask.shape[1], int)
    highs = np.zeros(n, int)
    np.minimum.at(lows, idx, start)
    np.maximum.at(highs, idx, end)
    largest = np.zeros(n)
    np.maximum.at(largest, idx, width)
    centre = np.zeros(n)
    biggest = width == largest[idx]
    centre[idx[biggest]] = 0.5 * (start + end)[biggest]
    valid = count > 0
    if np.sum(valid) < 0.75 * n:
        raise ValueError("剪影有大範圍缺漏，請更換照片。")

    def interpolate(values):
        return np.interp(LEVELS, LEVELS[valid], values[valid]) / height

    span = interpolate(highs - lows)
    body = interpolate(largest)
    total = interpolate(total)
    mid = interpolate(centre)
    origin = float(np.median(mid[105:150]))
    mid -= origin
    # From ankle to toes, the silhouette extends farther in the facing direction.
    toes = np.median(mid[1:7]) - np.median(mid[13:22])
    if abs(toes) < 0.009:
        toes = np.median(mid[175:185]) - np.median(mid[162:168])
    if (
        not 0.045 <= np.median(span[100:135]) <= 0.95
        or np.ptp(span) < 0.018
        or np.median(body[175:192]) > 0.42
    ):
        raise ValueError("這張遮罩無法辨識軀幹，請檢查背景與入鏡範圍。")
    return Profile(
        body,
        span,
        total,
        mid,
        np.maximum(0, total - body),
        count,
        height,
        top,
        origin * height,
        1 if toes >= 0 else -1,
        tuple(flags),
    )


def from_mask(mask, source="mask"):
    mask, flags = clean_mask(mask)
    return View(mask, profile(mask, flags), source)


def view_from_image(image, mode="auto", *, baseline=False, matting=MATTING, review=False):
    matte, kind, alpha, level = _segment(image, mode, BASELINE if baseline else matting)
    view = from_mask(np.asarray(matte) >= 128, kind)
    if review and alpha is not None:
        view.boundary_box = boundary_window(view.profile, alpha, level)
    return view


def read_view(source, mode="auto", *, baseline=False, matting=MATTING):
    return view_from_image(read_image(source), mode, baseline=baseline, matting=matting)
