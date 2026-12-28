"""NHR 運動實拍。用作者提供的前景比對自動去背，檢查未完整入鏡的提示。

Wu, Wang, Hu and Yu, Multi-View Neural Human Rendering, CVPR 2020.
Official dataset: https://wuminye.github.io/NHR/datasets.html, CC BY-NC-SA 4.0.
Read only frame 0 from sport_1, sport_2, sport_3. No subject images in the report.
"""

import argparse
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from urllib.request import Request, urlopen

import numpy as np
from PIL import Image
from tqdm import tqdm

from gnm_datasets import DATA
from gnm_paths import output_dir
from gnm_photos import BASELINE, MATTING, from_mask, read_image, segment

SOURCE = "https://wuminye.github.io/NHR/datasets.html"
LICENSE = "https://creativecommons.org/licenses/by-nc-sa/4.0/"
N_CAMERAS = 56
TAIL = 1_200_000
# Public Google Drive IDs, full archive size, prefix size, SHA-256 of prefix + suffix.
# The small index at the end is needed to read a single frame of the solid archive.
ARCHIVES = {
    "sport_1": (
        "1BnqbXXzswcDh_3VzkYz1PW6LMWVf_HNv",
        2617865135,
        14668167,
        "d362dc9ded64c338cfa73add2d4367981f107a7a80dda99e985918d40af7c48e",
    ),
    "sport_2": (
        "1MkckRKXKtYbmg60lwKCBG3oqLqFqDJay",
        2946031287,
        14762514,
        "e5ed052a0339a2df97104a6d5e6603651dd39b2c020fc30890530fb0a3800d7e",
    ),
    "sport_3": (
        "1geWcvWJGMlbCOtYHq1lAHI7RfAjFQ4_6",
        2847887360,
        14755660,
        "4e2bcd22d35ded9fe34e044fea97fc1c4462d7db3a5e6ac0be1d709c48e89db9",
    ),
}


def get_chunks(folder, name, download=False):
    uid, size, prefix, sha = ARCHIVES[name]
    path = folder / f"{name}_first.bin"

    def verify(item):
        if (
            item.stat().st_size != prefix + TAIL
            or hashlib.sha256(item.read_bytes()).hexdigest() != sha
        ):
            raise ValueError(f"{name} 首幀資料摘要或大小不符。")

    if path.exists():
        verify(path)
    else:
        if not download:
            raise FileNotFoundError("缺少 NHR 首幀，請先執行 --download。")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        url = f"https://drive.usercontent.google.com/download?id={uid}&export=download&confirm=t"
        with TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / path.name
            with staged.open("wb") as out:
                for start, count in ((0, prefix), (size - TAIL, TAIL)):
                    interval = f"{start}-{start + count - 1}"
                    request = Request(url, headers={"Range": "bytes=" + interval})
                    with urlopen(request, timeout=100) as response:
                        if (
                            response.status != 206
                            or response.headers.get("Content-Range") != f"bytes {interval}/{size}"
                        ):
                            raise ValueError("NHR 公開檔案版本或範圍不符。")
                        data = response.read(count + 1)
                        if len(data) != count:
                            raise ValueError("NHR 回傳長度有誤。")
                        out.write(data)
            verify(staged)
            staged.replace(path)
    return path


