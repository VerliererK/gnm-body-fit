//! The order of f32 additions can affect the active edge at a silhouette
//! extremum. Match the 16-lane reduction of the AArch64 OpenBLAS reference.
//! A pair of f64 values holds each multiply and add until the f32 rounding.
//! Both WASM targets use the same reduction without requiring relaxed SIMD.

#[cfg(all(target_arch = "wasm32", target_feature = "simd128"))]
mod lane {
    use std::arch::wasm32::*;

    pub type Pair = v128;
    pub fn zero() -> Pair {
        f32x4_splat(0.)
    }

    #[inline(always)]
    pub fn step(pair: Pair, a: [f32; 2], b: [f64; 2]) -> Pair {
        let v = f64x2_promote_low_f32x4(f32x4(a[0], a[1], 0., 0.));
        let w = f64x2(b[0], b[1]);
        let sum = f64x2_add(f64x2_mul(v, w), f64x2_promote_low_f32x4(pair));
        f32x4_demote_f64x2_zero(sum)
    }

    #[inline(always)]
    pub fn add(a: Pair, b: Pair) -> Pair {
        f32x4_add(a, b)
    }

    #[inline(always)]
    pub fn total(pair: Pair) -> f32 {
        f32x4_extract_lane::<0>(pair) + f32x4_extract_lane::<1>(pair)
    }
}

#[cfg(not(all(target_arch = "wasm32", target_feature = "simd128")))]
mod lane {
    pub type Pair = [f32; 2];
    pub fn zero() -> Pair {
        [0.; 2]
    }

    #[inline(always)]
    pub fn step(pair: Pair, a: [f32; 2], b: [f64; 2]) -> Pair {
        std::array::from_fn(|i| (f64::from(a[i]) * b[i] + f64::from(pair[i])) as f32)
    }

    #[inline(always)]
    pub fn add(a: Pair, b: Pair) -> Pair {
        [a[0] + b[0], a[1] + b[1]]
    }

    #[inline(always)]
    pub fn total(pair: Pair) -> f32 {
        pair[0] + pair[1]
    }
}

use lane::{Pair, add, step, total, zero};

#[inline(always)]
fn update<const PAIRS: usize>(pairs: &mut [Pair; PAIRS], a: &[f32], b: &[f64]) {
    for (i, pair) in pairs.iter_mut().enumerate() {
        let k = i * 2;
        *pair = step(*pair, [a[k], a[k + 1]], [b[k], b[k + 1]]);
    }
}

#[inline(always)]
pub(super) fn dot<const N: usize>(a: &[f32; N], b: &[f64; N]) -> f32 {
    // For the 115 basis coefficients this uses 3 blocks of 32, 2 of 8
    // and a final scalar tail of 3, in the original coefficient order.
    let (rows, rest) = a.as_chunks::<32>();
    let (weights, w) = b.as_chunks::<32>();
    let mut lanes = [zero(); 8];
    for (row, weight) in rows.iter().zip(weights) {
        update(&mut lanes, row, weight);
        update(&mut lanes, &row[16..], &weight[16..]);
    }
    let mut part: [Pair; 4] = std::array::from_fn(|i| add(lanes[i], lanes[i + 4]));
    let (rows, tail) = rest.as_chunks::<8>();
    let (weights, last) = w.as_chunks::<8>();
    for (row, weight) in rows.iter().zip(weights) {
        update(&mut part, row, weight);
    }
    let [a0, a1, a2, a3] = part;
    let mut sum = total(add(add(a0, a1), add(a2, a3)));
    for (&v, &w) in tail.iter().zip(last) {
        sum = (f64::from(v) * w + f64::from(sum)) as f32;
    }
    sum
}

#[cfg(test)]
mod tests {
    use super::dot;
    use crate::P;

    #[test]
    fn includes_last_three_body_modes() {
        let mut weights = [0.; P];
        weights[0] = 2.;
        weights[P - 3..].copy_from_slice(&[1., -1., 4.]);
        let row = std::array::from_fn(|i| (i + 1) as f32);
        assert_eq!(dot(&row, &weights), 2. + 113. - 114. + 4. * 115.);
        for k in 0..P {
            let mut unit = [0.; P];
            unit[k] = 1.;
            assert_eq!(dot(&row, &unit), row[k]);
        }
    }

    #[test]
    fn rounds_each_lane_after_adding_the_product() {
        // Multiplication rounded before addition would lose the entire
        // residual in (1+epsilon)(1-epsilon) - 1.
        let eps = f32::EPSILON;
        for (start, next) in [(0, 16), (63, 79), (89, 97), (96, 104), (113, 114)] {
            let mut row = [0.; P];
            let mut x = [1.; P];
            row[start] = -1.;
            row[next] = 1. + eps;
            x[next] = f64::from(1. - eps);
            assert_eq!(dot(&row, &x), -eps * eps);
        }
    }

    #[test]
    fn groups_terms_before_horizontal_sum() {
        let mut row = [0.; P];
        // A perturbation in the same lane is rounded off. In a different
        // lane it survives cancellation of the large terms.
        row[0] = 1.;
        row[16] = 1.0e-8;
        row[32] = -1.;
        assert_eq!(dot(&row, &[1.; P]), 0.);
        row.swap(16, 17);
        assert_eq!(dot(&row, &[1.; P]), 1.0e-8);
        // Reduce lanes 0 and 2 together before adding the odd lanes.
        row.swap(32, 2);
        assert_eq!(dot(&row, &[1.; P]), 1.0e-8);
        row.swap(2, 3);
        assert_eq!(dot(&row, &[1.; P]), 0.);
    }
}
