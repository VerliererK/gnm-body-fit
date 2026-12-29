"""Export dimensions, GNM reconstruction parameters, mesh and diagnostic overlay."""

import base64
import csv
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFont
from threadpoolctl import threadpool_limits

import gnm_perspective as lens
from gnm_capture_check import ALIGNMENT, check_alignment
from gnm_coverage import coverage_advice
from gnm_labels import LABELS
from gnm_measure import length_guides, torso_bounds, torso_profile
from gnm_model import body
from gnm_observations import warnings
from gnm_pipeline import Reconstruction
from gnm_projection import PANEL_WIDTH, STATURE, TOP, projected_pair
from gnm_weight_check import weight_check

WEB = Path(__file__).with_name("web")


def as_json(obj):
    return (json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()


def report(result: Reconstruction):
    fit = result.fit
    low, high = torso_bounds(
        body(), fit.joints, fit.measurements["crotch_height"], fit.tapes["hip"].path[0, 1]
    )
    data = {
        "schema": 2,
        "model": "GNM Body V4",
        "pose": "bind (A)",
        "calibration": "BodyM v3 (CC BY-NC 4.0)" if result.constraints else "geometry",
        "calibration_sha256": result.calibration_sha256,
        "mesh": {
            "units": "m",
            "up": "+Y",
            "forward": "+Z",
            "vertices": len(fit.vertices),
            "triangles": len(body().faces),
        },
        "inputs": {
            "height_cm": result.height_cm,
            "weight_kg": result.weight_kg,
            "front": result.front.source,
            "side": result.side.source,
        },
        "measurements_cm": {k: round(100 * fit.measurements[k], 4) for k in LABELS},
        "section_heights_cm": {
            k: round(float(np.mean(t.path[:, 1])) * 100, 3) for k, t in fit.tapes.items()
        },
        # The readout uses a 1 mm grid. Round inward independently of the
        # 5 mm export table so both endpoints remain inside the safe region.
        "ruler_range_cm": [int(np.ceil(1000 * low)) / 10, int(np.floor(1000 * high)) / 10],
        "notes": [
            "身高依照輸入值鎖定。所有圍度來自輸出網格的平面截面凸包。",
            "胸、臀取區間最大圍度。腰圍在 spine_1 往 spine_3 的 12.5% 處，最細腰圍另計。",
            "四肢取左側，肢段長度和肩寬取關節中心距離。胯高從地面量到胯下。",
            "模型使用通用頭部，不重建照片中的臉部與材質。重要尺寸請用皮尺確認。",
            "輪廓殘差為投影後的軀幹寬度差，無法代表真人尺寸誤差。",
        ],
        "diagnostics": {
            "iterations": fit.steps,
            "median_width_residual_mm": fit.residual_mm,
            "flags": fit.flags,
            "warnings": warnings(fit.flags),
        },
    }
    if result.perspective is not None:
        data["diagnostics"]["perspective"] = result.perspective.diagnostics(applied=True)
    if result.refinement is not None:
        data["diagnostics"]["side_refinement"] = result.refinement
    return data


def _csv(data):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["measurement", "部位", "cm", "截面平均離地高度_cm"])
    for k, label in LABELS.items():
        writer.writerow(
            [k, label, f"{data['measurements_cm'][k]:.2f}", data["section_heights_cm"].get(k, "")]
        )
    return stream.getvalue().encode("utf-8-sig")


def _torso_csv(rows):
    stream = io.StringIO(newline="")
    columns = ("height_cm", "girth_cm", "width_cm", "depth_cm")
    writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def mesh_object(vertices):
    mesh = trimesh.Trimesh(vertices=vertices, faces=body().faces, process=False)
    mesh.units = "m"
    return mesh


def glb(mesh):
    shaded = mesh.copy()
    shaded.visual = trimesh.visual.TextureVisuals(
        material=trimesh.visual.material.PBRMaterial(
            baseColorFactor=[169, 197, 197, 255], roughnessFactor=0.78, metallicFactor=0.04
        )
    )
    return trimesh.exchange.gltf.export_glb(shaded, include_normals=True)


