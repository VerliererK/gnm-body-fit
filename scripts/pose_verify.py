"""比對已凍結的雙照研究、重跑輸出與報告列出的彙總數值。全程只讀。"""

import argparse
import hashlib
import json

from gnm_paths import ROOT
from pose_study import freeze
from pose_study.workspace import directory


def check_summary(summary, result, location):
    """The published summary keeps selected fields. Check every retained value."""
    if isinstance(summary, dict) and summary:
        for key, value in summary.items():
            if not isinstance(result, dict) or key not in result:
                raise ValueError(f"{location}/{key} 缺少對應欄位。")
            check_summary(value, result[key], f"{location}/{key}")
    elif summary != result:
        raise ValueError(f"{location} 與彙總數據不同。")


def check_output(path, digests, manifest):
    result = json.loads(path.read_text())
    # A new freeze has a new timestamp, so check its digest before removing it.
    if result.pop("manifest_sha256", None) != manifest:
        raise ValueError(f"{path.name} 的凍結紀錄不符。")
    payload = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if hashlib.sha256(payload.encode()).hexdigest() not in digests:
        raise ValueError(f"{path.name} 的內容摘要不符。")
    return result


def verify(formal_only=False):
    manifest = freeze.verify()
    root = directory()
    reference = json.loads((ROOT / "docs/pose-results.json").read_text())
    spec = ROOT / "docs/pose-frozen.json"
    if freeze.sha256(spec) != reference["manifest_sha256"]:
        raise ValueError("報告與凍結紀錄不符。")
    original, local = json.loads(spec.read_text()), json.loads((root / "frozen.json").read_text())
    original.pop("frozen_utc")
    local.pop("frozen_utc")
    if original != local or original["candidate_sha256"] != reference["candidate_sha256"]:
        raise ValueError("重跑使用的程式、權重、環境或評分規格與原版研究不同。")
    check_summary(reference["criteria"], original["metrics"], "criteria")
    for key in ("sites", "target_pct", "bootstrap"):
        check_summary(reference[key], original["metrics"][key], key)
    check_summary(
        reference["primary"], original["metrics"]["primary"] + "/metrics/pass_pct", "primary"
    )

    formal = {f"tight-meshes-{split}.json": split for split in freeze.SPLITS}
    external = {
        "scan-drift.json": "nomo_drift",
        "scan-sections.json": "nomo_sections",
        "texel.json": "texel",
    }
    supplements = {
        "supplement-sintef.json": "supplement_sintef",
        "supplement-nomo.json": "supplement_nomo",
        "supplement-sections.json": "supplement_sections",
        "supplement-spans-dev.json": "supplement_spans_dev",
    }
    expected = reference["normalized_result_sha256"]
    results = {}
    for name in formal if formal_only else expected:
        frozen = name in formal or name in external or name in supplements
        digests = {expected[name]}
        if not frozen and name in reference.get("reproduction_sha256", {}):
            digests.add(reference["reproduction_sha256"][name])
        results[name] = check_output(root / name, digests, manifest if frozen else None)
    for name, split in formal.items():
        check_summary(reference["candidate_sha256"], results[name]["candidate_sha256"], name)
        check_summary(reference[split], results[name], split)
    if not formal_only:
        dev = reference["development"]
        check_summary(dev["final_mesh"], results["tight-meshes-dev.json"], "final_mesh")
        for key, name in (
            ("constraints", "tight-constraints-dev.json"),
            ("four_fold_constraints", "tight-cv.json"),
        ):
            for mode in ("height", "height_weight"):
                check_summary(dev[key][mode], results[name][mode]["clean"], f"{key}/{mode}")
        for name, key in external.items():
            check_summary(reference["external"][key], results[name], key)
        for name, key in supplements.items():
            check_summary(reference[key], results[name], key)
        for name, filename, key in (
            ("supplement-sintef.json", "pose_sintef_check.py", "supplement_sha256"),
            ("supplement-sintef.json", "gnm_sintef.py", "projection_sha256"),
            ("supplement-nomo.json", "pose_nomo_check.py", "supplement_sha256"),
            ("supplement-sections.json", "pose_section_check.py", "supplement_sha256"),
            ("supplement-spans-dev.json", "pose_span_check.py", "supplement_sha256"),
            ("supplement-spans-dev.json", "pose_section_check.py", "section_code_sha256"),
        ):
            check_summary(results[name][key], freeze.sha256(ROOT / "scripts" / filename), filename)
        check_summary(
            reference["checks"]["development_numpy"], results["tight-audit.json"], "NumPy"
        )
    return len(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formal-only", action="store_true", help="僅核對 Test-B、Test-A 和 RGB")
    try:
        count = verify(**vars(parser.parse_args()))
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
    print(f"OK，核對 {count} 份結果與彙總數據。")
