"""以 COMFI 實拍建模，對照光學動作捕捉衍生的關節中心距離。

The reference tracks are opened only after all predictions. Vicon and GNM
use different joint definitions. These are lengths, not circumferences.
"""

import argparse
import base64
import csv
import hashlib
import io
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _interval, stats
from gnm_comfi_data import (
    MANIFEST_SHA256,
    SOURCE,
    VIEWS,
    decode_frame,
    inputs,
    manifest,
    prepare,
)
from gnm_datasets import DATA
from gnm_export import as_json, export_files, viewer_html, viewer_payload
from gnm_model import body
from gnm_paths import output_dir
from gnm_photos import MATTING, read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH

PILOT = "1012"
EXAMPLE = "2112"
SOURCE_REVISION = "61e25ef8a723a5ec4f26880d53b33e10db428943"
MARKERS = (
    "RSHO",
    "LSHO",
    "RASI",
    "LASI",
    "RPSI",
    "LPSI",
    "LELB",
    "LMELB",
    "LWRI",
    "LMWRI",
)
PARTS = ("upper_arm_length", "forearm_length", "thigh_length", "shin_length")
MEASURES = (*PARTS, "arm_length", "leg_length", "shoulder_width", "torso_length")
MODES = ("template", "geometry", "geometry_weight", "height", "height_weight")
# Both conventions use subject left (not the left side of the image).
NAMES = (
    "Right_Shoulder",
    "Left_Shoulder",
    "Left_Elbow",
    "Left_Wrist",
    "Right_Hip",
    "Left_Hip",
    "Left_Knee",
    "Left_Ankle",
)
GNM = (
    "right_arm",
    "left_arm",
    "left_elbow",
    "left_hand",
    "right_leg",
    "left_leg",
    "left_knee",
    "left_foot",
)


def distances(joints):
    """Input is (..., 8, 3) in cm. Use 3D lengths before temporal reduction."""

    def norm(vector):
        return np.linalg.norm(vector, axis=-1)

    upper, lower, thigh, shin = (
        norm(joints[..., j, :] - joints[..., k, :]) for j, k in ((1, 2), (2, 3), (5, 6), (6, 7))
    )
    shoulder = norm(joints[..., 0, :] - joints[..., 1, :])
    trunk = norm((joints[..., :2, :] - joints[..., 4:6, :]).mean(axis=-2))
    return np.stack(
        (upper, lower, thigh, shin, upper + lower, thigh + shin, shoulder, trunk), axis=-1
    )


def positions(path, names):
    with path.open(encoding="utf-8-sig", newline="") as file:
        header = next(csv.reader(file))
        if len(header) != len(set(header)):
            raise ValueError("COMFI 關節欄位重複。")
        columns = [header.index(f"{name}_{axis}[mm]") for name in names for axis in "XYZ"]
        mm = np.genfromtxt(file, delimiter=",", usecols=columns, ndmin=2)
    return mm.reshape(-1, len(names), 3) / 10


def marker_check(joints, markers):
    """Secondary check of shoulder convention. Keep the supplied CSV intact.

    In comfi-examples get_torso_pose(), Y is the unit direction from the
    pelvis marker centroid to the shoulder marker midpoint. Orthogonalizing
    the frame leaves this axis unchanged. compute_joint_centers_from_mks()
    moves each shoulder marker 0.17 times the biacromial distance down Y.
    """
    if len(joints) != len(markers):
        raise ValueError("COMFI 靜態關節與標記影格數不一致。")
    if not np.isfinite(markers).all() or not np.isfinite(joints).all():
        raise ValueError("COMFI 靜態關節或標記有缺值。")
    shoulder = markers[:, :2]
    up = shoulder.mean(1) - markers[:, 2:6].mean(1)
    height = np.linalg.norm(up, axis=1)
    width = np.linalg.norm(shoulder[:, 0] - shoulder[:, 1], axis=1)
    if len(height) == 0 or np.any(height <= 0) or np.any(width <= 0):
        raise ValueError("沒有可用的 COMFI 軀幹軸。")
    alternate = joints.copy()
    alternate[:, :2] = shoulder - ((0.17 * width / height)[:, None] * up)[:, None, :]
    delta = np.linalg.norm(alternate[:, 1] - joints[:, 1], axis=1)
    # The elbow and wrist midpoints are independent checks of row alignment.
    control = np.stack((markers[:, 6:8].mean(1), markers[:, 8:10].mean(1)), axis=1)
    control_error = np.linalg.norm(control - joints[:, 2:4], axis=2)
    if control_error.max() > 1e-4:
        raise ValueError("COMFI 肘腕標記和關節資料未對齊。")
    return alternate, float(np.median(delta)), float(control_error.max())


