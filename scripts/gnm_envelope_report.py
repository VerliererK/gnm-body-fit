"""核對側面細修的版本、來源、共同分母及誤差配對。"""

import math

import gnm_envelope as envelope
import gnm_envelope_eval as study
import gnm_hsrd as hsrd
import gnm_nomo as nomo
import gnm_nomo_scans as raw
import gnm_refine as refine
import gnm_refine_simulation as simulation
import gnm_texel as texel
import gnm_turn_profile as turns
from gnm_benchmark import MODES
from gnm_labels import LABELS
from gnm_photos import MATTING
from gnm_texel_repeat import ARCHIVE, HEIGHT, REPEATS
from gnm_turn_widths import BAND

SCANS = {
    "raw": (356, 356, raw.SHA256),
    "registered": (512, 512, nomo.FILES[nomo.FITS][1]),
    "texel": (10, 20, texel.SHA256),
}
ENVELOPE = tuple("envelope_" + key for key in (*SCANS, "turns", "sizes", "hsrd", "simulation"))


def check(condition):
    if not condition:
        raise ValueError("側面細修研究的來源、分母、量測或差值不符。")


def errors(row, keys):
    check(set(row) == set(keys) and all(math.isfinite(x) and x >= 0 for x in row.values()))
    for prefix in ("", "detrended_"):
        if prefix + "profile" in keys:
            mean = 0.5 * (row[prefix + "front"] + row[prefix + "back"])
            check(math.isclose(row[prefix + "profile"], mean, abs_tol=1e-7))


def differences(row, a, b, keys, count):
    check(set(row) == set(keys))
    for key, item in row.items():
        check(0 <= item["improved"] <= count - item["worse"] <= count)
        delta = item["mean_mm"]
        low, high = item["ci95_mm"]
        check(math.isfinite(low) and math.isfinite(high) and low - 1e-8 <= delta <= high + 1e-8)
        check(math.isclose(delta, a[key] - b[key], abs_tol=1e-8))


def scores(row, keys, max_changes):
    methods = row["mae_mm"]
    check(set(methods) == set(study.METHODS))
    for values in methods.values():
        errors(values, keys)
    check(0 <= row["max_size_change_mm"] <= 1000 * refine.TOLERANCE)
    differences(
        row["calibrated_minus_refined"],
        methods["calibrated"],
        methods["refined"],
        keys,
        min(row["scored_people"], max_changes),
    )


def scan(name, row):
    people, pairs, sha = SCANS[name]
    check((row["source"], row["people"], row["pairs"], row["sha256"]) == (name, people, pairs, sha))
    check(
        row["weight"] is None
        and row["directions"] == 24
        and row["ratios"] == envelope.RATIOS.tolist()
    )
    check(row["sample_seed"] == (study.SEED if name == "registered" else None))
    check(row["height"] == ("relative m12" if name == "texel" else "TC2 Head_Top_Height"))
    n, m = row["scored_people"], row["scored_pairs"]
    check(0 < n <= m <= row["oriented"] <= row["built"] <= pairs)
    repeats = pairs // people
    check(n <= people and m <= n * repeats)
    check(0 <= row["applied_people"] <= min(n, row["applied_pairs"]) <= m)
    check(row["applied_pairs"] <= min(m, repeats * row["applied_people"]))
    valid = row["used_by_level"]
    check(
        len(row["closed_by_level"]) == len(valid) == len(envelope.RATIOS) and sum(valid) >= 10 * m
    )
    for closed, used in zip(row["closed_by_level"], valid, strict=True):
        check(0 <= used <= closed <= row["oriented"] and used <= m)
    scores(row, envelope.METRICS, row["applied_people"])


