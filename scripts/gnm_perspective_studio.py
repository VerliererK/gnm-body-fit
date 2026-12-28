"""MIT/Adobe AMA 實拍壓力測試。只輸出彙總，不重新散布影像或掃描。"""

import argparse
import hashlib
import io
import tarfile
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import numpy as np
import trimesh
from threadpoolctl import threadpool_limits

from gnm_datasets import DATA
from gnm_mesh_eval import section
from gnm_model import body
from gnm_perspective import suggested
from gnm_perspective_eval import provenance, write
from gnm_photos import MATTING, from_mask, read_view
from gnm_pipeline import reconstruct
from gnm_rendered import discrepancy
from gnm_simulation import project, raster
from gnm_texel_sections import RATIOS, centroid, rings_at

SOURCE = "https://people.csail.mit.edu/drdaniel/mesh_animation/"
BASE = "https://groups.csail.mit.edu/graphics/mesh_animation"
VIEWS = {"D_march": (3, 1, 5), "I_march": (3, 1, 5), "T_swing": (1, 3, 7)}
LIMIT = 3 << 20
MEMBERS = {
    "D_march": {
        "template/template.obj": "29e9cde252d5aecf4bd494bed97ce2a4e152d304edb0d7f772561217bde5bf2c",
        "silhouettes/Silhouette3_0000.png": "6eeb6e104564b61c7bc8e0b109e493bf275d14219882e571d09b9e5ee3712415",
        "images/Camera3_0000.jpg": "45bd526abb2423f0bdc7ddc26bf71e886d7ee8f1fa3f558eee32006a5ec624e3",
        "silhouettes/Silhouette1_0000.png": "0346223b044aacd2f6836267d08bf14538d937cabfa73bab70679fe3afde6c72",
        "images/Camera1_0000.jpg": "c93990e435c348cde9568db466008595f1db662af999da83c8df5f1bf95e1f2c",
        "silhouettes/Silhouette5_0000.png": "8f54e909dc396d89f7f154ddcf72eba35ee5e1d1f56d95ac332268c3614c7499",
        "images/Camera5_0000.jpg": "656dc5c602c5fbcae8772178245fb57f8b0b1961ddb7a0e2f1e65a70dd148239",
    },
    "I_march": {
        "template/template.obj": "7eb29729b2331a22af605fbd5eefb1bab8cb9e4bdd17d466c2ccc3bfd0559c44",
        "silhouettes/Silhouette3_0000.png": "9ed8f2abac1b03b1aaba911267c79becd557df002e9094f602fea262ebedb2ee",
        "images/Camera3_0000.jpg": "22c524e13716c0766bf96d821d89d2dc068c390302df132994a5eed42a6675bd",
        "silhouettes/Silhouette1_0000.png": "d108fc153eaafb11d2c76c5981537650bf1b62cec9053eef1c3746eac211b374",
        "images/Camera1_0000.jpg": "6fa595c190bfc5dce7eff703e2166a4e9766a1920172f1eb9f9330e853da36ae",
        "silhouettes/Silhouette5_0000.png": "49cb7c000fa9d77c229e4b80eb0e510f2fc6529d557377676b1d3620b12f585a",
        "images/Camera5_0000.jpg": "809c6330faaa3655d0e61a7c1b9623281d75f634403c4424fff8af779c1f3ae6",
    },
    "T_swing": {
        "template/template.obj": "d7d22068a6aed0effbf0d47f5ff83aee42bf602178a2fba15885e9de9361ca38",
        "silhouettes/Silhouette1_0000.png": "191c536262a048d21a1c6ef4a57df192c8c30bfcc3058c2e686943729d53368f",
        "images/Image1_0000.png": "2ef731c4a27d5f4b2bd549a2162df39045ec51ba2fb966940601412975c2062f",
        "silhouettes/Silhouette3_0000.png": "5135333275c94cd7f8cf7c3cb2665e3ad89c50ce3745141deb4e4a002ab6bcc4",
        "images/Image3_0000.png": "900237e22f095405f59bbc143244d0f768f3c1968749c02ce4e23eb59f8f3fa8",
        "silhouettes/Silhouette7_0000.png": "71936d1f46a25a0db4a320fe3145e671b8dbb5aeb28b93963465396996fa8dda",
        "images/Image7_0000.png": "e4195b5b17fe5d5953b3631bb967a3c06b63792e3f7f7df498d6b6c5a59cd80f",
    },
}


def validate(path, expected):
    if path.stat().st_size > LIMIT:
        raise ValueError(f"{path.name} 超出允許的大小。")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"{path.name} 的 SHA-256 不符。")
    return data


def fetch(stream, directory, wanted):
    """Stream only explicitly named regular files. Never unpack archive paths."""
    pending = dict(wanted)
    with (
        TemporaryDirectory(dir=directory) as temp,
        tarfile.open(fileobj=stream, mode="r|gz", bufsize=2**18) as archive,
    ):
        for item in archive:
            if item.name not in pending or not item.isfile():
                continue
            if not 0 < item.size <= LIMIT:
                raise ValueError("AMA 成員大小異常。")
            with archive.extractfile(item) as src:
                content = src.read(LIMIT + 1)
            if (
                len(content) != item.size
                or hashlib.sha256(content).hexdigest() != pending[item.name]
            ):
                raise ValueError("AMA 成員檢核失敗。")
            dest = directory / item.name
            temp_file = Path(temp) / "member"
            temp_file.touch(mode=0o600, exist_ok=False)
            temp_file.write_bytes(content)
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temp_file.replace(dest)
            del pending[item.name]
            if not pending:
                return
    raise ValueError("AMA 壓縮檔缺少指定影像或網格。")


