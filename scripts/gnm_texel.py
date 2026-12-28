"""以 Texel 真人深度相機的二值前景驗證。推論只使用正、側面剪影和紀錄身高。"""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import numpy as np
from PIL import Image, ImageFilter
from threadpoolctl import threadpool_limits

from gnm_benchmark import _infer, summarize
from gnm_datasets import DATA, Sample
from gnm_paths import output_dir
from gnm_predict import MODEL_PATH

SOURCE = "https://github.com/m-krivov/Texel-BodyScan-Dataset"
METADATA = (
    "https://cloud-api.yandex.net/v1/disk/public/resources?"
    "public_key=https%3A%2F%2Fdisk.yandex.ru%2Fd%2F5R57d5509rP7jQ"
)
FILENAME = "Texel-BodyScan-Part1.7z"
SIZE = 140327895
SHA256 = "5f1e43f9ff68031c316751dc849c75a15f8d66e0b450502d689d2bca2a303c36"

# Fixed before scoring. Pair 1: first frame and a profile during the first
# half turn. Pair 2: last frame and an opposite profile during the second
# half. The approximate side views were labelled by sight on binary masks.
# Timestamps are the original numeric filenames. Neither sex nor subject
# identifiers are passed to the fitter.
FRAMES = {
    "Man0": (392528928, 395162250, 403162261, 400228928),
    "Man1": (676163520, 681630186, 696763520, 693096853),
    "Man2": (2025999370, 2030499370, 2041599370, 2038799370),
    "Man3": (2455432074, 2460132074, 2468365408, 2466298741),
    "Man4": (3348930816, 3352797482, 3365097482, 3359464149),
    "Woman0": (143896224, 146496224, 156396224, 152829557),
    "Woman1": (3731996853, 3737663520, 3751330186, 3747730186),
    "Woman2": (1920096853, 1923230186, 1933930186, 1929863520),
    "Woman3": (4103830816, 4107464149, 4116597482, 4114130816),
    "Woman4": (64964778, 69064778, 80598112, 76764778),
}
# The reference scanner is Portal MX. No Free Fusion measurements are used.
MEASURES = {
    "height": "m12",
    "chest": "m5",
    "waist": "m16",
    "hip": "m10",
    "natural_waist": "m102",
    "thigh": "m13",
    "bicep": "m15",
    "calf": "m21",
    "neck": "m87",
    "wrist": "m17",
}


def verify(path, size=SIZE, sha256=SHA256):
    with path.open("rb") as f:
        if path.stat().st_size != size or hashlib.file_digest(f, "sha256").hexdigest() != sha256:
            raise ValueError("Texel 版本或檔案摘要不符。")


def get_archive(
    folder, download, *, filename=FILENAME, metadata=METADATA, size=SIZE, sha256=SHA256
):
    path = folder / filename
    if path.exists():
        verify(path, size, sha256)
        return path
    if not download:
        raise FileNotFoundError("缺少 Texel 壓縮檔，請使用 --download。")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with urlopen(metadata, timeout=30) as response:
        entry = json.load(response)
    if entry["sha256"] != sha256 or not entry["file"].startswith("https://"):
        raise ValueError("Texel 版本或下載位置有誤。")
    with TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / filename
        with urlopen(entry["file"], timeout=180) as src, staged.open("wb") as dest:
            while chunk := src.read(1 << 20):
                if dest.tell() + len(chunk) > size:
                    raise ValueError("Texel 回傳檔案過大。")
                dest.write(chunk)
        verify(staged, size, sha256)
        staged.chmod(0o600)
        staged.replace(path)
    return path


