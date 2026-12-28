"""比較 NOMO 既有 RGB 渲染圖與其二值遮罩。只評估去背誤差的傳遞。"""

import argparse
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
import zlib
from collections import defaultdict
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_datasets import CIRC, DATA
from gnm_nomo import DOI, RECORD
from gnm_paths import output_dir
from gnm_photos import BASELINE, FIXED, MATTING, read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH

# Avoid fetching the whole 4.13 GB. Cache the original PNG bytes privately.
# The central directory pins names, CRCs and byte ranges in the published ZIP.
FIRST, TOTAL = 4127989461, 4132714947
DIRECTORY_SHA = "b2b0bc6eaf2710ab3c9a73479942232389a9d4d1d97ef0407738105648d722a5"
CONDITIONS = ("silh", "clearBG", "blurryBG")
VIEWS = ("front", "side")
DEV, COUNT = 32, 160


def download_bytes(start, stop):
    req = Request(RECORD + "/rendered_rgb.zip", headers={"Range": f"bytes={start}-{stop - 1}"})
    with urlopen(req, timeout=120) as response:
        if (
            response.status != 206
            or response.headers.get("Content-Range") != f"bytes {start}-{stop - 1}/{TOTAL}"
        ):
            raise ValueError("此伺服器無法支援已知版本的部分下載。")
        block = response.read(stop - start + 1)
        if len(block) != stop - start:
            raise ValueError("NOMO 的回應長度異常。")
    return block


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        temp = Path(tmp) / "cache"
        temp.write_bytes(data)
        os.replace(temp, path)


def files(directory, download=False):
    index = directory / "central"
    if not index.exists():
        if not download:
            raise FileNotFoundError("請用 --download 下載 NOMO 渲染圖研究子集。")
        data = download_bytes(FIRST, TOTAL)
        if hashlib.sha256(data).hexdigest() != DIRECTORY_SHA:
            raise ValueError("NOMO RGB ZIP 版本不符。")
        atomic(index, data)
    central = index.read_bytes()
    if hashlib.sha256(central).hexdigest() != DIRECTORY_SHA:
        raise ValueError("NOMO RGB ZIP 目錄摘要錯誤。")
    groups = defaultdict(list)
    with zipfile.ZipFile(io.BytesIO(central)) as listing:
        for item in listing.infolist():
            match = re.fullmatch(
                r"rendered_rgb/(female|male)/(front|side)/(\w+)/([a-z]+_\d+)\.png", item.filename
            )
            if match and match[3] in CONDITIONS:
                groups[match[1], match[2], match[3]].append((match[4], item))
    result = []
    for subset in ("female", "male"):
        ids = [x[0] for x in groups[subset, "front", "silh"][:COUNT]]
        if len(set(ids)) != COUNT:
            raise ValueError("資料筆數不足。")
        for view in VIEWS:
            for mode in CONDITIONS:
                block = groups[subset, view, mode]
                if [x[0] for x in block[:COUNT]] != ids:
                    raise ValueError("不同背景的圖片順序不一致。")
                paths = [directory / mode / view / (key + ".png") for key in ids]
                missing = [k for k, p in enumerate(paths) if not p.is_file()]
                if missing:
                    if not download:
                        raise FileNotFoundError("缺少 NOMO 圖片，請用 --download 補齊。")
                    # Standard ZIP offsets refer to the complete archive. In the
                    # central-directory-only view, zipfile subtracts FIRST.
                    start = FIRST + block[min(missing)][1].header_offset
                    stop = FIRST + block[max(missing) + 1][1].header_offset
                    print(subset, view, mode, round((stop - start) / 1e6, 2), "MB", flush=True)
                    data = download_bytes(start, stop)
                    # A sparse temporary file lets zipfile handle decompression
                    # and CRC verification without materializing the whole ZIP.
                    with tempfile.TemporaryFile(dir=directory) as cache:
                        cache.seek(start)
                        cache.write(data)
                        cache.seek(FIRST)
                        cache.write(central)
                        with zipfile.ZipFile(cache) as source:
                            for k in missing:
                                atomic(paths[k], source.read(block[k][1].filename))
                for k, path in enumerate(paths):
                    entry = block[k][1]
                    if (
                        path.stat().st_size != entry.file_size
                        or zlib.crc32(path.read_bytes()) != entry.CRC
                    ):
                        raise ValueError("NOMO PNG 快取有損壞。")
        result.extend((key, k < DEV) for k, key in enumerate(ids))
    return result


def paths(directory, key, mode):
    return [directory / mode / view / (key + ".png") for view in VIEWS]


