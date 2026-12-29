//! Plane/edge intersections and taut tapes in the A pose, in metres.
//! The order of joints comes from gnm_wasm.JOINTS, not GNM's native joint IDs.

use super::{Edge, Model, P, Point};

#[derive(Clone, Copy)]
pub enum Joint {
    Hips,
    Spine1,
    Spine3,
    Neck,
    Head,
    RightArm,
    Arm,
    Elbow,
    Hand,
    Leg,
    Knee,
    Foot,
}
use Joint::*;

impl Model {
    pub fn jid(&self, joint: Joint) -> usize {
        usize::from(self.joint_ids[joint as usize])
    }

    pub fn crotch_index(&self, v: &[Point]) -> usize {
        self.crotch
            .iter()
            .map(|&idx| usize::from(idx))
            .min_by(|&a, &b| v[a][1].total_cmp(&v[b][1]))
            .unwrap()
    }
}

pub fn diff(a: Point, b: Point) -> Point {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

pub fn dot(a: Point, b: Point) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

pub fn length(a: Point) -> f64 {
    dot(a, a).sqrt()
}

#[derive(Clone, Copy)]
struct Plane {
    origin: Point,
    normal: Point,
    // (first joint, second joint, fraction), common to all crossings.
    anchor: (usize, usize, f64),
    oblique: bool,
}

#[derive(Clone, Copy)]
struct Hit {
    p: Point,
    edge: Edge,
    t: f64,
}

pub struct Section {
    plane: Plane,
    path: Vec<Hit>,
    pub perimeter: f64,
}

impl Section {
    /// Differentiate only the active hull. Both the edge and the anatomical
    /// plane move when a shape parameter changes. Evaluate the plane terms
    /// once after accumulating all intersection weights.
    pub fn gradient(&self, m: &Model, v: &[Point]) -> [f64; P] {
        let mut g = [0.; P];
        let mut origin = [0.; 3];
        let mut normal = [0.; 3];
        let n = self.plane.normal;
        let count = self.path.len();
        let unit = |a, b| {
            let delta = diff(a, b);
            let len = length(delta).max(1e-12);
            delta.map(|x| x / len)
        };
        let mut prev = unit(self.path[0].p, self.path[count - 1].p);
        for (i, hit) in self.path.iter().enumerate() {
            let next = unit(self.path[(i + 1) % count].p, hit.p);
            let w = diff(prev, next);
            prev = next;
            let [a, b] = hit.edge.map(usize::from);
            let d = diff(v[b], v[a]);
            let ratio = dot(w, d) / dot(n, d);
            for axis in 0..3 {
                let weight = w[axis] - ratio * n[axis];
                origin[axis] += ratio * n[axis];
                normal[axis] += ratio * (self.plane.origin[axis] - hit.p[axis]);
                let left = &m.jac_v[a * 3 + axis];
                let right = &m.jac_v[b * 3 + axis];
                let (wa, wb) = (weight * (1. - hit.t), weight * hit.t);
                for k in 0..P {
                    g[k] += wa * f64::from(left[k]) + wb * f64::from(right[k]);
                }
            }
        }
        let (a, b, t) = self.plane.anchor;
        for axis in 0..3 {
            let delta = if self.plane.oblique { normal[axis] } else { 0. };
            let wa = origin[axis] * (1. - t) - delta;
            let wb = origin[axis] * t + delta;
            let left = &m.jac_j[a * 3 + axis];
            let right = &m.jac_j[b * 3 + axis];
            for k in 0..P {
                g[k] += wa * left[k] + wb * right[k];
            }
        }
        g
    }
}

fn turn(a: Point, b: Point, c: Point, [i, j]: [usize; 2]) -> f64 {
    (b[i] - a[i]) * (c[j] - a[j]) - (b[j] - a[j]) * (c[i] - a[i])
}

// Project away the largest normal component. Form the 2D convex hull but
// retain the original edge intersections so tilted tapes use 3D distances.
fn hull(mut hits: Vec<Hit>, n: Point) -> Option<Vec<Hit>> {
    let [x, y, z] = n.map(f64::abs);
    let axes = if x >= y && x >= z {
        [1, 2]
    } else if y >= z {
        [0, 2]
    } else {
        [0, 1]
    };
    let [i, j] = axes;
    hits.sort_by(|a, b| a.p[i].total_cmp(&b.p[i]).then(a.p[j].total_cmp(&b.p[j])));
    hits.dedup_by(|a, b| a.p[i] == b.p[i] && a.p[j] == b.p[j]);
    if hits.len() < 3 {
        return None;
    }
    let mut path: Vec<Hit> = Vec::with_capacity(hits.len() + 1);
    for _ in 0..2 {
        let start = path.len();
        for &hit in &hits {
            while path.len() >= start + 2 {
                let k = path.len();
                if turn(path[k - 2].p, path[k - 1].p, hit.p, axes) > 0. {
                    break;
                }
                path.pop();
            }
            path.push(hit);
        }
        path.pop();
        hits.reverse();
    }
    (path.len() >= 3).then_some(path)
}

fn cut(v: &[Point], edges: &[Edge], plane: Plane) -> Option<Section> {
    let normal = plane.normal;
    let offset = dot(normal, plane.origin);
    let mut hits = Vec::new();
    for &edge in edges {
        let [a, b] = edge.map(|i| v[usize::from(i)]);
        let da = dot(a, normal) - offset;
        let db = dot(b, normal) - offset;
        if (da < 0.) == (db < 0.) {
            continue;
        }
        let t = da / (da - db);
        hits.push(Hit {
            p: std::array::from_fn(|k| a[k] + t * (b[k] - a[k])),
            edge,
            t,
        });
    }
    let path = hull(hits, normal)?;
    let mut prev = path.last()?.p;
    let mut perimeter = 0.;
    for hit in &path {
        perimeter += length(diff(hit.p, prev));
        prev = hit.p;
    }
    Some(Section {
        plane,
        path,
        perimeter,
    })
}

const UP: Point = [0., 1., 0.];

// The four horizontal bands, neck and six left limb sites match gnm_measure.py.
const BANDS: [(Joint, Joint, f64, f64, bool); 5] = [
    (Spine3, Neck, -0.10, 0.33, true),
    (Spine1, Spine3, 0.125, 0.125, false),
    (Hips, Spine1, -0.55, 0.60, true),
    (Spine1, Spine3, 0.125, 0.76, false),
    (Neck, Head, 0.46, 0.72, false),
];
const LIMBS: [(Joint, Joint, f64); 6] = [
    (Leg, Knee, 0.44),
    (Knee, Foot, 0.31),
    (Arm, Elbow, 0.51),
    (Elbow, Hand, 0.29),
    (Knee, Foot, 0.80),
    (Elbow, Hand, 0.94),
];
pub const LENGTHS: [(Joint, Joint); 5] = [
    (Arm, Elbow),
    (Elbow, Hand),
    (Leg, Knee),
    (Knee, Foot),
    (Arm, RightArm),
];

fn between(a: Point, b: Point, t: f64) -> Point {
    std::array::from_fn(|k| (1. - t) * a[k] + t * b[k])
}

pub fn band(m: &Model, v: &[Point], j: &[Point], site: usize) -> Vec<Section> {
    let (from, to, lo, hi, maximum) = BANDS[site];
    let (a, b) = (j[m.jid(from)], j[m.jid(to)]);
    let oblique = matches!(from, Neck);
    let normal = if oblique { diff(b, a) } else { UP };
    let edges: &[Edge] = if oblique { &m.neck } else { &m.torso };
    let bottom = dot(between(a, b, lo), normal);
    let top = dot(between(a, b, hi), normal);
    let edges: Vec<Edge> = edges
        .iter()
        .copied()
        .filter(|e| {
            let [y0, y1] = e.map(|i| dot(v[usize::from(i)], normal));
            y0.max(y1) >= bottom && y0.min(y1) <= top
        })
        .collect();
    let count = if lo == hi { 1 } else { 13 };
    let mut sections: Vec<_> = (0..count)
        .filter_map(|i| {
            let t = if i == 12 {
                hi
            } else {
                lo + ((hi - lo) / 12.) * i as f64
            };
            cut(
                v,
                &edges,
                Plane {
                    origin: between(a, b, t),
                    normal,
                    anchor: (m.jid(from), m.jid(to), t),
                    oblique,
                },
            )
        })
        .collect();
    sections.sort_by(|a, b| {
        let ord = a.perimeter.total_cmp(&b.perimeter);
        if maximum { ord.reverse() } else { ord }
    });
    sections
}

pub fn limb(m: &Model, v: &[Point], j: &[Point], site: usize) -> Option<Section> {
    let (from, to, t) = LIMBS[site - 5];
    let (a, b) = (j[m.jid(from)], j[m.jid(to)]);
    let edges: &[Edge] = if matches!(site, 5 | 6 | 9) {
        &m.leg
    } else {
        &m.arm
    };
    cut(
        v,
        edges,
        Plane {
            origin: between(a, b, t),
            normal: diff(b, a),
            anchor: (m.jid(from), m.jid(to), t),
            oblique: true,
        },
    )
}

pub fn measure(m: &Model, v: &[Point], j: &[Point], out: &mut Vec<f64>) -> Option<()> {
    let mut tapes = Vec::with_capacity(11);
    for site in 0..5 {
        tapes.push(band(m, v, j, site).into_iter().next()?);
    }
    // Public order for the last six is thigh, calf, bicep, forearm, ankle, wrist.
    for site in 5..11 {
        tapes.push(limb(m, v, j, site)?);
    }
    out.extend(tapes.iter().map(|s| s.perimeter));
    let (mut low, mut high) = (f64::INFINITY, f64::NEG_INFINITY);
    for p in v {
        low = low.min(p[1]);
        high = high.max(p[1]);
    }
    let [upper, forearm, thigh, shin, shoulder] =
        LENGTHS.map(|(a, b)| length(diff(j[m.jid(a)], j[m.jid(b)])));
    let crotch = v[m.crotch_index(v)][1] - low;
    out.extend([
        high - low,
        upper,
        forearm,
        thigh,
        shin,
        upper + forearm,
        shoulder,
        crotch,
    ]);
    let top = between(j[m.jid(Spine3)], j[m.jid(Neck)], BANDS[0].3)[1];
    let bottom = (crotch + 0.005).max(tapes[2].plane.origin[1] - 0.04);
    out.extend([bottom, top]);
    for tape in tapes {
        out.push(tape.path.len() as f64);
        for hit in tape.path {
            out.extend(hit.p);
        }
    }
    Some(())
}

/// Torso-only, horizontal tapes on the Python viewer's 5 mm grid.
/// This is a read-only scan of the finished mesh, outside the optimizer.
pub fn torso_profile(
    v: &[Point],
    edges: &[Edge],
    bottom: f64,
    top: f64,
    out: &mut Vec<f64>,
) -> Option<()> {
    if !(0.0..=3.0).contains(&bottom) || !(bottom..=3.0).contains(&top) {
        return None;
    }
    let first = (bottom * 200.).ceil() as u32;
    let last = (top * 200.).floor() as u32;
    for step in first..=last {
        let plane = Plane {
            origin: [0., f64::from(step) / 200., 0.],
            normal: UP,
            anchor: (0, 0, 0.),
            oblique: false,
        };
        let section = cut(v, edges, plane)?;
        let span = |axis: usize| {
            let (mut lo, mut hi) = (f64::INFINITY, f64::NEG_INFINITY);
            for hit in &section.path {
                lo = lo.min(hit.p[axis]);
                hi = hi.max(hit.p[axis]);
            }
            (hi - lo) * 100.
        };
        out.extend([
            f64::from(step) * 0.5,
            section.perimeter * 100.,
            span(0),
            span(2),
            section.path.len() as f64,
        ]);
        for hit in section.path {
            out.extend([hit.p[0], hit.p[2]]);
        }
    }
    Some(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn torso_samples_only_full_steps_inside_the_bounds() {
        let mut v = vec![];
        for x in [-0.2, 0.2] {
            for z in [-0.1, 0.1] {
                v.extend([[x, 0., z], [x, 2., z]]);
            }
        }
        let edges = [[0, 1], [2, 3], [4, 5], [6, 7]];
        let mut rows = vec![];
        torso_profile(&v, &edges, 0.801, 0.812, &mut rows).unwrap();
        assert_eq!(rows.len(), 26);
        assert!((rows[1] - 120.).abs() < 1e-10);
        assert_eq!(rows[0], 80.5);
        assert_eq!(rows[13], 81.);
        assert_eq!(&rows[2..5], &[40., 20., 4.]);
        assert!(torso_profile(&v, &edges, 0.3, f64::INFINITY, &mut rows).is_none());
    }
    #[test]
    fn tilted_tape_excludes_interior_and_duplicate_hits() {
        let v = [
            [0., 0., -1.],
            [0., 0., 1.],
            [0., 1., 0.],
            [0., 1., 2.],
            [2., 1., 0.],
            [2., 1., 2.],
            [2., 0., -1.],
            [2., 0., 1.],
            [1., 0.5, 0.],
            [1., 0.5, 1.],
        ];
        let edges = [[0, 1], [2, 3], [4, 5], [6, 7], [8, 9], [0, 1]];
        let s = cut(
            &v,
            &edges,
            Plane {
                origin: [0.; 3],
                normal: [0., -1., 1.],
                anchor: (0, 1, 0.5),
                oblique: true,
            },
        )
        .unwrap();
        assert_eq!(s.path.len(), 4);
        assert!((s.perimeter - 4. - 2. * 2f64.sqrt()).abs() < 1e-12);
    }

    #[test]
    fn plane_vertex_belongs_to_upper_half_and_empty_cut_is_safe() {
        let v = [
            [0., -1., 0.],
            [0., 0., 0.],
            [0., 1., 0.],
            [1., -1., 0.],
            [1., 1., 0.],
            [0., -1., 1.],
            [0., 1., 1.],
        ];
        let edges = [[0, 1], [1, 2], [3, 4], [5, 6]];
        let s = cut(
            &v,
            &edges,
            Plane {
                origin: [0.; 3],
                normal: UP,
                anchor: (0, 1, 0.5),
                oblique: false,
            },
        )
        .unwrap();
        assert_eq!(s.path.len(), 3);
        assert_eq!(s.path[0].edge, [0, 1]);
        assert_eq!(s.path[0].t, 1.);
        assert!(
            cut(
                &v,
                &edges,
                Plane {
                    origin: [0., 2., 0.],
                    normal: UP,
                    anchor: (0, 1, 0.5),
                    oblique: false,
                }
            )
            .is_none()
        );
    }
}
