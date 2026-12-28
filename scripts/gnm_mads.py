"""檢查寬幅實拍去背。MADS 運動影格沒有身高與皮尺標註，只評估前景。"""

import argparse
import hashlib
import io
import json
import zipfile
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

import numpy as np
from PIL import Image
from tqdm import tqdm

from gnm_datasets import DATA
from gnm_landscape import SETTINGS, reframe
from gnm_paths import output_dir
from gnm_photos import MATTING, read_image, view_from_image

ID = "tapakah68/segmentation-full-body-mads-dataset"
SOURCE = "https://www.kaggle.com/datasets/" + ID
URL = "https://www.kaggle.com/api/v1/datasets/download/" + ID
LICENSE = "CC BY-ND 4.0"
SIZE = 497_709_618
SHA256 = "13e9705380f728262a31a0102a361a31c4184a3ee8d42b91d3ea304f6a8315ec"
ARCHIVE = "seg-v6.zip"
GROUPS = {"HipHop": 339, "Jazz": 270, "Kata": 190, "Sports": 98, "Taichi": 295}
SHAPE = (384, 512)
MODES = ("original", "reframed")
METRICS = ("iou_pct", "precision_pct", "recall_pct", "row_mae_px")
PROTOCOL = "MADS v6 manual masks, L >= 128, cleaned foreground, rejected counted empty. v1"


def check_archive(path):
    if path.stat().st_size == SIZE:
        with path.open("rb") as fp:
            if hashlib.file_digest(fp, "sha256").hexdigest() == SHA256:
                return
    raise ValueError("MADS 資料版本或摘要不符。")


def archive(directory, download=False):
    path = directory / ARCHIVE
    if path.exists():
        check_archive(path)
        return path
    if not download:
        raise FileNotFoundError("請使用 --download 下載指定版本的公開 MADS 影格與遮罩。")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with TemporaryDirectory(dir=directory) as tmp:
        partial = Path(tmp) / path.name
        request = Request(URL, headers={"User-Agent": "gnm-body-fit-research/1"})
        with urlopen(request, timeout=180) as res, partial.open("wb") as fp:
            if res.status != 200 or res.headers.get("Content-Length") not in (None, str(SIZE)):
                raise ValueError("MADS 下載大小不符。")
            while chunk := res.read(1 << 20):
                if fp.tell() + len(chunk) > SIZE:
                    raise ValueError("MADS 檔案超出固定大小。")
                fp.write(chunk)
        check_archive(partial)
        partial.replace(path)
    return path


def frames(path, limit=None):
    """Match identical basenames. Never extract arbitrary archive paths."""
    with zipfile.ZipFile(path) as z:

        def entries(folder):
            files = [
                f
                for f in z.infolist()
                if Path(f.filename).parent.name == folder and f.filename.endswith(".png")
            ]
            mapping = {Path(f.filename).stem: f for f in files}
            if len(files) != len(mapping) or any(f.file_size > 1 << 20 for f in files):
                raise ValueError("影格檔名或大小不符。")
            return mapping

        photos, masks = entries("images"), entries("masks")
        if photos.keys() != masks.keys() or Counter(k.split("_")[0] for k in photos) != GROUPS:
            raise ValueError("MADS 影格和遮罩無法配對。")
        for name in sorted(photos)[:limit]:
            yield name.split("_C", 1)[0], z.read(photos[name]), z.read(masks[name])


def metrics(result, reference):
    """A wrong or missing detection still counts. Count occupied pixels on each visible row."""
    if result.shape != reference.shape or not np.any(reference):
        raise ValueError("MADS 的前景需與非空白參考遮罩同尺寸。")
    tp = int((result & reference).sum())
    visible = reference.sum(axis=1)
    rows = visible > 0
    return (
        100 * tp / int((result | reference).sum()),
        100 * tp / max(1, int(result.sum())),
        100 * tp / int(reference.sum()),
        float(abs(result.sum(axis=1)[rows] - visible[rows]).mean()),
    )


def score(job):
    scene, rgb, target = job
    im = read_image(io.BytesIO(rgb))
    if im.size[::-1] != SHAPE:
        raise ValueError("非預期的 MADS 相片大小。")
    try:
        original = view_from_image(im)
    except ValueError:
        first = second = np.zeros(SHAPE, dtype=bool)
        status = "no_view"
    else:
        if original.source != "ppmattingv2":
            raise ValueError("MADS 彩照必須經過 PP-MattingV2。")
        option = reframe(im, original)
        status = option.reason
        first, second = original.mask, (option.view or original).mask
    # Never use the manual reference to pick a frame, an area or a version.
    with Image.open(io.BytesIO(target), formats=("PNG",)) as mask:
        reference = np.asarray(mask.convert("L")) >= 128
    return scene, status, np.asarray([metrics(m, reference) for m in (first, second)])


def describe(rows):
    if not rows:
        raise ValueError("缺少 MADS 影格。")
    scores = np.stack([r[2] for r in rows])
    scenes = defaultdict(list)
    for scene, _, values in rows:
        scenes[scene].append(values)
    delta = scores[:, 1, 0] - scores[:, 0, 0]

    def as_dict(means):
        return {
            mode: dict(zip(METRICS, values.tolist(), strict=True))
            for mode, values in zip(MODES, means, strict=True)
        }

    return {
        "frames": len(rows),
        "sequences": len(scenes),
        "status": dict(sorted(Counter(r[1] for r in rows).items())),
        "per_frame": as_dict(scores.mean(axis=0)),
        "per_sequence": as_dict(
            np.mean([np.mean(group, axis=0) for group in scenes.values()], axis=0)
        ),
        "iou_higher": int(np.sum(delta > 1e-9)),
        "iou_lower": int(np.sum(delta < -1e-9)),
        "iou_equal": int(np.sum(abs(delta) <= 1e-9)),
    }


def evaluate(path, workers, limit=None):
    with Pool(workers) as pool:
        jobs = pool.imap(score, frames(path, limit), chunksize=1)
        count = sum(GROUPS.values())
        data = list(tqdm(jobs, total=min(limit or count, count), mininterval=45))
    groups = defaultdict(list)
    for row in data:
        groups[row[0].split("_")[0]].append(row)
    return {
        "protocol": PROTOCOL,
        "source": SOURCE,
        "license": LICENSE,
        "archive_sha256": SHA256,
        "matting": MATTING,
        "settings": SETTINGS,
        "shape": list(SHAPE),
        "all": describe(data),
        "motions": {k: describe(group) for k, group in groups.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DATA / "mads")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    if args.workers < 1 or args.limit is not None and args.limit < 1:
        parser.error("--workers 與 --limit 必須為正數")
    path = archive(args.directory, args.download)
    summary = evaluate(path, args.workers, args.limit)
    root = output_dir("evaluation") / "photo"
    root.mkdir(exist_ok=True)
    dest = root / ("mads_smoke.json" if args.limit else "mads.json")
    with TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp) / dest.name
        staged.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        staged.replace(dest)
    print(summary["all"])
    print(dest)


if __name__ == "__main__":
    main()
