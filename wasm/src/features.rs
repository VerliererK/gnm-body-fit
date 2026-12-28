//! Feature order is part of the BodyM v3 regression format. Keep the groups
//! and half-open row ranges in sync with gnm_features.py.

use crate::profile::{Observations, Rows, gaussian, level, max, mean, median, min};
use std::{array::from_fn, ops::Range};

pub const FULL: usize = 1367;
pub const COMPACT: usize = 236;

fn samples(out: &mut Vec<f64>, x: &Rows, ranges: &[(usize, usize, usize)]) {
    for &(lo, hi, step) in ranges {
        out.extend(x[lo..hi].iter().step_by(step));
    }
}

fn bands(out: &mut Vec<f64>, x: &Rows, ranges: &[(usize, usize)]) {
    for &(lo, hi) in ranges {
        let sub = &x[lo..hi];
        out.extend([min(sub), mean(sub), max(sub)]);
    }
}

// Like NumPy argmin / argmax, choose the first tied value.
fn argmin(x: &Rows, range: Range<usize>) -> usize {
    range.min_by(|&i, &j| x[i].total_cmp(&x[j])).unwrap()
}
fn argmax(x: &Rows, range: Range<usize>) -> usize {
    range.min_by(|&i, &j| x[j].total_cmp(&x[i])).unwrap()
}

fn interp(x: &Rows, at: f64) -> f64 {
    let i = at as usize;
    x[i] + (x[i + 1] - x[i]) * (at - i as f64)
}

fn features(obs: &Observations, out: &mut Vec<f64>) {
    let (f, s) = (obs.front, obs.side);
    let (fw, depth) = (&obs.trunk, &obs.depth);
    let span = gaussian(&f.span, 1.45);
    let total = gaussian(&f.total, 1.45);
    let sw = gaussian(&s.total, 1.45);
    let mid = gaussian(&s.centre.map(|c| c * s.facing), 1.45);
    let arms = f.arms();
    let top: Vec<_> = arms[114..134]
        .iter()
        .map(|a| a.min(0.18))
        .filter(|&a| a > 0.06)
        .collect();
    let arm = if top.is_empty() { 0.109 } else { median(&top) };
    let chest = total.map(|x| (x - arm).clamp(0.09, 0.34));
    let hip = &fw[93..112];
    let waist = &fw[111..134];
    let outline: Rows = from_fn(|i| fw[i] + depth[i]);
    let at = argmin(&outline, 110..134);
    let outline = outline.map(|v| v * std::f64::consts::FRAC_PI_2);
    out.extend([
        mean(&f.total),
        mean(&s.total),
        mean(&total[95..155]),
        mean(&sw[95..155]),
        mean(&f.total[22..78]),
        mean(&s.total[22..78]),
        mean(&s.width[86..115]),
        mean(hip),
        max(hip),
        mean(waist),
        min(waist),
        min(&depth[110..134]),
        mean(&chest[130..156]),
        mean(&span[148..158]),
        max(&depth[130..155]),
        mean(&depth[130..155]),
        outline[at],
        max(&outline[94..113]),
        min(&span[160..178]),
        max(&total[35..53]),
        min(&total[19..29]),
        arm,
        obs.arm.unwrap_or(0.053),
        obs.crotch.unwrap_or(0.43),
        obs.shoulder,
        mean(&f.span[80..99]),
        mean(&f.span[115..126]),
        mean(&f.span[32..58]),
        mean(&s.span[1..9]),
        at as f64 / 200.,
    ]);
    let front = from_fn(|i| mid[i] + depth[i] / 2.);
    let back = from_fn(|i| mid[i] - depth[i] / 2.);
    bands(
        out,
        &span,
        &[(14, 50), (52, 85), (151, 163), (160, 176), (175, 193)],
    );
    bands(
        out,
        &total,
        &[
            (10, 26),
            (28, 56),
            (60, 78),
            (96, 120),
            (120, 138),
            (139, 156),
        ],
    );
    bands(out, fw, &[(95, 112), (112, 130), (128, 142)]);
    bands(
        out,
        depth,
        &[
            (13, 29),
            (30, 58),
            (60, 80),
            (94, 114),
            (114, 133),
            (132, 153),
            (160, 177),
        ],
    );
    bands(out, &front, &[(114, 136), (136, 158)]);
    bands(out, &back, &[(95, 113), (114, 133), (138, 160)]);
    samples(out, &span, &[(10, 85, 4), (84, 166, 3)]);
    samples(out, &total, &[(6, 88, 3), (88, 170, 2)]);
    samples(out, fw, &[(94, 148, 2)]);
    samples(out, &sw, &[(8, 168, 3)]);
    samples(out, depth, &[(83, 163, 2)]);
    samples(out, &front, &[(89, 166, 3)]);
    samples(out, &back, &[(89, 166, 3)]);

    samples(out, &f.width, &[(10, 86, 4), (90, 154, 3)]);
    samples(out, &arms, &[(92, 145, 3)]);
    samples(out, &s.width, &[(13, 89, 4), (169, 195, 4)]);
    samples(out, &f.total, &[(168, 195, 4)]);
    samples(out, &s.span, &[(88, 168, 4)]);
    samples(out, &mid, &[(25, 165, 5)]);
    out.extend([
        level(argmin(&span, 160..178)),
        max(&span[82..120]),
        level(argmax(&span, 82..120)),
        obs.reliable[123..149].iter().filter(|&&r| r).count() as f64 / 26.,
        f.count[50..92].iter().filter(|&&n| n > 1.).count() as f64 / 42.,
        (72..165).map(|i| s.span[i] - sw[i]).sum::<f64>() / 93.,
        (124..150).map(|i| span[i] - total[i]).sum::<f64>() / 26.,
    ]);
}

