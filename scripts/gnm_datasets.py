"""研究評估用資料。只有明確執行 download 才會下載，與一般擬合分開。"""

import argparse
import csv
import io
import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

import urllib3
from PIL import Image
from tqdm import tqdm

BODYM = "https://amazon-bodym.s3.amazonaws.com"
UNIQUE = "https://huggingface.co/datasets/UniqueData/body-measurements-dataset/resolve/8f98980812690df6f4c2e4a73962530d0e19235c"
EXTRA = "https://huggingface.co/datasets/ud-biometrics/body-measurements-image-dataset/resolve/e48a45e6e45af8343f81a086bfdd4b2510541a40"
SPLITS = ("train", "testA", "testB", "unique", "extra")
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "gnm-body-fit"
DATA = CACHE / "research"
CIRC = ("chest", "waist", "hip")


@dataclass(frozen=True)
class Sample:
    subject: str
    front: Path
    side: Path
    height: float
    weight: float | None
    target: dict[str, float]


def _csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _id(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("資料識別碼無效")
    return value


def _number(value):
    # 例如 70.0_tbr 是待複查的標註，不當作 ground truth。
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


def samples(split, root=DATA):
    """只取輸入與量測標註，不從性別、檔名等推論體型。長度皆為 cm。"""
    if split not in SPLITS:
        raise ValueError(split)
    folder = root / split
    if split in ("unique", "extra"):
        for row in _csv(folder / "body.csv"):
            key = _id(row["front"].split("/")[1] if split == "unique" else row["set_id"])
            person = folder / key
            data = (
                json.loads((person / "measurements.json").read_text()) if split == "unique" else row
            )
            if not _number(data["age"]) >= 18:
                continue
            # 資料說明 PDF 第 5、6 頁。hips 是高臀，pelvis 才是臀部最寬處。
            target = {
                k: _number(data.get(f"{v}_circumference_cm"))
                for k, v in zip(
                    (*CIRC, "thigh", "neck", "calf", "bicep"),
                    ("chest", "waist", "pelvis", "thigh", "neck", "calf", "arm"),
                    strict=True,
                )
            }
            yield Sample(
                key,
                person / "front_img.jpg",
                person / "side_img.jpg",
                float(data["height"]),
                float(data["weight"]),
                target,
            )
        return
    meta = {r["subject_id"]: r for r in _csv(folder / "hwg_metadata.csv")}
    measurements = {
        r.pop("subject_id"): {k: float(v) for k, v in r.items()}
        for r in _csv(folder / "measurements.csv")
    }
    for row in _csv(folder / "subject_to_photo_map.csv"):
        subject = row["subject_id"]
        name = _id(row["photo_id"]) + ".png"
        person = meta[subject]
        yield Sample(
            subject,
            folder / "mask" / name,
            folder / "mask_left" / name,
            float(person["height_cm"]),
            float(person["weight_kg"]),
            measurements[subject],
        )


def download(split, root=DATA, workers=6):
    """Keep public research data out of the project and do not fetch selfies."""
    folder = root / split
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    http = urllib3.PoolManager(
        maxsize=workers,
        block=True,
        timeout=urllib3.Timeout(connect=15, read=60),
        retries=urllib3.Retry(
            total=5, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504)
        ),
    )

    def fetch(item):
        url, path = item
        if path.exists():
            return
        response = http.request("GET", url)
        if response.status != 200:
            raise RuntimeError(f"下載失敗 HTTP {response.status} {url}")
        body = response.data
        if path.suffix in (".png", ".jpg"):
            with Image.open(io.BytesIO(body)) as img:
                img.verify()
        elif path.suffix == ".json":
            json.loads(body)
        elif b"," not in body.splitlines()[0]:
            raise ValueError(f"不是有效的 CSV {url}")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as f:
            f.write(body)
        os.replace(f.name, path)

    def batch(items):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for _ in tqdm(pool.map(fetch, items), total=len(items), desc=split, mininterval=3):
                pass

    if split == "extra":
        fetch((f"{EXTRA}/Body%20Measurements%20Image%20Dataset.csv", folder / "body.csv"))
        batch(
            [
                (f"{EXTRA}/{s.subject}/{p.name}", p)
                for s in samples(split, root)
                for p in (s.front, s.side)
            ]
        )
    elif split == "unique":
        fetch((f"{UNIQUE}/body.csv", folder / "body.csv"))
        keys = [_id(row["front"].split("/")[1]) for row in _csv(folder / "body.csv")]
        batch(
            [
                (f"{UNIQUE}/files/{key}/measurements.json", folder / key / "measurements.json")
                for key in keys
            ]
        )
        batch(
            [
                (f"{UNIQUE}/files/{s.subject}/{p.name}", p)
                for s in samples(split, root)
                for p in (s.front, s.side)
            ]
        )
    else:
        for fn in ("hwg_metadata.csv", "subject_to_photo_map.csv", "measurements.csv"):
            fetch((f"{BODYM}/{split}/{fn}", folder / fn))
        batch(
            [
                (f"{BODYM}/{p.relative_to(root).as_posix()}", p)
                for s in samples(split, root)
                for p in (s.front, s.side)
            ]
        )
    http.clear()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="下載研究評估資料，請先閱讀各資料集授權。")
    parser.add_argument("splits", nargs="+", choices=SPLITS)
    parser.add_argument("--data", type=Path, default=DATA)
    args = parser.parse_args()
    print("BodyM — CC BY-NC 4.0；UniqueData — CC BY-NC-ND 4.0。僅用於非商業研究。")
    for name in args.splits:
        download(name, args.data)
        rows = list(samples(name, args.data))
        print(name, len(rows), "pairs /", len({r.subject for r in rows}), "subjects")
