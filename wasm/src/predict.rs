//! BodyM v3 calibration. Each combination of stature/weight and arm
//! visibility uses three quadratic regressors. Inputs and outputs are metres
//! except for weight (kg) and the learned regressions, which use centimetres.
use crate::{
    Failure,
    features::{COMPACT, FULL, descriptors},
    profile::{ARMS, Observations, RAISED, mean, median},
};
use std::{array::from_fn, cell::RefCell};

pub const TARGETS: usize = 12;
const FULL_SIZE: usize = 100735;
const COMPACT_SIZE: usize = 14729;
const TOTAL: usize = 6 * (FULL_SIZE + COMPACT_SIZE);
const HEADER: [u32; 8] = [
    u32::from_le_bytes(*b"BMV3"),
    1,
    FULL as u32,
    COMPACT as u32,
    48,
    26,
    TARGETS as u32,
    3,
];
pub const SHAPE: u32 = 1 << 11;
pub const UNSTABLE: u32 = 1 << 12;

#[repr(C)]
struct Calibration {
    header: [u32; 8],
    data: [f32; TOTAL],
}

thread_local! {
    static WEIGHTS: RefCell<Calibration> = const {RefCell::new(Calibration{
        header:[0;8],data:[0.;TOTAL],
    })};
}

#[unsafe(no_mangle)]
pub extern "C" fn calibration_size() -> usize {
    size_of::<Calibration>()
}
#[unsafe(no_mangle)]
pub extern "C" fn calibration_ptr() -> *mut u8 {
    WEIGHTS.with(|p| p.as_ptr().cast())
}
#[unsafe(no_mangle)]
pub extern "C" fn validate_calibration() -> bool {
    WEIGHTS.with_borrow(|weights| {
        weights.header == HEADER
            && weights.data.iter().all(|v| v.is_finite())
            && [false, true]
                .iter()
                .all(|&compact| weights.members(compact).all(|m| m.valid(compact)))
    })
}

struct Member<'a> {
    compact: bool,
    clip: f64,
    threshold: f64,
    mean: &'a [f32],
    std: &'a [f32],
    meta_mean: &'a [f32],
    meta_std: &'a [f32],
    pca: &'a [f32],
    offset: &'a [f32],
    coef: &'a [f32],
    rank: usize,
}

impl Calibration {
    fn members(&self, compact: bool) -> impl Iterator<Item = Member<'_>> {
        let (rows, size, n, rank) = if compact {
            (&self.data[6 * FULL_SIZE..], COMPACT_SIZE, COMPACT, 26)
        } else {
            (&self.data[..6 * FULL_SIZE], FULL_SIZE, FULL, 48)
        };
        rows.chunks_exact(size).map(move |data| {
            let header = &data[..3];
            let (mean, data) = data[3..].split_at(n);
            let (std, data) = data.split_at(n);
            let (meta_mean, data) = data.split_at(3);
            let (meta_std, data) = data.split_at(3);
            let (pca, data) = data.split_at(n * rank);
            let (offset, coef) = data.split_at(TARGETS);
            Member {
                compact: header[0] != 0.,
                clip: f64::from(header[1]),
                threshold: f64::from(header[2]),
                mean,
                std,
                meta_mean,
                meta_std,
                pca,
                offset,
                coef,
                rank,
            }
        })
    }
}

fn multiply(x: &[f64], matrix: &[f32], cols: usize) -> Vec<f64> {
    debug_assert_eq!(x.len() * cols, matrix.len());
    let mut y = vec![0.; cols];
    for (&v, row) in x.iter().zip(matrix.chunks_exact(cols)) {
        for (total, &weight) in y.iter_mut().zip(row) {
            *total += v * f64::from(weight);
        }
    }
    y
}

