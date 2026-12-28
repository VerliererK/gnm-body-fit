"""從身高和正側面照建立 GNM Body，唯一選填的個人資訊是體重。"""

import argparse
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from gnm_export import LABELS, export_files
from gnm_paths import output_dir
from gnm_perspective import NOT_APPLIED
from gnm_pipeline import from_photos


def save_run(files, name=None):
    root = output_dir("fit")
    if name is None:
        name = datetime.now().strftime("photo_%Y%m%d_%H%M%S_%f")
    if not name or Path(name).name != name or name.startswith(".") or "\\" in name:
        raise ValueError("請使用不含路徑的輸出名稱。")
    target = root / name
    if target.exists():
        raise ValueError(f"目錄已存在，請另取 --name 或省略以自動命名。{target}")
    with TemporaryDirectory(dir=root) as temp:
        stage = Path(temp) / "result"
        stage.mkdir(mode=0o700)
        for filename, content in files.items():
            (stage / filename).write_bytes(content)
        stage.rename(target)
    return target


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--front", type=Path, required=True, help="正面 JPEG、HEIC、PNG、WebP、AVIF 或剪影"
    )
    p.add_argument("--side", type=Path, required=True, help="90° 側面，面朝左右皆可")
    p.add_argument("--height-cm", required=True, type=float)
    p.add_argument("--weight-kg", type=float)
    p.add_argument("--name", help="outputs/fit/ 之下的新資料夾名稱，預設依時間命名")
    p.add_argument("--mode", choices=["auto", "mask", "photo"], default="auto")
    p.add_argument(
        "--reframe", action="store_true", help="橫拍彩照縮小左右背景後再去背，通過檢查時使用第二版"
    )
    research = p.add_mutually_exclusive_group()
    research.add_argument("--geometry-only", action="store_true", help="對照實驗，停用 BodyM 校正")
    research.add_argument(
        "--perspective",
        action="store_true",
        help="僅限已知俯拍或仰拍。輪廓亦有提示時才試算透視校正，請與預設模型分開核對",
    )
    research.add_argument(
        "--refine-side",
        action="store_true",
        help="在維持 19 項尺寸的限制下微調腹背曲線。照片不適用或未通過檢查時保留原版",
    )
    args = p.parse_args()
    try:
        result = from_photos(
            args.front,
            args.side,
            args.height_cm,
            args.weight_kg,
            mode=args.mode,
            geometry_only=args.geometry_only,
            reframe=args.reframe,
            perspective=args.perspective,
            refine_side=args.refine_side,
        )
        files = export_files(result)
        dest = save_run(files, args.name)
    except (ValueError, OSError, RuntimeError) as exc:
        p.error(str(exc))
    data = json.loads(files["measurements.json"])
    if args.perspective and result.perspective is None:
        print(NOT_APPLIED)
    if args.reframe:
        for key, name in (("front", "正面"), ("side", "側面")):
            print(f"{name}剪影  {data['inputs'][key]}")
    for key, label in LABELS.items():
        print(f"{label} {data['measurements_cm'][key]:.1f} cm")
    for warning in data["diagnostics"]["warnings"]:
        print("提醒", warning)
    for advice in data["diagnostics"].get("capture_advice", []):
        print("拍攝建議", advice)
    check = data["diagnostics"].get("weight_check")
    if check:
        if "weighted_minus_blank_cm" in check:
            changes = "、".join(
                f"{LABELS[k]} {value:+.2f}" for k, value in check["weighted_minus_blank_cm"].items()
            )
            print(f"加填體重減去留白（cm）　{changes}")
            print(f"三圍平均變動 {check['mean_absolute_change_cm']:.2f} cm，無法據此判斷準確度。")
        if check["message"]:
            print("提醒", check["message"])
    print("開啟", dest / "viewer.html")


if __name__ == "__main__":
    main()
