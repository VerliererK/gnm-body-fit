"""本機研究產物。預設只建立擁有者可讀取的目錄。"""

from pathlib import Path

import numpy as np

from gnm_paths import output_dir


def directory():
    path = output_dir("evaluation") / "pose_study"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def stage(split):
    root = directory() / f"tight-{split}"
    root.mkdir(exist_ok=True, mode=0o700)
    return root


def calibration_path(split):
    if split == "full":
        from gnm_predict import MODEL_PATH

        return MODEL_PATH
    if split == "dev":
        return directory() / "baseline-dev.npz"
    if split in {f"fold-{j}" for j in range(4)}:
        return directory() / f"{split}.npz"
    raise ValueError("未知的研究分組。")


def read(path: Path):
    with np.load(path, allow_pickle=False) as data:
        return dict(data)