def discrepancy(reference, photo):
    """Compare masks on their original image grid, before fitting either view."""
    if reference.mask.shape != photo.mask.shape:
        raise ValueError("配對影像解析度不一致。")
    a, b = reference.profile, photo.profile
    first, second = reference.mask, photo.mask
    h = a.height_px
    top = (b.top - a.top) / h
    bottom = (b.top + b.height_px - a.top - h) / h
    # Use the same torso rows in both images. Measure foreground on each
    # scanline, including arms. This is a segmentation metric only.
    rows = np.arange(a.top + round(0.25 * h), a.top + round(0.53 * h))
    delta = (second[rows].sum(1) - first[rows].sum(1)) / h
    return {
        "iou": float((first & second).sum() / (first | second).sum()),
        "height_abs_pct": 100 * abs(b.height_px / h - 1),
        "top_abs_pct": 100 * abs(top),
        "bottom_abs_pct": 100 * abs(bottom),
        "torso_width_abs_pct": float(100 * np.mean(abs(delta))),
    }


def _case(job):
    directory, key, config = job
    result = {}
    try:
        ref = [read_view(p, mode="mask") for p in paths(directory, key, "silh")]
        expected = reconstruct(*ref, 170.0).fit.measurements
    except ValueError:
        return {"invalid_reference": True}
    for condition in CONDITIONS[1:]:
        try:
            photos = [
                read_view(p, mode="photo", matting=config) for p in paths(directory, key, condition)
            ]
            result[condition] = {
                "segmentation": [discrepancy(a, b) for a, b in zip(ref, photos, strict=True)]
            }
            measured = reconstruct(*photos, 170.0).fit.measurements
            result[condition]["cm"] = [100 * (measured[k] - expected[k]) for k in CIRC]
        except ValueError:
            continue
    return result


def summarize(cases):
    from gnm_benchmark import stats

    summary = {
        "total": len(cases),
        "invalid_reference": sum("invalid_reference" in c for c in cases),
    }
    for key in CONDITIONS[1:]:
        detected = [c[key] for c in cases if key in c]
        changes = np.array([r["cm"] for r in detected if "cm" in r])
        report = summary[key] = {"segmented": len(detected), "success": len(changes)}
        for i, name in enumerate(VIEWS):
            metrics = [c["segmentation"][i] for c in detected]
            if metrics:
                report[name] = {k: float(np.mean([r[k] for r in metrics])) for k in metrics[0]}
        if len(changes):
            ids = np.arange(len(changes))
            report["incremental_mae_cm"] = float(abs(changes).mean())
            report["measurements"] = {
                k: stats(col, ids) for k, col in zip(CIRC, changes.T, strict=True)
            }
    return summary


def main():
    from multiprocessing import Pool

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--download", action="store_true", help="按需下載選定的 320 組研究資料。")
    p.add_argument("--development", action="store_true", help="僅用前 64 組做開發檢查。")
    methods = p.add_mutually_exclusive_group()
    methods.add_argument(
        "--fixed", action="store_true", help="對照 960 px、固定門檻 0.35、引導濾波。"
    )
    methods.add_argument(
        "--baseline", action="store_true", help="對照 768 px、0.5 門檻、無引導濾波。"
    )
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--limit", type=int, help="小樣本測試，另存為 smoke。")
    args = p.parse_args()
    if args.workers <= 0 or (args.limit is not None and args.limit < 1):
        p.error("--workers 與 --limit 須大於 0")
    config = BASELINE if args.baseline else FIXED if args.fixed else MATTING
    root = args.data / "nomo" / "rgb"
    records = files(root, args.download)
    ids = [key for key, dev in records if dev == args.development][: args.limit]
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        cases = list(
            tqdm(
                pool.imap(_case, [(root, key, config) for key in ids]),
                total=len(ids),
                desc="NOMO RGB",
                mininterval=10,
            )
        )
    report = summarize(cases)
    report.update(
        source=DOI,
        input="pre-rendered images vs supplied masks, no tape labels",
        normalized_height_cm=170,
        weight=None,
        matting=config,
        model_sha256=hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
    )
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    suffix = "_dev" if args.development else ""
    suffix += "_baseline" if args.baseline else "_fixed" if args.fixed else ""
    suffix += "_smoke" if args.limit else ""
    dest = out / f"rendered{suffix}.json"
    dest.write_text(json.dumps(report, allow_nan=False, ensure_ascii=False, indent=2) + "\n")
    print(dest)
    for condition in CONDITIONS[1:]:
        print(condition, report[condition]["success"], report[condition].get("incremental_mae_cm"))


if __name__ == "__main__":
    main()
