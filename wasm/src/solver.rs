//! Bounded, damped Gauss–Newton fit of an A-pose identity to two profiles.
//! The iteration, priors, robust scales and stopping criteria match gnm_solver.

use crate::{
    Failure, Model, P, Point, SKIN, V,
    measure::{Joint, Joint::*, band, diff, dot, length, limb},
    normal::{D, System, Vector},
    predict::{Prediction, TARGETS},
    profile::Observations,
    project, project_raw,
    projection::add_profiles,
};
use std::array::from_fn;

pub const RESIDUAL: u32 = 1 << 13;
pub const LIMIT: u32 = 1 << 14;
pub const HEIGHT: u32 = 1 << 15;
pub const WEIGHT: u32 = 1 << 16;
pub const CONFLICT: u32 = 1 << 17;

type Shape = [f64; P];

pub struct Fit {
    pub shape: Shape,
    pub ground: f64,
    pub cameras: [f64; 4],
    pub flags: u32,
    pub steps: usize,
    pub diagnostics: [Option<f64>; 2],
}

// Python's final height projection uses f64 matrix products even though
// the fast mesh path computes vertex deltas in f32.
fn for_height(m: &Model, height: f64, mut x: Shape) -> Result<Shape, Failure> {
    // Only x[0] changes in this loop.
    let single = x[1..].iter().all(|&v| v == 0.);
    for _ in 0..5 {
        let (mut hi, mut lo) = (0, 0);
        let (mut top, mut bottom) = (f64::NEG_INFINITY, f64::INFINITY);
        for i in (1..V * 3).step_by(3) {
            let delta = if single {
                f64::from(m.jac_v[i][0]) * x[0]
            } else {
                m.jac_v[i]
                    .iter()
                    .zip(&x)
                    .map(|(&a, &b)| f64::from(a) * b)
                    .sum::<f64>()
            };
            let y = f64::from(m.base[i]) + delta;
            if y > top {
                top = y;
                hi = i;
            }
            if y < bottom {
                bottom = y;
                lo = i;
            }
        }
        let diff = height - (top - bottom);
        if diff.abs() < 1e-7 {
            break;
        }
        let slope = f64::from(m.jac_v[hi][0] - m.jac_v[lo][0]);
        if slope.abs() < 1e-12 {
            return Err(Failure::Fit);
        }
        x[0] += diff / slope;
    }
    Ok(x)
}

fn bone(m: &Model, j: &[Point], a: Joint, b: Joint) -> (f64, Shape) {
    let (i, k) = (m.jid(a), m.jid(b));
    let d = diff(j[i], j[k]);
    let len = length(d);
    let jac = from_fn(|p| {
        (0..3)
            .map(|axis| (d[axis] / len) * (m.jac_j[3 * i + axis][p] - m.jac_j[3 * k + axis][p]))
            .sum()
    });
    (len, jac)
}

fn add_targets(
    m: &Model,
    v: &[Point],
    j: &[Point],
    crotch: usize,
    t: &[f64; TARGETS],
    s: &mut System,
) -> Result<(), Failure> {
    // Keep one-sided violations at neighbouring heights, so the selected
    // maximum cannot jump to a section ignored by the previous step.
    for (site, &target) in t[..3].iter().enumerate() {
        let candidates = band(m, v, j, site);
        if candidates.is_empty() {
            return Err(Failure::Section);
        }
        for (index, sec) in candidates.iter().enumerate() {
            let error = sec.perimeter - target;
            if index > 0 && error <= 0. {
                break;
            }
            s.add(
                error,
                sec.gradient(m, v),
                if index == 0 { 0.0016 } else { 0.0035 },
                false,
            );
        }
    }
    for (i, sigma) in [0.004, 0.003, 0.004, 0.0035, 0.003, 0.0025]
        .into_iter()
        .enumerate()
    {
        let section = limb(m, v, j, i + 5).ok_or(Failure::Section)?;
        s.add(
            section.perimeter - t[i + 3],
            section.gradient(m, v),
            sigma,
            false,
        );
    }
    s.add(
        v[crotch][1] - t[10],
        m.jac_v[crotch * 3 + 1].map(f64::from),
        0.011,
        true,
    );
    let (width, dw) = bone(m, j, Arm, RightArm);
    s.add(width - t[11], dw, 0.011, true);
    let (u, du) = bone(m, j, Arm, Elbow);
    let (a, da) = bone(m, j, Elbow, Hand);
    let grad: Shape = from_fn(|k| du[k] + da[k]);
    s.add(u + a - t[9], grad, 0.008, true);
    Ok(())
}

// Only the closed skin surface participates in the optional mass proxy.
// The exporter validates that these vertices form one contiguous prefix.
fn mass_proxy(m: &Model, v: &[Point]) -> (f64, Shape) {
    let mut volume = 0.;
    let mut weights = vec![[0.; 3]; SKIN];
    for face in m.faces.as_chunks::<3>().0 {
        let ids = face.map(usize::from);
        if ids.iter().any(|&i| i >= SKIN) {
            continue;
        }
        let [p, q, r] = ids.map(|i| v[i]);
        let [x, y, z] = diff(q, p);
        let [a, b, c] = diff(r, p);
        let area = [y * c - z * b, z * a - x * c, x * b - y * a].map(|u| u / 6.);
        volume += dot(p, area);
        for i in ids {
            for (w, d) in weights[i].iter_mut().zip(area) {
                *w += d;
            }
        }
    }
    let mut g = [0.; P];
    for (&w, row) in weights.as_flattened().iter().zip(&m.jac_v) {
        for k in 0..P {
            g[k] += w * f64::from(row[k]);
        }
    }
    (1000. * volume, g.map(|v| 1000. * v))
}