def source_data(root, code, download):
    folder = root / "ama" / code
    manifest = MEMBERS[code]
    chunks = {}
    for name, digest in manifest.items():
        if (folder / name).exists():
            validate(folder / name, digest)
        else:
            if not download:
                raise FileNotFoundError(f"缺少 {code}/{name}。確認研究用途後可指定 --download。")
            chunks.setdefault(name.split("/")[0], {})[name] = digest
    for chunk, missing in chunks.items():
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with urlopen(f"{BASE}/{code}/{chunk}.tgz", timeout=120) as stream:
            fetch(stream, folder, missing)
    return {name: validate(folder / name, digest) for name, digest in manifest.items()}


def captures(data, code):
    prefix, ext = ("Image", "png") if code == "T_swing" else ("Camera", "jpg")
    rgb, matte = [], []
    for camera in VIEWS[code]:
        rgb.append(read_view(io.BytesIO(data[f"images/{prefix}{camera}_0000.{ext}"]), "photo"))
        matte.append(
            read_view(io.BytesIO(data[f"silhouettes/Silhouette{camera}_0000.png"]), "mask")
        )
    return rgb, matte


def scan_sections(mesh):
    """Select separated, closed, central torso loops without seeing predictions."""
    ref = {}
    y = mesh.vertices[:, 1]
    for t in RATIOS:
        group = rings_at(mesh, t)
        if len(group) != 3:
            continue
        trunk, left, right = group
        x, a, b = (centroid(r)[0] for r in group)
        if not min(a, b) < x < max(a, b):
            continue
        plane = mesh.section([0, 1, 0], [0, y.min() + t * np.ptp(y), 0])
        if not plane.is_closed:
            continue
        ref[t] = trunk.area * 100
    if not ref:
        raise ValueError("沒有可靠的掃描截面。")
    return ref


def tape(vertices, ratios):
    y = vertices[:, 1]
    return np.array(
        [100 * section(vertices, body().surface, y.min() + r * np.ptp(y))[0] for r in ratios]
    )


def pair(front, side, height):
    original = reconstruct(front, side, height)
    hint = suggested(front.profile, side.profile)
    status = "none"
    optional = original
    if hint is not None:
        try:
            optional = reconstruct(front, side, height, perspective=True)
        except ValueError:
            status = "alternative_failed"
        else:
            status = hint.direction if optional.perspective is not None else "unavailable"
    return status, original.fit.vertices, optional.fit.vertices


def evaluate_person(data, code):
    rgb, matte = captures(data, code)
    iou = [discrepancy(a, b)["iou"] for a, b in zip(matte, rgb, strict=True)]
    mesh = trimesh.load(io.BytesIO(data["template/template.obj"]), file_type="obj", process=False)
    height = 100 * np.ptp(mesh.vertices[:, 1])
    # Complete both real-view fits using the template height only.
    fitted = {
        k: [pair(group[0], side, height) for side in group[1:]]
        for k, group in (("photos", rgb), ("masks", matte))
    }
    # A separate synthetic control removes the camera, pose and clothing mismatch.
    v = mesh.vertices.copy()
    v[:, (0, 2)] -= np.mean(v[:, (0, 2)], axis=0)
    views = [
        from_mask(raster(project(v, 3.5, angle, 0.5), mesh.faces, 800)) for angle in (0, 90, -90)
    ]
    fitted["level_render"] = [pair(views[0], other, height) for other in views[1:]]
    ref = scan_sections(mesh)
    target = np.asarray(list(ref.values()))
    result = {"iou": iou, "sections": len(ref)}
    for k, samples in fitted.items():
        result[k] = {
            "status": [sample[0] for sample in samples],
            "error": [
                [
                    float(np.abs(tape(vertices, ref) - target).mean())
                    for vertices in (original, alternative)
                ]
                for _, original, alternative in samples
            ],
        }
    return result


def summary(rows):
    out = {
        **provenance(),
        "source": SOURCE,
        "matting": MATTING,
        "people": len(rows),
        "images": 3 * len(rows),
        "pairs": 2 * len(rows),
        "sections": sum(row["sections"] for row in rows),
        "ratios": RATIOS,
        "mask_iou": float(np.mean([row["iou"] for row in rows])),
    }
    for k in ("photos", "masks", "level_render"):
        per_person = np.array([row[k]["error"] for row in rows]).mean(axis=1)
        out[k] = {
            "status": dict(Counter(s for row in rows for s in row[k]["status"])),
            "original_mae_cm": float(per_person[:, 0].mean()),
            "optional_mae_cm": float(per_person[:, 1].mean()),
            "better": int(np.sum(per_person[:, 1] < per_person[:, 0] - 1e-9)),
            "worse": int(np.sum(per_person[:, 1] > per_person[:, 0] + 1e-9)),
        }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--download", action="store_true", help="從 MIT 讀取研究資料，最多約 3.5 GB"
    )
    args = parser.parse_args()
    with threadpool_limits(limits=1, user_api="blas"):
        rows = []
        for code in VIEWS:
            data = source_data(args.data, code, args.download)
            rows.append(evaluate_person(data, code))
            print(f"{len(rows)}/{len(VIEWS)}", flush=True)
        write(summary(rows), "studio", None)


if __name__ == "__main__":
    main()
