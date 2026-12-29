//! Fixed A-pose projection used by gnm_model.Body and gnm_solver.Problem.solve.
//! The basis and parameters must come from the same Python model export.

use std::cell::RefCell;

mod features;
mod inference;
mod measure;
mod normal;
mod predict;
mod profile;
mod projection;
mod solver;

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
#[repr(i32)]
enum Failure {
    Mask = 1,
    Empty,
    Area,
    Small,
    Missing,
    Torso,
    Duplicate,
    TwoFront,
    TwoSide,
    Swapped,
    NoPair,
    Height,
    Weight,
    Calibration,
    Prediction,
    Section,
    Fit,
}

const P: usize = 115;
const V: usize = 37_105;
const J: usize = 64;
const F: usize = 74_000;
const SKIN: usize = 31_750;
const TORSO: usize = 14_884;
const NECK: usize = 23_610;
const LEG: usize = 7_698;
const ARM: usize = 8_174;
type Edge = [u16; 2];
type Point = [f64; 3];

// Little-endian layout written by scripts/gnm_wasm.py. Each basis row describes
// one coordinate in XYZ order. The template vertices fit exactly in f32.
#[repr(C)]
struct Model {
    header: [u32; 12],
    base: [f32; V * 3],
    jac_v: [[f32; P]; V * 3],
    joints: [f64; J * 3],
    jac_j: [[f64; P]; J * 3],
    joint_ids: [u16; 12],
    crotch: [u16; 21],
    padding: [u16; 3],
    torso: [Edge; TORSO],
    neck: [Edge; NECK],
    leg: [Edge; LEG],
    arm: [Edge; ARM],
    faces: [u16; F * 3],
}

impl Model {
    fn valid(&self) -> bool {
        self.header
            == [
                u32::from_le_bytes(*b"GNM4"),
                2,
                P as u32,
                V as u32,
                J as u32,
                F as u32,
                SKIN as u32,
                self.crotch.len() as u32,
                TORSO as u32,
                NECK as u32,
                LEG as u32,
                ARM as u32,
            ]
            && self.joint_ids.iter().all(|&i| usize::from(i) < J)
            && self.crotch.iter().all(|&i| usize::from(i) < SKIN)
            && self
                .torso
                .iter()
                .chain(&self.neck)
                .chain(&self.leg)
                .chain(&self.arm)
                .all(|&[a, b]| a < b && usize::from(b) < SKIN)
            && self.faces.iter().all(|&i| usize::from(i) < V)
            && self
                .base
                .iter()
                .chain(self.jac_v.as_flattened())
                .all(|v| v.is_finite())
            && self
                .joints
                .iter()
                .chain(self.jac_j.as_flattened())
                .all(|v| v.is_finite())
    }
}

// Accumulate in f64, then round the delta once to the Python f32 format.
// A few ulps of reduction noise per vertex can change the solver's
// relative-cost stopping decision, even when the visible mesh is identical.
fn dot<const N: usize>(a: &[f32; N], b: &[f64; N]) -> f32 {
    let (rows, a_tail) = a.as_chunks::<4>();
    let (weights, b_tail) = b.as_chunks::<4>();
    let mut sums = [0.0_f64; 4];
    for (row, w) in rows.iter().zip(weights) {
        for i in 0..4 {
            sums[i] += f64::from(row[i]) * w[i];
        }
    }
    let tail = a_tail
        .iter()
        .zip(b_tail)
        .map(|(&x, &y)| f64::from(x) * y)
        .sum::<f64>();
    (sums.iter().sum::<f64>() + tail) as f32
}

fn project_raw<const N: usize>(
    x: &[f64; N],
    base: &[f32],
    jac_v: &[[f32; N]],
    joints: &[f64],
    jac_j: &[[f64; N]],
    output: &mut [f64],
) -> bool {
    // Keep Python's input rounding but promote the 115 weights only once.
    let weights = x.map(|v| f64::from(v as f32));
    if !weights.iter().all(|v| v.is_finite()) {
        return false;
    }
    let (vertices, skeleton) = output.split_at_mut(base.len());
    for ((v, &origin), row) in vertices.iter_mut().zip(base).zip(jac_v) {
        *v = f64::from(origin) + f64::from(dot(row, &weights));
    }
    for ((j, &origin), row) in skeleton.iter_mut().zip(joints).zip(jac_j) {
        *j = origin + row.iter().zip(x).map(|(a, b)| a * b).sum::<f64>();
    }
    output.iter().all(|v| v.is_finite())
}

fn project<const N: usize>(
    x: &[f64; N],
    base: &[f32],
    jac_v: &[[f32; N]],
    joints: &[f64],
    jac_j: &[[f64; N]],
    output: &mut [f64],
) -> Option<f64> {
    if !project_raw(x, base, jac_v, joints, jac_j, output) {
        return None;
    }
    // Both arrays share one ground translation, determined by the vertices.
    let floor = output[..base.len()]
        .iter()
        .skip(1)
        .step_by(3)
        .copied()
        .fold(f64::INFINITY, f64::min);
    for y in output.iter_mut().skip(1).step_by(3) {
        *y -= floor;
    }
    output.iter().all(|v| v.is_finite()).then_some(floor)
}