def selected_files(archive, *, scan_reference=False):
    """Read only requested study members into memory, without extracting to disk."""
    try:
        import libarchive
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            "Texel 驗證需要 libarchive 與 uv sync --locked --extra research。"
        ) from exc
    wanted = set()
    for subject, times in FRAMES.items():
        prefix = f"Part1/{subject}/"
        wanted.update(
            prefix + name
            for name in ("params.json", "person.scan.xml", "portal_mx/measurements.csv")
        )
        wanted.update(f"{prefix}frames/{t}.png" for t in times)
        if scan_reference:
            wanted.add(prefix + "portal_mx/scan.ply")
    payload = {}
    with libarchive.file_reader(str(archive)) as entries:
        for item in entries:
            if item.pathname in wanted and item.isfile:
                payload[item.pathname] = b"".join(item.get_blocks())
    if payload.keys() != wanted:
        raise ValueError("Texel 影格或標註不完整。")
    return payload


def binary_foreground(frame, intrinsics):
    """Discard all ranges. Correct non-square sensor sampling using fx and fy."""
    with Image.open(io.BytesIO(frame)) as image:
        mask = np.asarray(image) > 0
    height, width = mask.shape
    w = round(width * intrinsics["fy"] / intrinsics["fx"])
    binary = Image.fromarray(mask.astype(np.uint8) * 255)
    # Suppress isolated sensor noise on the floor and seal tiny pinholes.
    clean = binary.filter(ImageFilter.MedianFilter(3)).resize(
        (w, height), Image.Resampling.BILINEAR
    )
    out = io.BytesIO()
    Image.fromarray(np.asarray(clean) >= 128).save(out, format="PNG")
    out.seek(0)
    return out


def references(payload):
    rows = csv.reader(io.StringIO(payload.decode("utf-8-sig")))
    next(rows)
    values = {row[0]: float(row[-1]) for row in rows if row and row[0] in MEASURES.values()}
    measured = {key: values[code] for key, code in MEASURES.items()}
    if not all(np.isfinite(x) and x > 0 for x in measured.values()):
        raise ValueError("Texel 標註無效。")
    return measured.pop("height"), measured


def paired_frames(payload):
    """The label study and the 3D study must use the same captures."""
    for subject, times in FRAMES.items():
        prefix = f"Part1/{subject}/"
        consent = payload[prefix + "person.scan.xml"]
        if (
            b"<group>adult</group>" not in consent
            or b"<make_depth_maps_publicly_available>yes<" not in consent
        ):
            raise ValueError("這批資料僅接受同意公開深度影像的成人樣本。")
        lens = json.loads(payload[prefix + "params.json"])["params"]["intrinsics"]
        height, ref = references(payload[prefix + "portal_mx/measurements.csv"])
        for front, side in (times[:2], times[2:]):
            files = [f"{prefix}frames/{t}.png" for t in (front, side)]
            a, b = [binary_foreground(payload[path], lens) for path in files]
            row = Sample(subject, Path(files[0]), Path(files[1]), height, None, ref)
            yield row, a, b


def evaluate(payload, geometry=False):
    rows, results = [], []
    for row, a, b in paired_frames(payload):
        results.append(_infer((a, b, row.height, None, geometry)))
        rows.append(row)
    result = summarize(rows, results, modes=("height",))
    result.update(
        source=SOURCE,
        archive_sha256=SHA256,
        scanner="Portal MX",
        labels=MEASURES,
        input="binary foreground from Free Fusion frames",
        weight=None,
        unit="cm",
        subject_weighted=True,
        model_sha256=None if geometry else hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--download", action="store_true", help="僅供研究。下載 Texel Part1，約 140 MB。"
    )
    parser.add_argument("--geometry-only", action="store_true")
    args = parser.parse_args()
    payload = selected_files(get_archive(args.data / "texel", args.download))
    with threadpool_limits(limits=1, user_api="blas"):
        report = evaluate(payload, args.geometry_only)
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    dest = out / ("texel_geometry.json" if args.geometry_only else "texel.json")
    dest.write_text(json.dumps(report, allow_nan=False, ensure_ascii=False, indent=2) + "\n")
    print(dest, report["success"], "/", report["pairs"], report["failures"])
    if report["success"]:
        print(report["height"]["primary"])


if __name__ == "__main__":
    main()