impl Member<'_> {
    fn valid(&self, compact: bool) -> bool {
        self.compact == compact
            && self.clip >= 0.
            && self.threshold > 0.
            && self.std.iter().chain(self.meta_std).all(|v| *v > 0.)
    }
    fn predict(&self, x: &[f64], meta: [f64; 3], scale: [f64; TARGETS]) -> ([f64; TARGETS], f64) {
        let mut z: Vec<_> = x
            .iter()
            .enumerate()
            .map(|(i, &v)| {
                ((v - f64::from(self.mean[i])) / f64::from(self.std[i])).clamp(-4.5, 4.5)
            })
            .collect();
        let meta: [f64; 3] = from_fn(|i| {
            ((meta[i] - f64::from(self.meta_mean[i])) / f64::from(self.meta_std[i])).clamp(-7., 7.)
                * 5.
        });
        let mut score = multiply(&z, self.pca, self.rank);
        let mut error = 0.;
        for (v, row) in z.iter_mut().zip(self.pca.chunks_exact(self.rank)) {
            let projection = score
                .iter()
                .zip(row)
                .map(|(&a, &b)| a * f64::from(b))
                .sum::<f64>();
            let diff = *v - projection;
            error += diff * diff;
            if self.clip > 0. {
                *v = (projection + diff.clamp(-self.clip, self.clip)).clamp(-4.5, 4.5);
            }
        }
        let distance = error / x.len() as f64 / self.threshold;
        if self.clip > 0. {
            score = multiply(&z, self.pca, self.rank);
        }
        let mut design = Vec::with_capacity(self.coef.len() / TARGETS);
        design.push(10.);
        design.extend(meta);
        design.extend(z);
        let reduced: Vec<_> = meta.into_iter().chain(score).collect();
        let scale_interaction = (0.2 / (x.len() + 75) as f64).sqrt();
        for (i, &left) in reduced.iter().enumerate() {
            for (j, &right) in reduced.iter().enumerate().skip(i) {
                let product = left * right * if i == j { 1. } else { std::f64::consts::SQRT_2 };
                design.push(product * scale_interaction);
            }
        }
        let y = multiply(&design, self.coef, TARGETS);
        (
            from_fn(|i| (y[i] + f64::from(self.offset[i])) * scale[i]),
            distance,
        )
    }
}

pub struct Prediction {
    pub targets: Option<[f64; TARGETS]>,
    pub flags: u32,
    pub score: Option<f64>,
}

impl Prediction {
    pub fn write(&self, out: &mut Vec<f64>) {
        out.extend([self.flags as f64, self.score.unwrap_or(-1.)]);
        if let Some(values) = self.targets {
            out.extend(values);
        }
    }
}

pub fn predict(
    o: &Observations,
    height: f64,
    weight: Option<f64>,
    geometry: bool,
) -> Result<Prediction, Failure> {
    if !(1.2..=2.3).contains(&height) {
        return Err(Failure::Height);
    }
    if weight.is_some_and(|w| !(20.0..=300.0).contains(&w)) {
        return Err(Failure::Weight);
    }
    if geometry || o.flags & RAISED != 0 {
        return Ok(Prediction {
            targets: None,
            flags: 0,
            score: None,
        });
    }
    let cm = height * 100.;
    let compact = o.flags & ARMS != 0;
    let (all, short) = descriptors(o);
    let mut x = if compact { short } else { all };
    let mut scale = [cm / 170.; TARGETS];
    let meta = if let Some(kg) = weight {
        let radius = (kg / 65. * (170. / cm).powi(3)).sqrt();
        [cm, radius, kg / (cm * cm)]
    } else {
        let r = if compact {
            mean(&x[COMPACT - 11..COMPACT - 9]) / 0.22
        } else {
            mean(&x[2..6]) / 0.16
        };
        let radius = r.clamp(0.50, 1.95);
        for v in &mut scale[..9] {
            *v *= radius;
        }
        [cm, radius, radius * radius]
    };
    for v in &mut x {
        *v /= meta[1].clamp(0.50, 1.95);
    }
    WEIGHTS.with_borrow(|cal| {
        if cal.header != HEADER {
            return Err(Failure::Calibration);
        }
        let mut predictions = [[0.; TARGETS]; 3];
        let mut distances = [0.; 3];
        let skip = if weight.is_some() { 3 } else { 0 };
        for (i, member) in cal.members(compact).skip(skip).take(3).enumerate() {
            if !member.valid(compact) {
                return Err(Failure::Calibration);
            }
            (predictions[i], distances[i]) = member.predict(&x, meta, scale);
        }
        let avg: [f64; TARGETS] = from_fn(|i| predictions.iter().map(|p| p[i]).sum::<f64>() / 3.);
        if avg.iter().any(|&v| !v.is_finite() || v <= 0.) {
            return Err(Failure::Prediction);
        }
        let spread = (0..3)
            .map(|i| {
                (predictions
                    .iter()
                    .map(|v| (v[i] - avg[i]).powi(2))
                    .sum::<f64>()
                    / 3.)
                    .sqrt()
            })
            .sum::<f64>()
            / 3.;
        let relative = spread / if weight.is_some() { 0.43 } else { 0.60 };
        let distance = median(&distances);
        let flags = if distance > 1. {
            SHAPE
        } else if relative > 1. {
            UNSTABLE
        } else {
            0
        };
        Ok(Prediction {
            targets: Some(avg.map(|val| val / 100.)),
            flags,
            score: Some(relative.max(distance)),
        })
    })
}
