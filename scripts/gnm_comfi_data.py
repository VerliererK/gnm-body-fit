"""COMFI 固定影格及量測資料，只存取 18 人實驗所需的 ZIP 片段。

K. Chalabi et al., COMFI (2025), https://doi.org/10.5281/zenodo.17223909,
CC BY 4.0. The manifest pins camera 2, one Static frame at the midpoint
and one near-profile CircularWalking frame per participant. Select frames
before fitting. Never choose among them using reference joint lengths.
"""

import hashlib
import json
import re
import struct
import subprocess
import time
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from http.client import IncompleteRead
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from gnm_pipeline import validate_inputs

SOURCE = "https://doi.org/10.5281/zenodo.17223909"
MANIFEST = Path(__file__).with_name("comfi_manifest.json")
MANIFEST_SHA256 = "207f69ad705c48043f2d1c5ecebfebc0b4a89a459863480a40426d632b1f3f03"
META_SIZE = 73474
MAX_BYTES = 120_000_000
VIEWS = {"front.mp4": "Static", "side.mp4": "CircularWalking"}
TRACKS = {"reference.csv": "joint_center_positions.csv", "markers.csv": "markers_trajectories.csv"}


def manifest():
    raw = MANIFEST.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA256:
        raise ValueError("COMFI 來源或選用影格與固定的實驗不符。")
    return json.loads(raw)


def _remote(archive, size, start, end):
    """Read a fixed half-open byte range. Never fall back to entire video ZIPs."""
    if not (0 <= start < end <= size and end - start <= MAX_BYTES):
        raise ValueError("COMFI 下載範圍無效。")
    url = f"https://zenodo.org/records/17223909/files/{archive}.zip"
    api = f"https://zenodo.org/api/records/17223909/files/{archive}.zip/content"
    span = f"bytes={start}-{end - 1}"
    partial = end - start != size
    headers = {"Range": span} if partial else {}
    for attempt, src in enumerate((url + "?download=1", api, url)):
        try:
            with urlopen(Request(src, headers=headers), timeout=180) as res:
                if partial and (
                    res.status != 206
                    or res.headers.get("Content-Range") != f"bytes {start}-{end - 1}/{size}"
                ):
                    raise ValueError("COMFI 檔案版本或遠端範圍不符。")
                data = res.read(end - start + 1)
                if len(data) != end - start:
                    raise ValueError("COMFI 回傳大小不符。")
                return data
        except (OSError, ValueError, IncompleteRead):
            if attempt == 2:
                raise
            time.sleep(2 + 4 * attempt)


def decompress(data, member, compressed, size):
    """Bounded DEFLATE of exactly one manifest member at a ZIP local header."""
    if (
        not 0 < size <= MAX_BYTES
        or not 0 < compressed <= MAX_BYTES
        or len(data) < 30
        or data[:4] != b"PK\x03\x04"
        or struct.unpack_from("<H", data, 8)[0] != zipfile.ZIP_DEFLATED
    ):
        raise ValueError("COMFI ZIP 片段格式不符。")
    n, extra = struct.unpack_from("<HH", data, 26)
    if data[30 : 30 + n] != member.encode():
        raise ValueError("COMFI ZIP 項目名稱不符。")
    offset = 30 + n + extra
    if offset + compressed > len(data):
        raise ValueError("COMFI ZIP 片段長度不符。")
    decoder = zlib.decompressobj(-15)
    raw = decoder.decompress(memoryview(data)[offset : offset + compressed], size + 1)
    if len(raw) != size or not decoder.eof or decoder.unused_data:
        raise ValueError("COMFI 解壓長度不符。")
    return raw


def _cache(path, size, digest, download, read):
    def check(item):
        if item.stat().st_size == size:
            with item.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == digest:
                    return
        raise ValueError(f"COMFI {path.name} 大小或 SHA-256 不符。")

    if path.exists():
        check(path)
    elif not download:
        raise FileNotFoundError("COMFI 快取不完整，請先執行 --download。")
    else:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as folder:
            staged = Path(folder) / path.name
            staged.write_bytes(read())
            check(staged)
            staged.replace(path)
    return path


def prepare(root, plan, download=False, *, references=False):
    """Fetch videos and permitted metadata first, joint annotations separately."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not references:
        _cache(
            root / "metadata.zip",
            META_SIZE,
            plan["metadata_sha256"],
            download,
            lambda: _remote("metadata", META_SIZE, 0, META_SIZE),
        )

    def fetch(person):
        spec = plan["cases"][person]
        for file in TRACKS if references else VIEWS:
            if references:
                archive = "mocap"
                member = f"mocap/aligned/{person}/Static/{TRACKS[file]}"
            else:
                archive = spec["videos"]
                member = f"{archive}/{person}/{VIEWS[file]}/camera_2.mp4"
            archive_size = plan["archives"][archive]
            info = spec[file]
            start = info["offset"]
            end = min(start + info["compressed"] + 300, archive_size)

            def read(name=member, key=archive, size=archive_size, row=info, a=start, b=end):
                return decompress(_remote(key, size, a, b), name, row["compressed"], row["size"])

            _cache(root / person / file, info["size"], info["sha256"], download, read)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(fetch, plan["cases"]))


def inputs(root, person):
    with zipfile.ZipFile(root / "metadata.zip") as z:
        raw = z.read(f"metadata/{person}.yaml").decode()

    # Read only the two scalar fields. Height in the source is in metres.
    def scalar(key):
        vals = re.findall(rf"^{key}:\s*([0-9]+(?:\.[0-9]+)?)\s*$", raw, re.M)
        if len(vals) != 1:
            raise ValueError("COMFI 輸入數值缺漏。")
        return float(vals[0])

    height, weight = round(100 * scalar("height"), 6), scalar("weight")
    validate_inputs(height, weight)
    return height, weight


def decode_frame(path, number):
    if not isinstance(number, int) or not 0 <= number < 100_000:
        raise ValueError("影格編號無效。")
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-threads",
        "1",
        "-i",
        str(path),
        "-filter_threads",
        "1",
        "-vf",
        f"select=eq(n\\,{number})",
        "-frames:v",
        "1",
        "-threads",
        "1",
        "-f",
        "image2pipe",
        "-c:v",
        "png",
        "pipe:1",
    ]
    try:
        raw = subprocess.check_output(args, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("COMFI 影格解碼失敗，請確認已安裝 FFmpeg。") from exc
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("找不到指定的 COMFI 影格。")
    return raw
