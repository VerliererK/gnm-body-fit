//! Active silhouette extrema and analytic derivatives in the front and
//! side pinhole cameras. Both projections share the same unposed mesh.

use crate::{
    Edge, Failure, Model, P, Point, SKIN,
    normal::{System, Vector},
    profile::{Observations, SIDE_GAP, SIDE_POSE, level, median},
};

const DISTANCE: f64 = 3.5;

// Camera offsets are dimensionless in the optimizer. Share this conversion
// with the read-only overlay so drawing cannot silently use a different lens.
fn camera(height: f64, view: usize, params: &[f64]) -> (f64, f64) {
    let scale = height * (1. + [0.105, 0.072][view] / DISTANCE + params[2 * view]);
    let shift = height * (-[0.036, 0.021][view] / DISTANCE + params[2 * view + 1]);
    (scale, shift)
}

#[derive(Clone, Copy)]
struct Pixel {
    u: f64,
    v: f64,
    inv: f64,
}

#[derive(Clone, Copy)]
struct Crossing {
    edge: Edge,
    value: f64,
    t: f64,
    slope: f64,
}

impl Crossing {
    // du - slope * dv, with the derivative of the scanline added separately.
    fn accumulate(&self, m: &Model, pixels: &[Pixel], axis: usize, sign: f64, g: &mut Vector) {
        let depth = 2 - axis;
        for (&vertex, weight) in self.edge.iter().zip([1. - self.t, self.t]) {
            let i = usize::from(vertex);
            let p = pixels[i];
            let a = sign * weight * p.inv;
            let b = (p.u - self.slope * p.v) / DISTANCE;
            let dx = &m.jac_v[3 * i + axis];
            let dy = &m.jac_v[3 * i + 1];
            let dz = &m.jac_v[3 * i + depth];
            for k in 0..P {
                g[k] +=
                    a * (f64::from(dx[k]) - self.slope * f64::from(dy[k]) + b * f64::from(dz[k]));
            }
        }
    }
}

struct Scan {
    row: f64,
    level: f64,
    target: f64,
    sigma: f64,
    limits: Option<(Crossing, Crossing)>,
}

fn intersect(pixels: &[Pixel], edges: &[Edge], scans: &mut [Scan]) {
    for &edge in edges {
        let [a, b] = edge.map(|i| pixels[usize::from(i)]);
        let low = a.v.min(b.v);
        let high = a.v.max(b.v);
        if low > scans.last().unwrap().level || high <= scans[0].level {
            continue;
        }
        let start = scans.partition_point(|s| s.level < low);
        for scan in &mut scans[start..] {
            if scan.level >= high {
                break;
            }
            let t = (scan.level - a.v) / (b.v - a.v);
            let value = a.u + t * (b.u - a.u);
            let hit = Crossing {
                edge,
                value,
                t,
                slope: (b.u - a.u) / (b.v - a.v),
            };
            let (left, right) = scan.limits.get_or_insert((hit, hit));
            // NumPy's indexed assignment selects the last equal extremum.
            if value <= left.value {
                *left = hit;
            }
            if value >= right.value {
                *right = hit;
            }
        }
    }
}

/// The same 145 scanlines as gnm_projection.projected_pair. Return the
/// transform for grounded coordinates and the two torso extrema on each row.
/// No photo pixels or camera state need to be stored in the mesh.
pub fn overlay(
    m: &Model,
    obs: &Observations,
    vertices: &[Point],
    height: f64,
    fit: &crate::solver::Fit,
    out: &mut Vec<f64>,
) {
    let camera_y = height * 0.5 - fit.ground;
    for view in 0..2 {
        let axis = 2 * view;
        let sign = if view == 0 { 1. } else { obs.side.facing };
        let (scale, shift) = camera(height, view, &fit.cameras);
        let pixels: Vec<_> = vertices[..SKIN]
            .iter()
            .map(|p| {
                let inv = 1. / (1. - p[2 - axis] / DISTANCE);
                Pixel {
                    u: p[axis] * inv,
                    v: (p[1] - camera_y) * inv,
                    inv,
                }
            })
            .collect();
        let mut scans: Vec<_> = (0..145)
            .map(|k| {
                let row = 0.48 + (0.75 - 0.48) * f64::from(k) / 144.;
                Scan {
                    row,
                    level: scale * (row - 0.5) + shift,
                    target: 0.,
                    sigma: 0.,
                    limits: None,
                }
            })
            .collect();
        intersect(&pixels, &m.torso, &mut scans);
        let centres: Vec<_> = scans
            .iter()
            .filter_map(|s| {
                s.limits
                    .map(|(left, right)| 0.5 * (left.value + right.value))
            })
            .collect();
        out.push(centres.len() as f64);
        if centres.is_empty() {
            continue;
        }
        out.extend([DISTANCE, camera_y, scale, shift, median(&centres), sign]);
        for scan in scans {
            if let Some((left, right)) = scan.limits {
                out.extend([scan.row, left.value, right.value]);
            }
        }
    }
}

