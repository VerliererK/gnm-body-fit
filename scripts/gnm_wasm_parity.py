"""從相同的正側面遮罩分別執行 Python 與瀏覽器擬合，檢查移植誤差。"""

import io
import time

import numpy as np

from gnm_capture_check import check_alignment
from gnm_example import SAMPLE, public_file
from gnm_features import descriptors
from gnm_observations import observe
from gnm_photos import from_mask, read_view
from gnm_pipeline import reconstruct
from gnm_projection import projected_pair
from gnm_wasm_assets import write_json

PRIMARY = ("chest", "waist", "hip")
PRIMARY_CM = 0.1
OTHER_CM = 0.2
PROJECTION_PX = 0.1


def _samples(views, info, extended):
    height, weight = info["height_cm"], info["weight_kg"]
    yield "bodym", views, height, weight
    if not extended:
        return
    from gnm_simulation import SCENES, SEED, synthetic_case

    second = [
        read_view(io.BytesIO(public_file(SAMPLE, f"second_{view}.png")))
        for view in ("front", "side")
    ]
    yield "second", second, height, weight
    yield "mirror", [views[0], from_mask(np.fliplr(views[1].mask))], height, weight
    for scene in SCENES:
        pair, sizes, mass, _, _ = synthetic_case(SEED, scene)
        yield scene, pair, 100 * sizes["height"], mass


def write_pairs(folder, views, info, *, extended):
    return write_cases(folder, _samples(views, info, extended), extended=extended)


def simulation_cases(seeds):
    from gnm_simulation import SCENES, synthetic_case

    for seed in seeds:
        for scene in SCENES:
            pair, sizes, mass, _, _ = synthetic_case(seed, scene)
            yield f"{seed}_{scene}", pair, 100 * sizes["height"], mass


def write_cases(folder, cases, *, extended=False):
    pairs = []
    with (folder / "masks.bin").open("wb") as stream:
        for key, data, height, mass in cases:
            jobs = []
            pair = {"key": key, "height_cm": height, "jobs": jobs}
            for view, image in zip(("front", "side"), data, strict=True):
                # For research sweeps also accept a raw mask, before either
                # implementation has selected a connected component.
                mask = image if isinstance(image, np.ndarray) else image.mask
                h, w = mask.shape
                pair[view] = {"offset": stream.tell(), "width": w, "height": h}
                mask.astype("u1").tofile(stream)
            for geometry in (False, True) if extended and key == "bodym" else (False,):
                for weight, mode in ((mass, "hw"), (None, "h")):
                    suffix = "_geometry" if geometry else ""
                    jobs.append(
                        {
                            "key": f"fit_{key}_{mode}{suffix}",
                            "weight_kg": weight,
                            "geometry": geometry,
                        }
                    )
            pairs.append(pair)
    return pairs


def references(folder, pairs, *, save=True):
    """Independent Python replay from exactly the binary arrays used by WASM."""
    samples, coords, summary = {}, {}, {}
    raw = (folder / "masks.bin").read_bytes()
    for pair in pairs:
        views = []
        ref = {"fits": {}}
        for view in ("front", "side"):
            spec = pair[view]
            h, w = spec["height"], spec["width"]
            mask = np.frombuffer(raw, "u1", w * h, offset=spec["offset"]).reshape(h, w)
            image = from_mask(mask)
            views.append(image)
            p = image.profile
            ref[view] = np.concatenate([p.width, p.span, p.total, p.centre, p.count])
        obs = observe(views[0].profile, views[1].profile)
        ref["features"] = np.concatenate(descriptors(obs))
        # In Python this advisory is added at export time (gnm_export).
        # WASM includes the same independent check in the pair's flags.
        advice = ["alignment"] if check_alignment(obs.front, obs.side) else []
        for job in pair["jobs"]:
            start = time.perf_counter()
            result = reconstruct(
                *views, pair["height_cm"], job["weight_kg"], geometry_only=job["geometry"]
            )
            ms = (time.perf_counter() - start) * 1000
            fit, key = result.fit, job["key"]
            coords[key] = np.vstack((fit.vertices, fit.joints))
            ref["fits"][key] = summary[key] = {
                "values": fit.measurements,
                "flags": fit.flags + advice,
                "targets": result.constraints,
                "steps": fit.steps,
                "score": result.capture_score,
                "parameters": fit.x.tolist(),
                "cameras": fit.cameras.tolist(),
                "projection": projected_pair(result),
                "time_ms": ms,
            }
        samples[pair["key"]] = ref
    if save:
        np.savez(folder / "fit_reference.npz", **coords)
        write_json(folder / "fit_reference.json", summary)
    return samples, coords


def measurement_errors(actual, expected):
    if len(expected) != 19 or actual.keys() != expected.keys():
        raise ValueError("擬合尺寸項目不符。")
    errors = {k: float(abs(actual[k] - v) * 100) for k, v in expected.items()}
    for key, delta in errors.items():
        limit = PRIMARY_CM if key in PRIMARY else OTHER_CM
        if not np.isfinite(delta) or delta > limit + 1e-12:
            raise ValueError(f"{key} 差 {delta:.6g} cm，超過 {limit} cm。")
    return errors