def rotations(row):
    check(row["archive_sha256"] == [texel.SHA256, ARCHIVE["sha256"]])
    check(
        row["ratios"] == envelope.RATIOS.tolist()
        and row["height_mm"] == HEIGHT * 10
        and row["band_mm"] == BAND
    )
    check(row["part1"]["people"] == 10 and set(row["part2"]) == {"tight", "underwear"})
    for name in ("mae_mm", "swapped_mae_mm"):
        errors(row["part1"][name], turns.KEYS)
    direct = row["part1"]["correct_smaller"]
    check(set(direct) == set(turns.KEYS) and all(0 <= v <= 10 for v in direct.values()))
    for cloth, n in (("tight", 29), ("underwear", 13)):
        d = row["part2"][cloth]
        check((d["people"], d["turns"]) == (n, REPEATS * n))
        check(
            0 < d["scored_people"] <= n
            and d["scored_people"] <= d["scored_turns"] <= d["built"] <= REPEATS * n
        )
        check(0 <= d["applied_turns"] <= d["scored_turns"] <= REPEATS * d["scored_people"])
        scores(d, turns.KEYS, d["applied_turns"])


def sizes(row):
    check(
        row["sites"] == list(LABELS)
        and row["limit_mm"] == refine.TOLERANCE * 1000
        and row["ruler_levels"] == refine.LEVELS_CHECKED
    )
    for split, people, count in (("testA", 87, 1684), ("testB", 400, 1160)):
        d = row["splits"][split]
        check(d["people"] == people and d["pairs"] == count)
        for mode in MODES:
            a = d[mode]
            check(0 < a["people"] <= people and a["people"] <= a["applied"] <= count)
            check(0 <= a["reduced_step"] <= a["applied"])
            check(
                0
                <= a["mean_ruler_change_mm"]
                <= a["max_ruler_change_mm"]
                <= refine.MAX_FIXED_GIRTH * 1000
            )
            check(0 <= a["max_site_height_change_mm"] <= refine.MAX_SITE_SHIFT * 1000)
            check(0 <= a["max_size_change_mm"] <= row["limit_mm"])
            check(0 <= a["mid_after_mm"] < a["mid_before_mm"])


def check_envelope(data):
    check(all(data[name]["version"] == refine.VERSION for name in ENVELOPE))
    for name in SCANS:
        scan(name, data["envelope_" + name])
    rotations(data["envelope_turns"])
    sizes(data["envelope_sizes"])
    example = data["envelope_hsrd"]
    check(
        example["source"] == hsrd.POSE
        and example["archive_sha256"] == hsrd.SHA256
        and example["matting"] == MATTING
    )
    check((example["height"], example["optional_kg"]) == (hsrd.HEIGHT, hsrd.WEIGHT))
    ratios = example["used_ratios"]
    check(
        len(ratios) == 16 and ratios == sorted(set(ratios)) and set(ratios) <= set(envelope.RATIOS)
    )
    check(math.isfinite(example["scan_height_cm"]) and 180 < example["scan_height_cm"] < 183)
    sim = data["envelope_simulation"]
    check(sim["bodies"] == simulation.COUNT and sim["seed"] == simulation.SEED)
    check(sim["mass_proxy"] == "skin volume times 1000 kg/m3")
    check(set(sim["scenes"]) == set(simulation.SCENES))
    for mode in MODES:
        a = example["results"][mode]
        check(a["applied"] and a["version"] == refine.VERSION)
        check(0 <= a["max_size_change_mm"] <= 1000 * refine.TOLERANCE)
        check(
            a["ruler_levels"] == refine.LEVELS_CHECKED and 8 <= a["side_rows"] <= len(refine.ROWS)
        )
        check(0 < a["max_vertex_change_mm"] <= 15 and a["step_scale"] in (1, 0.5, 0.25))
        check(
            0 <= a["max_site_shift_mm"] <= 1000 * refine.MAX_SITE_SHIFT
            and 0 <= a["max_ruler_change_mm"] <= 1000 * refine.MAX_FIXED_GIRTH
        )
        check(0 <= a["midpoint_residual_mm"][1] < a["midpoint_residual_mm"][0])
        for key in ("calibrated", "refined"):
            errors(a["mae_mm"][key], envelope.METRICS)
        for scene in simulation.SCENES:
            group = sim["scenes"][scene][mode]
            check(0 <= group["applied"] <= group["bodies"] == sim["bodies"])
            old, new = group["calibrated_mm"], group["refined_mm"]
            errors(old, simulation.FIELDS)
            errors(new, simulation.FIELDS)
            differences(
                group["calibrated_minus_refined"], old, new, simulation.FIELDS, group["applied"]
            )
