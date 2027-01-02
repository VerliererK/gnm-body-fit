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
const JAC_V_COUNT: usize = V * 3 * P;
const MODEL_F16_SIZE: usize = size_of::<Model>() - JAC_V_COUNT * 2;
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

fn expected_header(version: u32) -> [u32; 12] {
    [
        u32::from_le_bytes(*b"GNM4"),
        version,
        P as u32,
        V as u32,
        J as u32,
        F as u32,
        SKIN as u32,
        21,
        TORSO as u32,
        NECK as u32,
        LEG as u32,
        ARM as u32,
    ]
}

fn f16_to_f32(bits: u16) -> f32 {
    let sign = u32::from(bits >> 15) << 31;
    let exp = u32::from((bits >> 10) & 0x1f);
    let frac = u32::from(bits & 0x03ff);
    let f32_bits = if exp == 0 {
        if frac == 0 {
            sign
        } else {
            let shift = frac.leading_zeros() - 21;
            let norm_frac = (frac << shift) & 0x03ff;
            let norm_exp = 127 - 14 - shift;
            sign | (norm_exp << 23) | (norm_frac << 13)
        }
    } else if exp == 0x1f {
        sign | (0xff << 23) | (frac << 13)
    } else {
        sign | ((exp + 112) << 23) | (frac << 13)
    };
    f32::from_bits(f32_bits)
}

fn unpack_f16_bytes(
    buf: &mut [u8],
    prefix: usize,
    jac_count: usize,
    tail_src: usize,
    tail_dst: usize,
) {
    let tail_len = buf.len() - tail_dst;
    debug_assert!(tail_src + tail_len <= tail_dst);
    buf.copy_within(tail_src..tail_src + tail_len, tail_dst);
    for i in (0..jac_count).rev() {
        let src = prefix + 2 * i;
        let bits = u16::from_le_bytes([buf[src], buf[src + 1]]);
        let dst = prefix + 4 * i;
        buf[dst..dst + 4].copy_from_slice(&f16_to_f32(bits).to_le_bytes());
    }
}

impl Model {
    fn valid(&self) -> bool {
        self.header == expected_header(2)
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

    fn unpack_f16(&mut self) -> bool {
        if self.header != expected_header(3) {
            return false;
        }
        let prefix = core::mem::offset_of!(Model, jac_v);
        let tail_dst = core::mem::offset_of!(Model, joints);
        let tail_src = prefix + JAC_V_COUNT * 2;
        // SAFETY: Model is #[repr(C)] and consists solely of numeric arrays with
        // no uninitialized padding bytes or validity invariants beyond bit patterns.
        let buf =
            unsafe { std::slice::from_raw_parts_mut((self as *mut Model).cast::<u8>(), size_of::<Model>()) };
        unpack_f16_bytes(buf, prefix, JAC_V_COUNT, tail_src, tail_dst);
        self.header[1] = 2;
        self.valid()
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
pub extern "C" fn model_f16_size() -> usize {
    MODEL_F16_SIZE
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
pub extern "C" fn load_model_f16() -> bool {
    MODEL.with_borrow_mut(Model::unpack_f16)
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

    #[test]
    fn f16_to_f32_matches_all_ieee754_patterns() {
        for bits in 0..=u16::MAX {
            let actual = f16_to_f32(bits);
            let sign = if bits & 0x8000 != 0 { -1.0_f64 } else { 1.0_f64 };
            let exp = (bits >> 10) & 0x1f;
            let frac = bits & 0x03ff;
            if exp == 0 && frac == 0 {
                assert_eq!(actual.to_bits(), u32::from(bits & 0x8000) << 16);
            } else if exp == 0 {
                let expected = (sign * f64::from(frac) * 2.0_f64.powi(-24)) as f32;
                assert_eq!(actual.to_bits(), expected.to_bits(), "subnormal {bits:#06x}");
            } else if exp == 0x1f && frac == 0 {
                assert!(actual.is_infinite() && actual.is_sign_negative() == (bits & 0x8000 != 0));
            } else if exp == 0x1f {
                assert!(actual.is_nan(), "nan {bits:#06x}");
            } else {
                let expected = (sign
                    * (1.0_f64 + f64::from(frac) / 1024.0_f64)
                    * 2.0_f64.powi(i32::from(exp) - 15)) as f32;
                assert_eq!(actual.to_bits(), expected.to_bits(), "normal {bits:#06x}");
            }
        }
    }

    #[test]
    fn unpack_f16_bytes_expands_in_place_and_preserves_tail() {
        let prefix = [1u8, 2, 3, 4];
        let samples: [u16; 6] = [
            0x0000, // +0.0
            0x8000, // -0.0
            0x0001, // smallest positive subnormal
            0x3c00, // 1.0
            0xc200, // -3.0
            0x7c00, // +inf
        ];
        let tail = [9u8, 8, 7, 6, 5];
        let mut buf = vec![0xaa_u8; prefix.len() + samples.len() * 4 + tail.len()];
        buf[..prefix.len()].copy_from_slice(&prefix);
        for (i, &bits) in samples.iter().enumerate() {
            let at = prefix.len() + i * 2;
            buf[at..at + 2].copy_from_slice(&bits.to_le_bytes());
        }
        let tail_src = prefix.len() + samples.len() * 2;
        let tail_dst = prefix.len() + samples.len() * 4;
        buf[tail_src..tail_src + tail.len()].copy_from_slice(&tail);

        unpack_f16_bytes(&mut buf, prefix.len(), samples.len(), tail_src, tail_dst);

        assert_eq!(&buf[..prefix.len()], &prefix);
        assert_eq!(&buf[tail_dst..], &tail);
        for (i, &bits) in samples.iter().enumerate() {
            let at = prefix.len() + i * 4;
            let got = f32::from_le_bytes(buf[at..at + 4].try_into().unwrap());
            assert_eq!(got.to_bits(), f16_to_f32(bits).to_bits());
        }
    }

    #[test]
    fn model_f16_size_matches_expected_layout() {
        assert_eq!(model_size(), 52_489_920);
        assert_eq!(model_f16_size(), 26_887_470);
        assert_eq!(
            core::mem::offset_of!(Model, joints) - core::mem::offset_of!(Model, jac_v),
            JAC_V_COUNT * 4
        );
        assert_eq!(expected_header(2)[1], 2);
        assert_eq!(expected_header(3)[1], 3);
    }
}
