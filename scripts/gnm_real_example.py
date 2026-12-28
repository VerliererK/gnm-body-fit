"""建立可在工作台重新去背的 COMFI 真人雙照。限指定公開案例。"""

import argparse
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from gnm_comfi import EXAMPLE, MEASURES, PARTS, references
from gnm_comfi_data import SOURCE, VIEWS, decode_frame, inputs, manifest, prepare
from gnm_datasets import CIRC, DATA
from gnm_paths import EXAMPLES, output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct

DIRECTORY = EXAMPLES / "comfi"
BOXES = ((704, 143, 754, 197), (792, 169, 841, 222))
PUBLIC = {
    "front.png": "3c74fbf78e3be873d618bb0e7949fd32b2a4c498b8df35e4b7839ecb66dfacef",
    "side.png": "8fd7f1776e25962902bd8cb4f594115057d29fd9c03cb264b35f00e8370462e1",
    "sample.json": "a417a0943553c5cb590293b912788e2cc63f083076672dcc22dcc6d38104658f",
    "reference.json": "9f5286c0765328117e717ba60af306afb3a081f9820cff1f7c35a7a0f19c7c86",
}


def public_bytes(folder, name):
    if name not in PUBLIC:
        raise ValueError("僅支援指定的 COMFI 實拍示範。")
    data = (folder / name).read_bytes()
    canonical = data if name.endswith(".png") else data.replace(b"\r\n", b"\n")
    if hashlib.sha256(canonical).hexdigest() != PUBLIC[name]:
        raise ValueError("COMFI 示範內容與公開版本不同。")
    return data


def redact(blob, box):
    """Additional face blur on a fixed frame. Retain all pixels outside the feathered region."""
    with Image.open(io.BytesIO(blob)) as src:
        if src.size != (1280, 720):
            raise ValueError("COMFI 固定影格尺寸不符。")
        im = src.convert("RGB")
    im.info.clear()
    region = im.crop(box)
    alpha = Image.new("L", region.size, 0)
    ImageDraw.Draw(alpha).ellipse((1, 1, region.width - 2, region.height - 2), fill=255)
    im.paste(
        region.filter(ImageFilter.GaussianBlur(11)), box, alpha.filter(ImageFilter.GaussianBlur(1))
    )
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def encode(data):
    return (json.dumps(data, indent=2, allow_nan=False) + "\n").encode()


def compare_masks(original, edited):
    overlap = np.count_nonzero(original.mask & edited.mask)
    union = np.count_nonzero(original.mask | edited.mask)
    return original.profile.height_px, edited.profile.height_px, overlap / union


def compare_fits(pairs, height, weight):
    """Paired effect of extra privacy blur. No ground-truth girths in this study."""
    a, b = (reconstruct(*pair, height, weight).fit.measurements for pair in pairs)
    return np.array([100.0 * (b[k] - a[k]) for k in CIRC])


def files(folder, download=False, *, verify=False):
    plan = manifest()
    spec = plan["cases"][EXAMPLE]
    plan["cases"] = {EXAMPLE: spec}
    prepare(folder, plan, download)
    height, weight = inputs(folder, EXAMPLE)
    images = {}
    original, edited = [], []
    for key, box in zip(VIEWS, BOXES, strict=True):
        raw = decode_frame(folder / EXAMPLE / key, spec[key]["frame"])
        name = Path(key).stem + ".png"
        images[name] = redact(raw, box)
        if verify:
            original.append(read_view(io.BytesIO(raw)))
            edited.append(read_view(io.BytesIO(images[name])))
            before, after, iou = compare_masks(original[-1], edited[-1])
            print(f"{name} 身高 {before} → {after} px，前景 IoU {iou:.3%}")
    if verify:
        for label, mass in (("僅身高", None), ("加體重", weight)):
            delta = compare_fits((original, edited), height, mass)
            print(
                label,
                "模糊後減去原圖，胸、參考腰、臀差值（cm）",
                "、".join(f"{x:+.4f}" for x in delta),
            )
    images["sample.json"] = encode(
        {
            "source": SOURCE,
            "credit": "COMFI, Chalabi et al. (2025)",
            "license": "https://creativecommons.org/licenses/by/4.0/",
            "changes": "Two full-size frames from camera 2. Additional Gaussian blur over face, lossless PNG.",
            "subject": EXAMPLE,
            "static_frame": spec["front.mp4"]["frame"],
            "walking_frame": spec["side.mp4"]["frame"],
            "height_cm": height,
            "weight_kg": weight,
        }
    )
    prepare(folder, plan, download, references=True)
    primary = references(folder / EXAMPLE)[0][0]
    images["reference.json"] = encode(
        {
            "source": SOURCE,
            "subject": EXAMPLE,
            "measure": "Vicon Static joint-center distances, cm, subject left, frame median.",
            "reference_cm": {key: round(float(primary[MEASURES.index(key)]), 4) for key in PARTS},
        }
    )
    return images


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--download", action="store_true", help="只取選定案例的片段和量測。")
    p.add_argument("--verify", action="store_true", help="核對局部模糊前後的剪影、站高與三圍變化。")
    args = p.parse_args()
    bundle = files(args.data / "comfi", args.download, verify=args.verify)
    folder = output_dir("samples") / "comfi"
    with TemporaryDirectory(dir=folder.parent) as temp:
        for name, blob in bundle.items():
            (Path(temp) / name).write_bytes(blob)
            public_bytes(Path(temp), name)
        folder.mkdir(exist_ok=True)
        for name in PUBLIC:
            (Path(temp) / name).replace(folder / name)
    print(folder)


if __name__ == "__main__":
    main()