// One fixed workspace per WebAssembly instance. Allocation-free calls, no
// pointer arguments, imports or callbacks. JS copies the model only once.
thread_local! {
    static MODEL: RefCell<Model> = const { RefCell::new(Model {
        header: [0; 12],
        base: [0.; V * 3],
        jac_v: [[0.; P]; V * 3],
        joints: [0.; J * 3],
        jac_j: [[0.; P]; J * 3],
        joint_ids: [0; 12],
        crotch: [0; 21],
        padding: [0; 3],
        torso: [[0; 2]; TORSO],
        neck: [[0; 2]; NECK],
        leg: [[0; 2]; LEG],
        arm: [[0; 2]; ARM],
        faces: [0; F * 3],
    }) };
    static X: RefCell<[f64; P]> = const { RefCell::new([0.; P]) };
    static OUTPUT: RefCell<[f64; (V + J) * 3]> = const { RefCell::new([0.; (V + J) * 3]) };
    static RESULT: RefCell<Vec<f64>> = const { RefCell::new(Vec::new()) };
}

#[unsafe(no_mangle)]
pub extern "C" fn model_size() -> usize {
    size_of::<Model>()
}

#[unsafe(no_mangle)]
pub extern "C" fn model_ptr() -> *mut u8 {
    MODEL.with(|m| m.as_ptr().cast())
}

#[unsafe(no_mangle)]
pub extern "C" fn validate_model() -> bool {
    MODEL.with_borrow(Model::valid)
}

#[unsafe(no_mangle)]
pub extern "C" fn faces_ptr() -> *const u16 {
    MODEL.with_borrow(|m| m.faces.as_ptr())
}

#[unsafe(no_mangle)]
pub extern "C" fn torso_ptr() -> *const Edge {
    MODEL.with_borrow(|m| m.torso.as_ptr())
}

#[unsafe(no_mangle)]
pub extern "C" fn result_ptr() -> *const f64 {
    RESULT.with_borrow(|r| r.as_ptr())
}

// Variable-length reports use a separate buffer. JS reads it before the next
// operation. Zero denotes a missing section or an invalid measurement.
#[unsafe(no_mangle)]
pub extern "C" fn measure_mesh() -> usize {
    MODEL.with_borrow(|m| {
        OUTPUT.with_borrow(|out| {
            let (v, j) = out.as_chunks::<3>().0.split_at(V);
            RESULT.with_borrow_mut(|r| {
                r.clear();
                if measure::measure(m, v, j, r).is_some() {
                    r.len()
                } else {
                    0
                }
            })
        })
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn parameters_ptr() -> *mut f64 {
    X.with(|x| x.as_ptr().cast())
}

#[unsafe(no_mangle)]
pub extern "C" fn output_ptr() -> *const f64 {
    OUTPUT.with(|out| out.as_ptr().cast())
}

#[unsafe(no_mangle)]
pub extern "C" fn generate() -> bool {
    MODEL.with_borrow(|m| {
        X.with_borrow(|x| {
            OUTPUT.with_borrow_mut(|out| {
                project(x, &m.base, &m.jac_v, &m.joints, &m.jac_j, out).is_some()
            })
        })
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn includes_last_three_body_modes() {
        let mut weights = [0.; P];
        weights[0] = 2.;
        weights[P - 3..].copy_from_slice(&[1., -1., 4.]);
        let row = std::array::from_fn(|i| (i + 1) as f32);
        assert_eq!(dot(&row, &weights), 2. + 113. - 114. + 4. * 115.);
    }

    #[test]
    fn round_only_after_accumulation() {
        let row = [1., 0., 0., 0., 1.0e-8, 0., 0., 0., -1., 0., 0., 0.];
        assert_eq!(dot(&row, &[1.; 12]), 1.0e-8_f32);
    }

    #[test]
    fn xyz_and_shared_floor() {
        let mut out = [0.; 9];
        assert_eq!(
            project(
                &[2., -1.],
                &[0., 1., 2., 3., 4., 5.],
                &[[1., 2.], [0., -1.], [2., 0.], [0., 0.], [-3., 1.], [1., 0.]],
                &[1., 2., 3.],
                &[[1., 0.], [1., 1.], [0., 1.]],
                &mut out
            ),
            Some(-3.)
        );
        assert_eq!(out, [0., 5., 6., 3., 0., 7., 3., 6., 2.]);
    }

    #[test]
    fn invalid_weights() {
        for value in [f64::NAN, f64::INFINITY, f64::MAX] {
            assert!(project(&[value], &[0.; 3], &[[1.]; 3], &[], &[], &mut [0.; 3]).is_none());
        }
    }
}
