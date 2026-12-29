//! Fixed A-pose projection used by gnm_model.Body and gnm_solver.Problem.solve.
//! The basis and parameters must come from the same Python model export.

use std::cell::RefCell;

mod basis;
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

fn project_raw<const N: usize>(
    x: &[f64; N],
    base: &[f32],
    jac_v: &[[f32; N]],
    joints: &[f64],
    jac_j: &[[f64; N]],
    output: &mut [f64],
    xyz: Option<&[bool]>,
) -> bool {
    // Keep Python's input rounding but promote the 115 weights only once.
    let weights = x.map(|v| f64::from(v as f32));
    if !weights.iter().all(|v| v.is_finite()) {
        return false;
    }
    let (vertices, skeleton) = output.split_at_mut(base.len());
    // The solver starts with only the stature coefficient. The initial
    // product already has the required f32 precision.
    let single = N > 0 && weights[1..].iter().all(|&v| v == 0.);
    for (i, ((v, &origin), row)) in vertices.iter_mut().zip(base).zip(jac_v).enumerate() {
        // Every Y still competes for the height extrema. Clear unused
        // coordinates to keep a previous projection out of the workspace.
        if i % 3 != 1 && xyz.is_some_and(|selected| !selected[i / 3]) {
            *v = 0.;
            continue;
        }
        let delta = if single {
            row[0] * weights[0] as f32
        } else {
            basis::dot(row, &weights)
        };
        *v = f64::from(origin) + f64::from(delta);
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
    if !project_raw(x, base, jac_v, joints, jac_j, output, None) {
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
    fn partial_projection_keeps_all_heights_selected_xyz_and_joints() {
        let rows: [[f32; P]; 12] =
            std::array::from_fn(|i| std::array::from_fn(|k| ((k + 1) * (i + 7) % 19) as f32 / 37.));
        let xyz = [false, true, true, false];
        let dense: [f64; P] = std::array::from_fn(|k| (k as f64 - 37.) / 89.);
        let mut initial = [0.; P];
        initial[0] = -1.78;
        for x in [initial, dense] {
            let mut full = [0.; 15];
            let mut selected = [f64::NAN; 15];
            let make = |out: &mut [f64], mask| {
                project_raw(&x, &[1.; 12], &rows, &[2.; 3], &[[0.3; P]; 3], out, mask)
            };
            assert!(make(&mut full, None));
            assert!(make(&mut selected, Some(&xyz)));
            for (i, &row) in rows.iter().enumerate() {
                let expected = 1. + f64::from(basis::dot(&row, &x.map(|v| f64::from(v as f32))));
                assert_eq!(full[i], expected);
                assert_eq!(
                    selected[i],
                    if i % 3 == 1 || xyz[i / 3] {
                        expected
                    } else {
                        0.
                    }
                );
            }
            assert_eq!(selected[12..], full[12..]);
        }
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