def _delta(actual, expected):
    a = np.asarray(actual)
    b = np.asarray(expected)
    if a.shape != b.shape or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("陣列長度或數值不符。")
    return float(np.max(np.abs(a - b), initial=0.0))


def _arc_distance(points, line):
    """Compare open polylines independently of vertex order and sampling."""
    points, line = np.asarray(points), np.asarray(line)
    if (
        min(len(points), len(line)) < 2
        or not np.isfinite(points).all()
        or not np.isfinite(line).all()
    ):
        raise ValueError("投影弧線資料不完整。")
    segment = np.diff(line, axis=0)
    offset = points[:, None, :] - line[:-1]
    length2 = np.square(segment).sum(axis=1)
    along = (offset * segment).sum(axis=-1) / np.maximum(length2, 1e-24)
    gap = np.linalg.norm(offset - segment * along.clip(0, 1)[..., None], axis=-1)
    return float(gap.min(axis=1).max())


def projection_errors(actual, expected, case=""):
    if not actual or (actual["width"], actual["height"]) != (expected["width"], expected["height"]):
        raise ValueError("投影畫布大小不符。")
    errors = {"image": 0.0, "outline": 0.0, "tape": 0.0}
    for view, reference in zip(actual["views"], expected["views"], strict=True):
        for label, key in (("image", "image_rect"), ("outline", "boundary")):
            errors[label] = max(errors[label], _delta(view[key], reference[key]))
        for site, rings in reference["lines"].items():
            for half, arc in rings.items():
                measured = view["lines"][site][half]
                errors["tape"] = max(
                    errors["tape"], _arc_distance(measured, arc), _arc_distance(arc, measured)
                )
    if max(errors.values()) > PROJECTION_PX:
        raise ValueError(f"{case} 輪廓或量測線投影差異超過 {PROJECTION_PX} px，實際差異 {errors}")
    return errors


def check_pairs(b, references, actual, results):
    samples, expected_meshes = references
    if samples.keys() != results.keys():
        raise ValueError("輸入組數與 WASM 結果不一致。")
    cases = {}
    for name, ref in samples.items():
        sample = results[name]
        if sample["fits"].keys() != ref["fits"].keys():
            raise ValueError(f"{name} 擬合次數不一致。")
        for stage in ("front", "side", "features"):
            error = _delta(sample[stage], ref[stage])
            if error > 1e-8:
                raise ValueError(f"{name} 的 {stage} 與 Python 不一致，最大差異 {error}。")
        for key, baseline in ref["fits"].items():
            fit = sample["fits"][key]
            targets, expected = fit["targets"], baseline["targets"]
            # The engine also reports the individual front/side flags when
            # loading each mask. The pair contains their union.
            generic = {"small", "cropped", "edges", "multiple"}
            flags = {
                flag.split("_", 1)[-1] if flag.split("_", 1)[-1] in generic else flag
                for flag in baseline["flags"]
            }
            if set(fit["flags"]) != flags:
                raise ValueError(
                    f"{key} 品質提醒不同。WASM {sorted(fit['flags'])}，Python {sorted(flags)}。"
                )
            if targets.keys() != expected.keys():
                raise ValueError(f"{key} 校正分支不同。")
            prediction = _delta([targets[t] for t in expected], list(expected.values()))
            if prediction > 1e-8:
                raise ValueError(f"{key} 校正差異 {prediction} m。")
            if baseline["score"] is None:
                if fit["score"] is not None:
                    raise ValueError("純幾何模式不應有校正分數。")
            else:
                np.testing.assert_allclose(fit["score"], baseline["score"], rtol=0, atol=1e-8)
            delta = measurement_errors(fit["values"], baseline["values"])
            coords = actual[key]
            if not np.isfinite(coords).all() or np.min(coords[: len(b.base), 1]) != 0:
                raise ValueError(f"{key} 不是有效的落地網格。")
            # Check that the returned identity regenerates the returned mesh.
            x = np.asarray(fit["parameters"])
            v, j = b.vertices(x), b.skeleton(x)
            generated = np.vstack((v, j))
            generated[:, 1] -= v[:, 1].min()
            np.testing.assert_allclose(generated, coords, atol=3e-6, rtol=0)
            shift = np.linalg.norm(coords - expected_meshes[key], axis=1) * 1000
            cases[key] = {
                "abs_cm": delta,
                "max_primary_cm": max(delta[k] for k in PRIMARY),
                "max_all_cm": max(delta.values()),
                "max_vertex_mm": float(max(shift[: len(v)])),
                "max_joint_mm": float(max(shift[len(v) :])),
                "max_feature_error": _delta(sample["features"], ref["features"]),
                "max_target_error_m": prediction,
                "max_parameter_error": _delta(fit["parameters"], baseline["parameters"]),
                "max_camera_error": _delta(fit["cameras"], baseline["cameras"]),
                "projection_px": projection_errors(fit["projection"], baseline["projection"], key),
                "steps": fit["steps"],
                "python_steps": baseline["steps"],
                "flags": fit["flags"],
                "profile_ms": sample["profile_ms"],
                "fit_ms": fit["time_ms"],
                "python_fit_ms": baseline["time_ms"],
            }
    return cases
