"""固定外部模型版本。先找離線包、再找原本的快取，最後才下載公開權重。"""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
PRETRAINED = Path(__file__).resolve().parents[1] / "models" / "pretrained"


@dataclass(frozen=True)
class Weights:
    name: str
    url: str
    filename: str
    sha256: str
    size: int
    cache_dir: Path

    def _verify(self, path):
        if path.stat().st_size == self.size:
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == self.sha256:
                    return
        raise RuntimeError(f"{self.name} 版本或檔案摘要不符。請確認模型檔案後再試。")

    def resolve(self):
        """Never overwrite a different local version or a broken download."""
        for root in (PRETRAINED, self.cache_dir):
            path = root / self.filename
            if path.is_file():
                self._verify(path)
                return path
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with TemporaryDirectory(dir=path.parent) as tmp:
                staged = Path(tmp) / path.name
                with urlopen(self.url, timeout=120) as src, staged.open("wb") as dst:
                    while block := src.read(1 << 20):
                        if dst.tell() + len(block) > self.size:
                            raise RuntimeError(f"{self.name} 回傳檔案過大，已停止下載。")
                        dst.write(block)
                self._verify(staged)
                staged.replace(path)
            return path
        except OSError as error:
            raise RuntimeError(f"無法取得 {self.name}，請檢查網路或使用離線模型包。") from error


BODY = Weights(
    "GNM Body V4",
    "https://huggingface.co/google/gnm-v4/resolve/"
    "8d61589a34a9d2edbaf29a36bf280421f3aab632/v4_0/gnm_body.npz",
    "v4_0/gnm_body.npz",
    "262c7a3ff1a3b28926b3b251324a58c465eace7a8d1950c9da28f41db3556353",
    78_725_750,
    Path(os.environ.get("GNM_CACHE_DIR") or CACHE / "gnm" / "models"),
)
MATTE = Weights(
    "PP-MattingV2",
    "https://huggingface.co/t04glovern/ppmattingv2-human-onnx/resolve/"
    "4bf7a0e78b8bd81d1c3e6560a1471d91251374c1/model.onnx",
    "ppmattingv2-human-512.onnx",
    "dd92d01d9696352ad5036f7f9a4c8515cb7de552f2580e29b3556cf5b9f04cc5",
    35_947_281,
    CACHE / "gnm-body-fit",
)