fn spread(x: &[f64]) -> f64 {
    max(x) - min(x)
}

pub fn descriptors(obs: &Observations) -> (Vec<f64>, Vec<f64>) {
    let mut full = Vec::with_capacity(FULL);
    let mut compact = Vec::with_capacity(COMPACT);
    features(obs, &mut full);
    let (f, s) = (obs.front, obs.side);
    let (fw, d) = (&obs.trunk, &obs.depth);
    let total = gaussian(&f.total, 1.9);
    let side = gaussian(&s.total, 1.9);
    let span = gaussian(&f.span, 1.9);
    let mid = gaussian(&s.centre.map(|x| x * s.facing), 1.9);
    let front: Rows = from_fn(|i| mid[i] + d[i] / 2.);
    let back: Rows = from_fn(|i| mid[i] - d[i] / 2.);
    samples(&mut full, &mid, &[(85, 159, 3)]);
    for (signal, range) in [
        (&front, 87..165),
        (&back, 87..165),
        (fw, 95..146),
        (&total, 82..165),
        (d, 84..164),
        (&span, 82..166),
    ] {
        full.extend(
            range
                .step_by(3)
                .map(|i| (signal[i + 1] - signal[i - 1]) * 0.5),
        );
    }
    let hip = argmax(d, 90..112);
    let waist = argmin(&from_fn(|i| fw[i] + d[i]), 113..133);
    let chest = argmax(d, 135..152);
    let scale = 0.5 * (mean(&total[100..148]) + mean(&d[100..149]));
    let width = mean(&fw[100..142]);
    let thick = mean(&d[100..150]);
    let n = (80..165).step_by(4);
    let r = (100..160).step_by(3);
    let leg = (13..70).step_by(4);
    full.extend(n.clone().map(|i| d[i] / thick));
    full.extend(r.clone().map(|i| fw[i] / width));
    full.extend(r.clone().map(|i| d[i] / fw[i].max(0.04)));
    full.extend(r.map(|i| total[i] / scale));
    full.extend(n.clone().map(|i| (total[i] + side[i]) / scale));
    full.extend(n.map(|i| (side[i] - total[i]) / scale));
    full.extend((105..150).step_by(4).map(|i| (span[i] - total[i]) / scale));
    full.extend((14..87).step_by(4).map(|i| side[i] / total[i].max(0.05)));
    full.extend((15..75).step_by(4).map(|i| total[i] / scale));
    full.extend((20..74).step_by(4).map(|i| d[i] / scale));
    for signal in [&total, d] {
        let denom = mean(&signal[13..70]).max(0.01);
        full.extend(leg.clone().map(|i| signal[i] / denom));
    }
    full.extend([
        hip as f64,
        waist as f64,
        chest as f64,
        max(&front[128..149]) - min(&front[114..134]),
        spread(&d[113..147]),
        spread(&fw[95..135]),
        spread(&side[93..137]),
        mean(&front[113..132]) - mean(&front[133..155]),
        mean(&back[96..111]) - mean(&back[113..127]),
        mean(&total[92..120]) - mean(&total[135..150]),
        mean(&d[95..115]) - mean(&d[130..151]),
        mean(&fw[95..115]) - mean(&fw[120..142]),
        d[chest] / thick,
        d[hip] / thick,
        fw[waist] / width,
        fw[hip] / width,
    ]);

    // Sample the same signals first by shoulder level, then by local landmarks.
    let shift = (obs.shoulder.clamp(0.777, 0.833) - 0.8) * 140.;
    let anchors = [90, 102, 123, 143, 160];
    let source = [90, hip, waist, chest, 160];
    let align = |i: usize| {
        let k = anchors.partition_point(|&a| a < i).max(1) - 1;
        source[k] as f64
            + (i - anchors[k]) as f64
                * ((source[k + 1] - source[k]) as f64 / (anchors[k + 1] - anchors[k]) as f64)
    };
    for signal in [d, &total, fw, &front, &back, &span] {
        full.extend(
            (95..161)
                .step_by(2)
                .map(|i| interp(signal, i as f64 + shift)),
        );
    }
    for signal in [d, &total, fw, &front, &back, &span] {
        full.extend((90..161).step_by(2).map(|i| interp(signal, align(i))));
    }

    samples(&mut compact, &total, &[(10, 160, 3)]);
    samples(&mut compact, &side, &[(9, 167, 3)]);
    samples(&mut compact, d, &[(84, 159, 2)]);
    samples(&mut compact, &front, &[(91, 159, 3)]);
    samples(&mut compact, &back, &[(91, 159, 3)]);
    samples(&mut compact, &span, &[(15, 75, 5)]);
    compact.extend((86..156).step_by(3).map(|i| (d[i + 1] - d[i - 1]) * 0.5));
    compact.extend([
        mean(&f.total),
        mean(&s.total),
        mean(&total[96..145]),
        mean(&d[96..145]),
    ]);
    bands(&mut compact, d, &[(94, 115), (115, 135), (135, 153)]);
    debug_assert_eq!(full.len(), FULL);
    debug_assert_eq!(compact.len(), COMPACT);
    (full, compact)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn first_tie_and_interpolation() {
        let mut x: Rows = from_fn(|i| i as f64);
        x[134] = 150.;
        assert_eq!(argmax(&x, 90..151), 134);
        assert_eq!(argmin(&x, 50..80), 50);
        assert_eq!(interp(&x, 111.25), 111.25);
        assert_eq!(x.len(), 200);
    }
}