def references(folder):
    joints = positions(folder / "reference.csv", NAMES)
    markers = positions(folder / "markers.csv", MARKERS)
    alt, gap, control = marker_check(joints, markers)

    def aggregate(array):
        return np.median(distances(array), axis=0), len(array), len(array)

    return aggregate(joints), aggregate(alt), gap, control


def gnm_lengths(model, joints):
    return distances(joints[[model.jid[k] for k in GNM]] * 100)


def display_images(raw, views):
    """Derivatives of the single fixed example, generated only AFTER inference.

    Use fixed image coordinates for reproducible framing. Cover the already
    blurred face in the display copy. No full video or raw frame in the page.
    """
    items = []
    boxes = [
        ((596, 98, 862, 660), (689, 137, 767, 202)),
        ((696, 109, 941, 613), (777, 167, 852, 223)),
    ]
    for blob, view, (crop, redaction) in zip(raw, views, boxes, strict=True):
        image = Image.open(io.BytesIO(blob)).convert("RGB")
        image.info.clear()
        ImageDraw.Draw(image).rounded_rectangle(redaction, radius=7, fill="#243a43")
        rgb = image.crop(crop)
        mask = Image.fromarray(view.mask).crop(crop)
        record = {}
        for name, picture, kind in (("photo", rgb, "JPEG"), ("mask", mask, "PNG")):
            buf = io.BytesIO()
            picture.save(buf, kind, quality=91, optimize=True)
            record[name] = base64.b64encode(buf.getvalue()).decode("ascii")
        items.append(record)
    return items


def estimate(raw, height, weight, *, export=False):
    """No reference data, subject ID, camera calibration or gender."""
    views = [read_view(io.BytesIO(blob)) for blob in raw]
    if len(views) != 2 or any(v.source != "ppmattingv2" for v in views):
        raise ValueError("兩張彩色影格都需要自動去背。")
    model = body()
    scale = height / (100 * np.ptp(model.base[:, 1]))
    predictions = {"template": gnm_lengths(model, model.joints * scale)}
    flags = {}
    example = {}
    for mode in MODES[1:]:
        result = reconstruct(
            *views,
            height,
            weight if mode.endswith("_weight") else None,
            geometry_only=mode.startswith("geometry"),
        )
        lengths = gnm_lengths(model, result.fit.joints)
        for k, value in zip(MEASURES, lengths, strict=True):
            if (
                k in result.fit.measurements
                and abs(value - 100 * result.fit.measurements[k]) > 1e-6
            ):
                raise RuntimeError("COMFI 量測與匯出長度不符。")
        predictions[mode] = lengths
        flags[mode] = result.fit.flags
        if export and mode in ("height", "height_weight"):
            example[mode] = export_files(result, include_viewer=False)
    if export:
        example["images"] = display_images(raw, views)
        example["inputs"] = {"height_cm": height, "weight_kg": weight}
    return predictions, flags, example


def predict_all(root, plan):
    predictions, failures, sample = {}, Counter(), None
    for person, spec in tqdm(plan["cases"].items(), desc="COMFI RGB"):
        params = inputs(root, person)
        raw = [decode_frame(root / person / key, spec[key]["frame"]) for key in VIEWS]
        try:
            result, flags, example = estimate(raw, *params, export=person == EXAMPLE)
        except ValueError as exc:
            failures[str(exc)] += 1
            continue
        predictions[person] = result, flags
        if person == EXAMPLE:
            sample = example
    return predictions, failures, sample


def summarize(predictions, references):
    ids = np.array(list(predictions))
    if len(ids) == 0 or set(predictions) != set(references):
        raise ValueError("COMFI 沒有可逐人配對的預測與量測。")
    labels = np.stack([references[key][0] for key in ids])
    summaries, scores = {}, {}
    for mode in MODES:
        estimates = np.stack([predictions[key][0][mode] for key in ids])
        delta = estimates - labels
        if delta.shape != (len(ids), len(MEASURES)) or not np.all(np.isfinite(delta)):
            raise ValueError("COMFI 預測或參考長度有誤。")
        # No double counting. Whole arm, whole leg, shoulder and torso are
        # separate diagnostics, outside of the four-segment primary metric.
        absolute = abs(delta[:, : len(PARTS)]).mean(axis=1)
        scores[mode] = absolute
        item = {
            "measurements": {key: stats(e, ids) for key, e in zip(MEASURES, delta.T, strict=True)},
            "four_segments_mae_cm": float(absolute.mean()),
            "four_segments_ci95_cm": _interval(absolute),
        }
        if mode != "template":
            warnings = [predictions[key][1][mode] for key in ids]
            item["warnings_by_pair"] = dict(Counter(flag for row in warnings for flag in row))
            item["pairs_without_warnings"] = sum(not row for row in warnings)
        if (ids != PILOT).any():
            item["excluding_pilot_mae_cm"] = float(absolute[ids != PILOT].mean())
        summaries[mode] = item
    comparisons = {}
    for a, b in (
        ("template", "height"),
        ("template", "height_weight"),
        ("geometry", "height"),
        ("geometry_weight", "height_weight"),
        ("height", "height_weight"),
    ):
        gain = scores[a] - scores[b]
        comparisons[f"{a}_to_{b}"] = {
            "reduction_cm": float(gain.mean()),
            "ci95_cm": _interval(gain),
            "improved_people": int((gain > 0).sum()),
            "worse_people": int((gain < 0).sum()),
        }
    return {
        "people": len(predictions),
        "excluding_pilot_people": int((ids != PILOT).sum()),
        "reference_frames": sum(v[2] for v in references.values()),
        "finite_frames": sum(v[1] for v in references.values()),
        "modes": summaries,
        "paired": comparisons,
    }