def first_frame(path, name):
    try:
        import libarchive
    except (ImportError, OSError) as exc:
        raise RuntimeError("NHR 需要 libarchive 與 uv sync --locked --extra research。") from exc
    _, size, prefix, sha = ARCHIVES[name]
    data = path.read_bytes()
    if len(data) != prefix + TAIL or hashlib.sha256(data).hexdigest() != sha:
        raise ValueError("NHR 資料摘要不符。")
    # Recreate the byte positions for libarchive in an anonymous sparse file.
    # No paths from the archive are ever used as filesystem paths.
    names = [(f"img/0/img_{i:04d}.jpg", f"img/0/mask/img_{i:04d}.jpg") for i in range(N_CAMERAS)]
    wanted = {key for pair in names for key in pair}
    members = {}
    with TemporaryFile(dir=path.parent) as sparse:
        sparse.write(data[:prefix])
        sparse.seek(size - TAIL)
        sparse.write(data[prefix:])
        sparse.seek(0)
        with libarchive.fd_reader(sparse.fileno()) as reader:
            for item in reader:
                if item.isfile and item.pathname in wanted:
                    if not 0 < item.size <= 1 << 20 or item.pathname in members:
                        raise ValueError("NHR 首幀有非預期項目。")
                    members[item.pathname] = b"".join(item.get_blocks())
                    if members.keys() == wanted:
                        break
    if members.keys() != wanted:
        raise ValueError("缺少 NHR 影像或前景。")
    return [(members[rgb], members[mask]) for rgb, mask in names]


def score_frame(raw, target, *, baseline=False):
    """Evaluate *all* outputs before component cleanup, including rejected views."""
    photo = read_image(io.BytesIO(raw))
    alpha, source = segment(photo, baseline=baseline)
    if source != "ppmattingv2":
        raise ValueError("輸入必須是實拍 RGB。")
    predicted = np.asarray(alpha) >= 128
    try:
        flags = from_mask(predicted, source).profile.flags
        status = (
            "boundary_warning"
            if {"cropped", "edges"}.intersection(flags)
            else "no_boundary_warning"
        )
    except ValueError:
        status = "rejected"

    with Image.open(io.BytesIO(target), formats=["JPEG"]) as mask:
        if mask.size != photo.size:
            raise ValueError("照片和參考前景解析度不符。")
        reference = np.asarray(mask.convert("L")) >= 128
    if not np.any(reference):
        raise ValueError("NHR 前景為空。")
    contact = reference[[0, -1], :].any() or reference[:, [0, -1]].any()
    intersection = int(np.count_nonzero(reference & predicted))
    union = int(np.count_nonzero(reference | predicted))
    return {
        "iou": intersection / union,
        "foreground_recall": intersection / int(reference.sum()),
        "border_contact": bool(contact),
        "status": status,
    }


def summarize(rows):
    if not rows:
        raise ValueError("缺少影像。")
    iou = [row["iou"] for row in rows]
    border = [row["status"] for row in rows if row["border_contact"]]
    return {
        "images": len(rows),
        "mean_iou": float(np.mean(iou)),
        "p10_iou": float(np.quantile(iou, 0.1)),
        "mean_foreground_recall": float(np.mean([row["foreground_recall"] for row in rows])),
        "border_contact": len(border),
        "rejected": border.count("rejected"),
        "boundary_warning": border.count("boundary_warning"),
        "no_boundary_warning": border.count("no_boundary_warning"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--download", action="store_true", help="僅供研究，下載約 48 MB。")
    args = parser.parse_args()
    frames = {
        name: first_frame(get_chunks(args.data / "nhr", name, args.download), name)
        for name in ARCHIVES
    }
    result = {
        "source": SOURCE,
        "license": LICENSE,
        "protocol": "NHR sport_1/2/3 frame 0, all cameras, reference JPEG threshold 128, image-weighted. No girth labels.",
    }
    for mode, config in (("baseline", BASELINE), ("current", MATTING)):
        all_rows = []
        per_sequence = {}
        for name, views in frames.items():
            scores = [
                score_frame(rgb, ref, baseline=mode == "baseline")
                for rgb, ref in tqdm(views, desc=f"{mode} {name}", mininterval=20)
            ]
            per_sequence[name] = summarize(scores)
            all_rows.extend(scores)
        result[mode] = {"matting": config, "all": summarize(all_rows), "sequences": per_sequence}
        print(mode, result[mode]["all"], flush=True)
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / "nhr.json"
    with TemporaryDirectory(dir=folder) as tmp:
        path = Path(tmp) / dest.name
        path.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
        path.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