def _parameters(result):
    """This is reconstructible by GNM alone, without the estimator or photographs."""
    b, fit = body(), result.fit
    identity = fit.x @ b.mapping
    translation = np.array([0.0, -b.vertices(fit.x)[:, 1].min(), 0.0])
    out = io.BytesIO()
    np.savez_compressed(
        out,
        version="GNM Body V4",
        identity=identity.astype(np.float32),
        identity_names=np.asarray(b.g.identity_names),
        translation_m=translation.astype(np.float32),
        expression=np.zeros(b.g.expression_dim, np.float32),
        rotations=np.zeros((b.g.num_joints, 3), np.float32),
        camera_adjustments=fit.cameras,
    )
    return out.getvalue()


def _overlay(result, projection=None):
    """Compare trunk projections with the input; never paste the source photos."""
    size, height = PANEL_WIDTH, STATURE
    if projection is None:
        projection = projected_pair(result, with_tapes=False)
    canvas = Image.new("RGB", (size * 2, height + 100), "#f3f6f6")
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=15)
    for i, view in enumerate([result.front, result.side]):
        p = view.profile
        scale = height / p.height_px
        mask = Image.fromarray(view.mask)
        # Clip each view to its own panel even when input photos are landscape.
        panel = Image.new("RGB", (size, height + 60), "#f3f6f6")
        # Resample just the panel, to bound memory for very wide photos.
        mask = mask.transform(
            panel.size,
            Image.Transform.AFFINE,
            (1 / scale, 0, p.left - size / (2 * scale), 0, 1 / scale, p.top - TOP / scale),
        )
        panel.paste("#b4c5cd", (0, 0), mask)
        canvas.paste(panel, (size * i, 0))
        draw.text((size * i + 20, 13), ("FRONT", "SIDE")[i], fill="#2c4553", font=font)
        for points in projection["views"][i]["boundary"]:
            draw.line([tuple(pt) for pt in points], width=3, fill="#007567")
    draw.line((size, 14, size, height + 50), fill="#d2dcdf")
    for pos, color, text in (
        (20, "#b4c5cd", "Observed silhouette"),
        (size + 20, "#007567", "Fitted torso projection"),
    ):
        draw.ellipse((pos, height + 70, pos + 12, height + 82), fill=color)
        draw.text((pos + 19, height + 67), text, fill="#2c4553", font=font)
    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


def paths_json(paths):
    return {k: np.round(t.path, 6).tolist() for k, t in paths.items()}


def torso_edges():
    """Shared GNM topology for exact offline slices. Coordinates stay in the GLB."""
    edges = body().edges["torso"]
    if edges.min() < 0 or edges.max() > np.iinfo(np.uint16).max:
        raise ValueError("軀幹頂點編號超出檢視器支援的範圍。")
    return base64.b64encode(edges.astype("<u2").tobytes()).decode("ascii")


def viewer_payload(files):
    return {
        "glb": base64.b64encode(files["model.glb"]).decode(),
        "data": json.loads(files["measurements.json"]),
        "paths": json.loads(files["sections.json"]),
        "lengths": json.loads(files.get("lengths.json", b"{}")),
        "torso": json.loads(files["torso.json"]),
        "labels": LABELS,
    }


def viewer_script():
    """Bundle the interactive viewer. Archived studies embed only the base script."""
    return "".join(
        (WEB / "static" / name).read_text(encoding="utf-8")
        for name in ("viewer.js", "dimensions.js")
    )


