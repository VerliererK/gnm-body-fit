"""對照網站的 HSRD-100 彩色投影，分開量化影像中心線和獨立切面的差距。"""

import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits

import gnm_envelope as env
import gnm_hsrd as hs
from gnm_benchmark import MODES
from gnm_datasets import DATA
from gnm_envelope_eval import write
from gnm_example import SCAN, public_scan
from gnm_model import body
from gnm_paths import output_dir
from gnm_photos import MATTING, read_view
from gnm_pipeline import reconstruct
from gnm_refine import VERSION


def chart_data(reference, estimates):
    """Keep a single translation across all heights, including the unchanged reference."""
    centre = (2 / len(env.ANGLES)) * (reference[:, 1:] @ env.AXES.T).mean(0)

    def describe(rows):
        values = rows[:, 1:]
        offset = (2 / len(env.ANGLES)) * ((values - reference[:, 1:]) @ env.AXES.T).mean(0)
        front = values[:, 6] - centre[1] - offset[1]
        back = -values[:, 18] - centre[1] - offset[1]
        width = values[:, 0] + values[:, 12]
        series = np.column_stack((front, back, front - back, width, rows[:, 0]))
        return np.round(1000 * series, 6).tolist()

    return {"scan": describe(reference), **{k: describe(v) for k, v in estimates.items()}}


def write_page(report, curves):
    data = {"study": report, "curves": curves}
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    template = (Path(__file__).with_name("web") / "envelope.html").read_text(encoding="utf-8")
    if template.count("/*STUDY*/") != 1:
        raise ValueError("請核對 HSRD-100 比較圖範本。")
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    target = folder / "envelope.html"
    with TemporaryDirectory(dir=folder) as tmp:
        draft = Path(tmp) / target.name
        draft.write_text(template.replace("/*STUDY*/", payload), encoding="utf-8")
        draft.replace(target)
    print(target)


def run(curves=None):
    images = [read_view(io.BytesIO(public_scan(SCAN, name))) for name in ("front.jpg", "side.jpg")]
    if any(im.source != "ppmattingv2" for im in images):
        raise ValueError("必須使用完整的彩色影像去背。")
    variants = {}
    digest = set()
    records = {}
    for mode, weight in zip(MODES, (None, hs.WEIGHT), strict=True):
        group = {}
        for key in ("calibrated", "refined"):
            result = reconstruct(*images, hs.HEIGHT, weight, refine_side=(key == "refined"))
            digest.add(result.calibration_sha256)
            group[key] = env.sections(result.fit.vertices, body().surface, hs.HEIGHT / 100)
            if key == "refined":
                records[mode] = result.refinement
        variants[mode] = group
    if None in digest or len(digest) != 1:
        raise ValueError("請檢查 BodyM 權重。")
    # The two JPEGs derive from this scan. A check of one pipeline, not a second capture.
    mesh = hs.load_scan(hs.download_scan(DATA / "hsrd", False))[0]
    height = np.ptp(mesh.vertices[:, 1])
    ref = env.sections(mesh.vertices, mesh.faces, height, reference=True)
    ok = np.isfinite(
        np.stack([ref] + [x for group in variants.values() for x in group.values()])
    ).all((0, 2))
    if not env.eligible(ok):
        raise ValueError("示範掃描截面不足。")
    for mode, group in variants.items():
        if curves is not None:
            curves[mode] = chart_data(ref[ok], {k: model[ok] for k, model in group.items()})
        row = records[mode]
        row["mae_mm"] = {
            k: dict(zip(env.METRICS, env.score(ref[ok], model[ok]).tolist(), strict=True))
            for k, model in group.items()
        }
    return {
        "version": VERSION,
        "source": hs.POSE,
        "archive_sha256": hs.SHA256,
        "model_sha256": digest.pop(),
        "matting": MATTING,
        "height": hs.HEIGHT,
        "optional_kg": hs.WEIGHT,
        "scan_height_cm": float(height * 100),
        "used_ratios": env.RATIOS[ok].tolist(),
        "results": records,
    }


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        charts = {}
        report = run(charts)
    write("envelope_hsrd", report, smoke=False)
    write_page(report, charts)
    for mode, row in report["results"].items():
        print(
            mode,
            len(report["used_ratios"]),
            row.get("midpoint_residual_mm"),
            [a["profile"] for a in row["mae_mm"].values()],
        )