pub fn add_profiles(
    m: &Model,
    obs: &Observations,
    v: &[Point],
    height: f64,
    x: &Vector,
    system: &mut System,
) -> Result<[Option<f64>; 2], Failure> {
    let mut diagnostics = [None, None];
    for (view, diagnostic) in diagnostics.iter_mut().enumerate() {
        let axis = 2 * view;
        let (scale, shift) = camera(height, view, &x[P..]);
        let pixels: Vec<_> = v[..SKIN]
            .iter()
            .map(|p| {
                let inv = 1. / (1. - p[2 - axis] / DISTANCE);
                Pixel {
                    u: p[axis] * inv,
                    v: (p[1] - 0.5 * height) * inv,
                    inv,
                }
            })
            .collect();
        for torso in [true, false] {
            let (indices, edges): (std::iter::StepBy<std::ops::Range<usize>>, &[Edge]) = if torso {
                ((97..151).step_by(3), &m.torso)
            } else {
                ((17..80).step_by(5), &m.leg)
            };
            let mut scans: Vec<_> = indices
                .map(|i| {
                    let (target, sigma) = match (torso, view) {
                        (true, 0) => (obs.trunk[i], if obs.reliable[i] { 0.008 } else { 0.032 }),
                        (true, _) => (
                            obs.depth[i],
                            if obs.flags & (SIDE_POSE | SIDE_GAP) != 0 {
                                0.020
                            } else {
                                0.010
                            },
                        ),
                        (false, 0) => (obs.front.total[i] / 2., 0.011),
                        (false, _) => (obs.side.width[i], 0.016),
                    };
                    let row = level(i) - 0.5;
                    Scan {
                        row,
                        level: scale * row + shift,
                        target,
                        sigma,
                        limits: None,
                    }
                })
                .collect();
            intersect(&pixels, edges, &mut scans);
            let mut errors = Vec::new();
            let mut matched = false;
            for s in scans {
                let Some((left, right)) = s.limits else {
                    continue;
                };
                matched = true;
                let diff = right.value - left.value - scale * s.target;
                let slope = right.slope - left.slope;
                let mut g = [0.; crate::normal::D];
                right.accumulate(m, &pixels, axis, 1., &mut g);
                left.accumulate(m, &pixels, axis, -1., &mut g);
                g[P + axis] = height * (slope * s.row - s.target);
                g[P + axis + 1] = height * slope;
                system.add(diff, g, s.sigma, true);
                if torso && s.sigma < 0.025 {
                    errors.push(diff.abs());
                }
            }
            if !matched {
                return Err(Failure::Section);
            }
            if !errors.is_empty() {
                *diagnostic = Some(median(&errors) * 1000.);
            }
        }
    }
    Ok(diagnostics)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn include_bottom_exclude_top_and_handle_long_edges() {
        let pixels =
            [[1., 0.], [3., 2.], [-2., 0.], [-4., 2.]].map(|[u, v]| Pixel { u, v, inv: 1. });
        let mut scans = [0., 0.5, 1., 1.5, 2.].map(|level| Scan {
            row: 0.,
            level,
            target: 0.,
            sigma: 1.,
            limits: None,
        });
        intersect(&pixels, &[[0, 1], [2, 3]], &mut scans);
        assert_eq!(scans[0].limits.unwrap().0.value, -2.);
        let (l, r) = scans[3].limits.unwrap();
        assert_eq!((l.value, r.value), (-3.5, 2.5));
        assert_eq!((l.slope, r.slope), (-1., 1.));
        assert!(scans[4].limits.is_none());
    }
}
