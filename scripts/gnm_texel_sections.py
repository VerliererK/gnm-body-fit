"""直接比較雙剪影重建與獨立 Portal MX 實際掃描的水平截面。"""

import argparse
import io
import json
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import ConvexHull
from threadpoolctl import threadpool_limits

from gnm_benchmark import stats
from gnm_datasets import DATA
from gnm_mesh_eval import DIRECTIONS, FIELDS, differences, section
from gnm_model import body
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_texel import SHA256, SOURCE, get_archive, paired_frames, selected_files

# Inspect the scan topology independently of any predictions. At 70%, 6/10
# scans already merge one or both arms with the torso. Stop just below there.
RATIOS = (0.50, 0.55, 0.60, 0.65, 0.675)
MODES = ("calibrated", "geometry")


def rings_at(mesh, ratio):
    """Ignore tiny scanner artefacts. Return 2D hulls in descending area order."""
    y = mesh.vertices[:, 1]
    section_3d = mesh.section([0, 1, 0], [0, y.min() + ratio * np.ptp(y), 0])
    if section_3d is None:
        return []
    rings = []
    for part in section_3d.discrete:
        if len(part) > 3:
            hull = ConvexHull(part[:, (0, 2)])
            if hull.volume >= 0.0005:  # 5 cm²
                rings.append(hull)
    return sorted(rings, key=lambda h: h.volume, reverse=True)


def centroid(hull):
    """Polygon area centroid, independent of mesh sampling density."""
    p = hull.points[hull.vertices]
    q = np.roll(p, -1, axis=0)
    weight = p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]
    return weight @ (p + q) / (3 * weight.sum())


def reference_sections(mesh):
    """Estimate yaw once from the two arm centres, with no fitted GNM in scope."""
    rings = {ratio: rings_at(mesh, ratio) for ratio in RATIOS}
    if any(len(group) != 3 for group in rings.values()):
        raise ValueError("Portal MX 截面無法明確分離軀幹和雙臂。")
    _, first, second = rings[0.60]
    lateral = centroid(first) - centroid(second)
    lateral /= np.linalg.norm(lateral)
    x, z = lateral
    axes = np.array([[x, -z], [z, x]]) @ DIRECTIONS
    sections = []
    for central, _, _ in rings.values():
        widths = np.ptp(central.points[central.vertices] @ axes, axis=0)
        sections.append((central.area, widths))
    return sections


def portal_scan(payload, subject):
    prefix = f"Part1/{subject}/"
    consent = payload[prefix + "person.scan.xml"]
    if (
        b"<group>adult</group>" not in consent
        or b"<make_scans_publicly_available>yes<" not in consent
    ):
        raise ValueError("只使用同意公開掃描的成人樣本。")
    stream = io.BytesIO(payload[prefix + "portal_mx/scan.ply"])
    mesh = trimesh.load(stream, file_type="ply", process=False)
    mesh.apply_scale(0.001)  # Portal MX vertices are in mm.
    if not np.isfinite(mesh.vertices).all() or not 1.2 < np.ptp(mesh.vertices[:, 1]) < 2.3:
        raise ValueError("Portal MX 網格單位或數值有誤。")
    return mesh


def infer(front, side, height, geometry):
    """GNM receives the two binary views and the recorded stature alone."""
    result = reconstruct(front, side, height, geometry_only=geometry)
    v = result.fit.vertices
    level = v[:, 1].min() + np.ptp(v[:, 1]) * np.asarray(RATIOS)
    return [section(v, body().surface, y) for y in level], result.calibration_sha256


def summarize(values, subjects):
    rows = np.stack(values)
    subjects = np.asarray(subjects)
    out = {}
    for i, ratio in enumerate(RATIOS):
        out[str(ratio)] = {
            key: stats(errors, subjects) for key, errors in zip(FIELDS, rows[:, i].T, strict=True)
        }
    return out


def evaluate(payload):
    estimates = {mode: [] for mode in MODES}
    people = []
    digests = set()
    for row, first, second in paired_frames(payload):
        front, side = read_view(first), read_view(second)
        for mode in MODES:
            sections, digest = infer(front, side, row.height, mode == "geometry")
            estimates[mode].append(sections)
            if digest is not None:
                digests.add(digest)
        people.append(row.subject)
    if len(digests) != 1:
        raise ValueError("校正權重缺少或版本不一致。")
    # Only consult the independent scans after all estimates have been produced.
    reference = {}
    merged = 0
    for subject in dict.fromkeys(people):
        mesh = portal_scan(payload, subject)
        reference[subject] = reference_sections(mesh)
        merged += len(rings_at(mesh, 0.70)) < 3

    report = {
        "source": SOURCE,
        "archive_sha256": SHA256,
        "model_sha256": digests.pop(),
        "height": "m12",
        "weight": None,
        "input": "binary foreground from Free Fusion frames",
        "reference": "Portal MX scan.ply",
        "people": len(reference),
        "pairs": len(people),
        "arm_contact_at_70_pct": merged,
        "directions": DIRECTIONS.shape[1],
        "orientation": "line between centres of the two arm sections at 60% stature",
    }
    for mode, predictions in estimates.items():
        deviations = [
            differences(reference[person], predicted)
            for person, predicted in zip(people, predictions, strict=True)
        ]
        report[mode] = summarize(deviations, people)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--download", action="store_true", help="與 gnm_texel 共用的 Part 1 檔案。")
    args = parser.parse_args()
    payload = selected_files(get_archive(args.data / "texel", args.download), scan_reference=True)
    with threadpool_limits(limits=1, user_api="blas"):
        report = evaluate(payload)
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / "texel_sections.json"
    dest.write_text(json.dumps(report, allow_nan=False, ensure_ascii=False, indent=2) + "\n")
    print(dest, report["people"], report["pairs"])
    for mode in MODES:
        for level, row in report[mode].items():
            print(mode, level, [round(row[key]["mae"], 3) for key in FIELDS])


if __name__ == "__main__":
    main()