def score(root, plan, predictions, failures, download=False):
    if len(predictions) + sum(failures.values()) != len(plan["cases"]):
        raise ValueError("COMFI 評估缺少輸入。")
    prepare(root, plan, download, references=True)
    tracks = {p: references(root / p) for p in predictions}
    supplied = {p: row[0] for p, row in tracks.items()}
    secondary = {p: row[1] for p, row in tracks.items()}
    baseline = summarize(predictions, supplied)
    sensitivity = summarize(predictions, secondary)
    gaps = [row[2] for row in tracks.values()]
    report = {
        "source": SOURCE,
        "manifest_sha256": MANIFEST_SHA256,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "license": "COMFI, Chalabi et al. (2025), CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "matting": MATTING,
        "input": "camera_2 Static and CircularWalking RGB, height, optional weight",
        "attempted": len(plan["cases"]),
        "failures": dict(failures),
        "primary_segments": list(PARTS),
        **baseline,
        "shoulder_sensitivity": {
            "source": f"https://github.com/Gepetto/comfi-examples/blob/{SOURCE_REVISION}/comfi_examples/human_model_utils.py#L1365-L1443",
            "change": "Only the two shoulder points are recomputed. Same predictions, same frames.",
            "mean_left_shoulder_gap_cm": float(np.mean(gaps)),
            "range_left_shoulder_gap_cm": [min(gaps), max(gaps)],
            "max_elbow_wrist_control_cm": max(row[3] for row in tracks.values()),
            **sensitivity,
        },
    }
    if EXAMPLE in predictions:
        item = plan["cases"][EXAMPLE]
        expected, valid, total = supplied[EXAMPLE]

        def values(row):
            return {k: round(float(v), 4) for k, v in zip(MEASURES, row, strict=True)}

        report["example"] = {
            "subject": EXAMPLE,
            "camera": 2,
            "static_frame": item["front.mp4"]["frame"],
            "walking_frame": item["side.mp4"]["frame"],
            "reference_frames": total,
            "finite_frames": valid,
            "reference_cm": values(expected),
            "marker_shoulder_cm": values(secondary[EXAMPLE][0]),
            "predictions_cm": {
                mode: values(estimate) for mode, estimate in predictions[EXAMPLE][0].items()
            },
            "changes": "Selected two frames. Face covered, frames cropped and recompressed for display. Automatic foreground masks and GNM fits.",
        }
    return report


def build_page(report, sample):
    if report["example"]["subject"] != EXAMPLE:
        raise ValueError("COMFI 互動頁僅限預先選定的公開案例。")
    extra = {
        "study": report,
        "height": viewer_payload(sample["height"]),
        "images": sample["images"],
        "inputs": sample["inputs"],
    }
    return viewer_html(sample["height_weight"], comparison=extra, study="comfi")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--download", action="store_true", help="下載 COMFI 研究所需片段，約 1 GB，CC BY 4.0。"
    )
    args = parser.parse_args()
    root = args.data / "comfi"
    plan = manifest()
    prepare(root, plan, args.download)
    with threadpool_limits(limits=1, user_api="blas"):
        estimates, failures, sample = predict_all(root, plan)
    report = score(root, plan, estimates, failures, args.download)
    page = build_page(report, sample) if sample is not None else None
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp)
        (staged / "comfi.json").write_bytes(as_json(report))
        if page is not None:
            (staged / "comfi.html").write_bytes(page)
        for file in staged.iterdir():
            file.replace(folder / file.name)
    print(f"COMFI {report['people']}/{report['attempted']}")
    for name, row in report["modes"].items():
        print(f"{name}  {row['four_segments_mae_cm']:.3f} cm")


if __name__ == "__main__":
    main()