def viewer_html(files, *, comparison=None, study="comparison"):
    """Only dedicated public examples embed another complete mesh or scan labels."""
    template = (WEB / "viewer.html").read_text()
    payload = viewer_payload(files)
    payload["torso_edges"] = torso_edges()
    block = style = script = check = ""
    if comparison is not None:
        if study not in ("comparison", "scan", "comfi"):
            raise ValueError("未知的公開範例。")
        payload["comparison"] = comparison
        block = (WEB / "templates" / f"{study}.html").read_text()
        style = (WEB / "static" / f"{study}.css").read_text()
        script = (WEB / "static" / f"{study}.js").read_text()
    elif payload["data"]["diagnostics"].get("weight_check"):
        check = (WEB / "templates" / "weight-check.html").read_text()
        style = (WEB / "static" / "weight-check.css").read_text()
        script = (WEB / "static" / "weight-check.js").read_text()
        script += "\nrenderWeightCheck(payload.data);"
    if comparison is None:
        # Tape references are entered only after the user opens their local
        # export. Public comparisons already contain separate reference data.
        check += (WEB / "templates" / "tape-check.html").read_text()
        style += (WEB / "static" / "tape-check.css").read_text()
        script += "\n" + (WEB / "static" / "tape-check.js").read_text()
    return (
        template.replace("<!--COMPARISON-->", block)
        .replace("<!--WEIGHT_CHECK-->", check)
        .replace("/*COMPARISON_CSS*/", style)
        .replace("/*COMPARISON_JS*/", script)
        .replace("<!--RULER-->", (WEB / "templates" / "ruler.html").read_text())
        .replace("/*RULER_CSS*/", (WEB / "static" / "ruler.css").read_text())
        .replace("/*VIEWER*/", viewer_script())
        .replace("/*PAYLOAD*/", json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c"))
        .encode()
    )


def export_files(result, include_viewer=True, *, projection=None):
    """Build the complete export in memory. The web app does not persist uploads."""
    with threadpool_limits(limits=1, user_api="blas"):
        mesh = mesh_object(result.fit.vertices)
        data = report(result)
        # The public study pages already run both fits and show their own
        # comparisons. Standalone CLI and web exports include a personal one.
        if include_viewer and result.weight_kg is not None:
            data["diagnostics"]["weight_check"] = weight_check(result)
        if include_viewer:
            a, b = result.front.profile, result.side.profile
            advice = []
            # The geometry-only baseline stays independent of all BodyM models.
            if result.calibration_sha256 is not None:
                advice = coverage_advice(result.front, "front") + coverage_advice(
                    result.side, "side"
                )
                if result.perspective is not None:
                    advice.append(lens.APPLIED)
                elif (proposal := lens.suggested(a, b)) is not None:
                    data["diagnostics"]["perspective"] = proposal.diagnostics(applied=False)
                    advice.append(lens.MESSAGES[proposal.direction])
            if result.refinement is not None:
                advice.append(result.refinement["message"])
            if check_alignment(a, b):
                advice.append(ALIGNMENT)
            if advice:
                data["diagnostics"]["capture_advice"] = advice
        fit = result.fit
        rows = torso_profile(body(), fit.vertices, fit.joints, fit.measurements, fit.tapes)
        files = {
            "measurements.json": as_json(data),
            "measurements.csv": _csv(data),
            "sections.json": as_json(paths_json(result.fit.tapes)),
            "torso.csv": _torso_csv(rows),
            "torso.json": json.dumps(rows, allow_nan=False, separators=(",", ":")).encode(),
            "parameters.npz": _parameters(result),
            "model.glb": glb(mesh),
            "model.obj": trimesh.exchange.obj.export_obj(
                mesh,
                include_normals=False,
                include_color=False,
                header="GNM Body V4 | metres | Y up | A pose",
            ).encode(),
            "overlay.png": _overlay(result, projection),
        }
        if include_viewer:
            # Keep display landmarks in the viewer only. Existing archives,
            # measurement files and the 11 closed sections retain their format.
            guides = as_json(length_guides(body(), fit))
            files["viewer.html"] = viewer_html({**files, "lengths.json": guides})
        return files


def viewer_assets(result):
    """In-memory inputs for the standalone demo and public comparison pages."""
    files = export_files(result, include_viewer=False)
    files["lengths.json"] = as_json(length_guides(body(), result.fit))
    return files


def bundle(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return out.getvalue()