struct Problem<'a> {
    m: &'a Model,
    o: &'a Observations<'a>,
    height: f64,
    weight: Option<f64>,
    prediction: &'a Prediction,
    xyz: Option<&'a [bool]>,
}

impl Problem<'_> {
    fn residual(
        &self,
        x: &Vector,
        coords: &mut [f64],
    ) -> Result<(System, [Option<f64>; 2]), Failure> {
        let Self {
            m,
            o,
            height: h,
            weight,
            prediction,
            xyz,
        } = *self;
        let shape: &Shape = x.first_chunk().unwrap();
        if !project_raw(shape, &m.base, &m.jac_v, &m.joints, &m.jac_j, coords, xyz) {
            return Err(Failure::Fit);
        }
        let (v, j) = coords.as_chunks::<3>().0.split_at(V);
        let mut system = System::new();
        let (mut hi, mut lo) = (0, 0);
        for (i, p) in v.iter().enumerate() {
            if p[1] > v[hi][1] {
                hi = i;
            }
            if p[1] < v[lo][1] {
                lo = i;
            }
        }
        let dh: Shape = from_fn(|p| f64::from(m.jac_v[hi * 3 + 1][p] - m.jac_v[lo * 3 + 1][p]));
        system.add(v[hi][1] - v[lo][1] - h, dh, 0.0005, false);
        let diagnostics = add_profiles(m, o, v, h, x, &mut system)?;
        let arm = m.jid(Arm);
        system.add(
            j[arm][1] - h * o.shoulder,
            m.jac_j[3 * arm + 1],
            0.032,
            true,
        );
        let crotch = m.crotch_index(v);
        if let Some(observed) = o.crotch {
            system.add(
                v[crotch][1] - h * observed,
                m.jac_v[3 * crotch + 1].map(f64::from),
                0.045,
                true,
            );
        }
        if let Some(targets) = &prediction.targets {
            add_targets(m, v, j, crotch, targets, &mut system)?;
        } else {
            if let Some(width) = o.arm {
                let tape = limb(m, v, j, 7).ok_or(Failure::Section)?;
                system.add(
                    tape.perimeter - width * h * std::f64::consts::PI,
                    tape.gradient(m, v),
                    0.036,
                    true,
                );
            }
            if let Some(kg) = weight {
                let (mass, gradient) = mass_proxy(m, v);
                system.add(mass - kg, gradient, (0.025 * kg).max(1.4), true);
            }
        }
        system.prior(x);
        if !system.cost.is_finite() {
            return Err(Failure::Fit);
        }
        Ok((system, diagnostics))
    }
}

fn norm(x: &[f64]) -> f64 {
    x.iter().map(|v| v * v).sum::<f64>().sqrt()
}

pub fn fit(
    m: &Model,
    o: &Observations,
    height: f64,
    weight: Option<f64>,
    prediction: &Prediction,
    coords: &mut [f64],
) -> Result<Fit, Failure> {
    // Residuals intersect only the torso, leg and arm regions. The optional
    // mass proxy needs the full surface. The final projected mesh is always
    // complete, including the neck band, hands, feet and head.
    let mass = prediction.targets.is_none() && weight.is_some();
    let xyz = (!mass).then(|| {
        let mut used = vec![false; V];
        for &v in m
            .torso
            .as_flattened()
            .iter()
            .chain(m.leg.as_flattened())
            .chain(m.arm.as_flattened())
            .chain(&m.crotch)
        {
            used[usize::from(v)] = true;
        }
        used
    });
    let problem = Problem {
        m,
        o,
        height,
        weight,
        prediction,
        xyz: xyz.as_deref(),
    };
    let mut x = [0.; D];
    x[..P].copy_from_slice(&for_height(m, height, [0.; P])?);
    let mut saved = x;
    let mut best = f64::INFINITY;
    let mut damping: f64 = 0.8;
    let mut bounds = [3.5; D];
    bounds[15] = 4.5;
    bounds[P..].fill(0.07);
    let mut diagnostics = [None, None];
    let mut steps = 0;
    for _ in 0..9 {
        steps += 1;
        let (mut system, diag) = problem.residual(&x, coords)?;
        if system.cost >= best {
            for i in 0..D {
                x[i] = 0.5 * (x[i] + saved[i]);
            }
            damping *= 3.;
            continue;
        }
        let improvement = best - system.cost;
        best = system.cost;
        saved = x;
        diagnostics = diag;
        damping = (damping * 0.5).max(0.15);
        if improvement < 1e-4 * best.max(1.) {
            break;
        }
        let delta = system.step(&x, &bounds, damping)?;
        let scale = (norm(&delta[..P]) / 5.).max(1.);
        for i in 0..D {
            x[i] = (x[i] + delta[i] / scale).clamp(-bounds[i], bounds[i]);
        }
        if norm(&delta) < 0.003 {
            break;
        }
    }
    let shape = for_height(m, height, *saved.first_chunk().unwrap())?;
    let ground =
        project(&shape, &m.base, &m.jac_v, &m.joints, &m.jac_j, coords).ok_or(Failure::Fit)?;
    let mut flags = o.flags | prediction.flags;
    if diagnostics.iter().flatten().any(|&e| e > 20.) {
        flags |= RESIDUAL;
    }
    if shape.iter().any(|x| x.abs() > 3.49) {
        flags |= LIMIT;
    }
    if !(1.4..=2.).contains(&height) {
        flags |= HEIGHT;
    }
    if let Some(kg) = weight {
        let bmi = kg / (height * height);
        if bmi <= 13. || bmi >= 55. {
            flags |= WEIGHT;
        }
    }
    Ok(Fit {
        shape,
        ground,
        cameras: *saved.last_chunk().unwrap(),
        flags,
        steps,
        diagnostics,
    })
}
