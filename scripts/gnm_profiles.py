"""身高體重相同的 BodyM Test-B 公開雙人案例，輸入和展示檔案均限白名單。"""

import argparse
import base64
import csv
import hashlib
import io
import json
import struct
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image
from threadpoolctl import threadpool_limits

from gnm_datasets import CIRC, DATA
from gnm_export import WEB, glb, mesh_object, paths_json
from gnm_observations import warnings
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct

# BodyM Test-B, Amazon Science, CC BY-NC 4.0. Never read user photos for this page.
TABLES = {
    "subject_to_photo_map": "03f0eeaf626c50c7f942ac2b418d2f9e77bd5c8fb6b09eba88ae3e4ae1ea7680",
    "hwg_metadata": "737c148f202cffa81d0cbf5f8d07470f9e7673e1b588b309cb9e261aad6c7637",
    "measurements": "8e5c8e50680dd959c8691e829b1f4cd42fea18a8d9bd681cda41f91c7ab4816e",
}
PHOTOS = {
    "5b98d56c7f8a01459589c72ad460988e": (
        "1273641b873906d82175efade727ec9dbf1294415d03eeb25b120cfb67626bd2",
        "718aab00224b2558b922da8702ae8bcf9cd2b2f308ca4f097c4f3fd63572bbb7",
    ),
    "ee93430819a0759cef31133a450c307e": (
        "8152e937d2c348986957ab4bedebb8193683d43a341d879a9bf0eaf14d14303e",
        "f8fdf111cf8f1b5b71192669c76d57dbd8f172b56a1ac0166ac0db4b0014f9a6",
    ),
    "0bf476220d1f87e000a07885a76d414d": (
        "dee7d449c0d080f3a10c58e40ffbdf31ad80f504bf6e28ee44ca020df4bea854",
        "afc8707646d5122fec5c6cd8c3eb249b5675245f77bd6774299f34399cebcd3e",
    ),
    "e74bad4db08f77a52450379adb09d674": (
        "9f586d1d8e1ff1f2e8ac7230f1c48eece774174617c9ee47004e716be4b9b694",
        "662a98ae71dbaa442691fa10165498144f722f792ff5849ffefd39718c0b2220",
    ),
    "94649d89b8442426612316e21f340d65": (
        "932705235d4957b806ad33938ceba2eac7b906242f038c45f2f8a8cf31877578",
        "cfd1db5a69d62cecc55b86462ebf84149c778c876b6b0b9b8c3d784d5500bbf1",
    ),
    "a3eb74ce49c6c4a187283855b4d33032": (
        "9365350256c082e36b7305e54a591d43fc18b9c265e37ba72c3ec3a37a985228",
        "7c30e4304a9f8e9cdce81e3892ad4702fcc06d304538aa5737f5bb90c8d0d644",
    ),
}


def verified(path, expected):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("BodyM 公開案例的來源檔不符。")
    return raw


def table(folder, name):
    return csv.DictReader(
        io.StringIO(verified(folder / (name + ".csv"), TABLES[name]).decode("utf-8-sig"))
    )


def select(metadata, order):
    """Exact numeric matches. Choose the first capture per ID without reading scan values."""
    values = {r["subject_id"]: (float(r["height_cm"]), float(r["weight_kg"])) for r in metadata}
    first = {}
    for row in order:
        first.setdefault(row["subject_id"], row["photo_id"])
    by_value = defaultdict(list)
    for person, photo in first.items():
        by_value[values[person]].append((person, photo))
    return [(h, w, duo) for (h, w), items in by_value.items() for duo in combinations(items, 2)]


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def split_glb(raw):
    """Store the identical face index buffer once. Reassemble the exact GLB before viewing."""
    if raw[:4] != b"glTF" or struct.unpack_from("<I", raw, 8)[0] != len(raw):
        raise ValueError("公開案例的 GLB 不完整。")
    n = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20 : 20 + n])
    primitive = doc["meshes"][0]["primitives"][0]
    index = doc["accessors"][primitive["indices"]]
    view = doc["bufferViews"][index["bufferView"]]
    start = 28 + n + view.get("byteOffset", 0)
    end = start + view["byteLength"]
    if not (0 < start < end <= len(raw) and index["count"] == 74000 * 3):
        raise ValueError("公開案例 GLB 的三角面索引格式不符。")
    return raw[:start], raw[start:end], raw[end:]


def silhouette(mask):
    stream = io.BytesIO()
    image = Image.fromarray(mask.astype(np.uint8) * 255)
    image = image.crop(image.getbbox())
    image.thumbnail((600, 720), Image.Resampling.LANCZOS)
    image.save(stream, "PNG")
    return encode(stream.getvalue())


def build_case(folder, photo, h, w):
    views = [
        read_view(io.BytesIO(verified(folder / name / (photo + ".png"), digest)), "mask")
        for name, digest in zip(("mask", "mask_left"), PHOTOS[photo], strict=True)
    ]
    result = reconstruct(*views, h, w)
    fit = result.fit
    raw = glb(mesh_object(fit.vertices))
    head, index, tail = split_glb(raw)
    return index, {
        "photo": photo,
        "masks": [silhouette(v.mask) for v in views],
        "head": encode(head),
        "tail": encode(tail),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "paths": paths_json({k: fit.tapes[k] for k in CIRC}),
        "cm": {k: round(100 * fit.measurements[k], 4) for k in CIRC},
        "warnings": warnings(fit.flags),
        "model": result.calibration_sha256,
    }


def collect(folder):
    matches = select(table(folder, "hwg_metadata"), table(folder, "subject_to_photo_map"))
    selected = [photo for _, _, duo in matches for _, photo in duo]
    if len(matches) != 3 or selected != list(PHOTOS):
        raise ValueError("這不是指定的三組公開案例。")
    groups = []
    topology = None
    with threadpool_limits(limits=1, user_api="blas"):
        for h, w, duo in matches:
            entries = []
            for _, photo in duo:
                index, entry = build_case(folder, photo, h, w)
                if topology is not None and index != topology:
                    raise ValueError("公開示範的面索引不一致。")
                topology = index
                entries.append(entry)
            groups.append({"height": h, "weight": w, "people": entries})

    # Only now read the references to score the six original fits.
    labels = {r["subject_id"]: r for r in table(folder, "measurements")}
    for group, (_, _, duo) in zip(groups, matches, strict=True):
        for item, (person, _) in zip(group["people"], duo, strict=True):
            item["scan"] = {k: float(labels[person][k]) for k in CIRC}
    return {"topology": encode(topology), "groups": groups}


def render(data):
    template = (WEB / "profiles.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return (
        template.replace("/*VIEWER*/", (WEB / "static/viewer.js").read_text(encoding="utf-8"))
        .replace("/*CASES*/", payload)
        .encode("utf-8")
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    args = parser.parse_args()
    html = render(collect(args.data / "testB"))
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / "profiles.html"
    with TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / dest.name
        staged.write_bytes(html)
        staged.replace(dest)
    print(dest, hashlib.sha256(html).hexdigest())


if __name__ == "__main__":
    main()
