//! Bottom-to-top samples of a binary silhouette. All widths and distances
//! are fractions of standing height. See gnm_photos.py and gnm_observations.py.

use super::Failure;
use std::array::from_fn;

pub const ROWS: usize = 200;
pub type Rows = [f64; ROWS];
pub const SMALL: u32 = 1;
pub const CROPPED: u32 = 1 << 1;
pub const EDGES: u32 = 1 << 2;
pub const MULTIPLE: u32 = 1 << 3;
pub const ARMS: u32 = 1 << 4;
pub const RAISED: u32 = 1 << 5;
pub const STANCE: u32 = 1 << 6;
pub const SIDE_POSE: u32 = 1 << 7;
pub const SIDE_GAP: u32 = 1 << 8;
pub const ORDER: u32 = 1 << 9;
pub const ALIGNMENT: u32 = 1 << 10;
const BELT: std::ops::Range<usize> = 104..132;

pub fn level(i: usize) -> f64 {
    (i as f64 + 0.5) / ROWS as f64
}

pub fn mean(values: &[f64]) -> f64 {
    values.iter().sum::<f64>() / values.len() as f64
}
pub fn min(values: &[f64]) -> f64 {
    values.iter().copied().fold(f64::INFINITY, f64::min)
}
pub fn max(values: &[f64]) -> f64 {
    values.iter().copied().fold(f64::NEG_INFINITY, f64::max)
}
pub fn quantile(values: &[f64], q: f64) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_unstable_by(f64::total_cmp);
    let t = (values.len() - 1) as f64 * q;
    let i = t as usize;
    sorted[i] + (t - i as f64) * (sorted[t.ceil() as usize] - sorted[i])
}
pub fn median(values: &[f64]) -> f64 {
    quantile(values, 0.5)
}
fn fraction(values: &[f64], limit: f64) -> f64 {
    values.iter().filter(|v| **v >= limit).count() as f64 / values.len() as f64
}

fn reflect(i: isize, n: usize) -> usize {
    if i < 0 {
        (-1 - i) as usize
    } else if i as usize >= n {
        2 * n - i as usize - 1
    } else {
        i as usize
    }
}

// Half kernels for scipy.ndimage.gaussian_filter1d, truncate=4, reflect.
// Sum opposite samples together, preserving symmetry at constant plateaus.
pub fn gaussian(x: &Rows, sigma: f64) -> Rows {
    let radius = (4. * sigma + 0.5) as usize;
    let scale = -0.5 / (sigma * sigma);
    let mut kernel: Vec<_> = (0..=radius)
        .map(|i| (scale * (i * i) as f64).exp())
        .collect();
    let sum = kernel[0] + 2. * kernel[1..].iter().sum::<f64>();
    for w in &mut kernel {
        *w /= sum;
    }
    from_fn(|i| {
        let mut value = x[i] * kernel[0];
        for (d, &weight) in kernel.iter().enumerate().skip(1).rev() {
            value += weight
                * (x[reflect(i as isize - d as isize, ROWS)] + x[reflect((i + d) as isize, ROWS)]);
        }
        value
    })
}

fn median3(x: &Rows) -> Rows {
    from_fn(|i| {
        let (a, b, c) = (x[i.saturating_sub(1)], x[i], x[(i + 1).min(ROWS - 1)]);
        a.min(b).max(c.min(a.max(b)))
    })
}

fn smooth(x: &Rows) -> Rows {
    gaussian(&median3(x), 1.)
}

fn interpolate(x: &mut Rows, valid: &[bool; ROWS]) {
    let Some(mut a) = valid.iter().position(|&v| v) else {
        return;
    };
    let first = x[a];
    x[..a].fill(first);
    for b in (a + 1..ROWS).filter(|&i| valid[i]) {
        if b > a + 1 {
            let slope = (x[b] - x[a]) / (level(b) - level(a));
            for i in a + 1..b {
                x[i] = x[a] + (level(i) - level(a)) * slope;
            }
        }
        a = b;
    }
    let last = x[a];
    x[a + 1..].fill(last);
}

// Flood entire runs rather than allocating an image-sized component label array.
// One pixel of overlap on either side includes diagonal neighbours.
fn flood(
    pixels: &mut [u8],
    w: usize,
    seed: usize,
    from: u8,
    to: u8,
    stack: &mut Vec<usize>,
) -> usize {
    let mut area = 0;
    stack.push(seed);
    while let Some(i) = stack.pop() {
        if pixels[i] != from {
            continue;
        }
        let row = (i / w) * w;
        let (mut left, mut right) = (i, i + 1);
        while left > row && pixels[left - 1] == from {
            left -= 1;
        }
        while right < row + w && pixels[right] == from {
            right += 1;
        }
        pixels[left..right].fill(to);
        area += right - left;
        let lo = left.saturating_sub(row + 1);
        let hi = (right - row + 1).min(w);
        for y in [row.wrapping_sub(w), row + w] {
            if y >= pixels.len() {
                continue;
            }
            let mut inside = false;
            for x in lo..hi {
                let hit = pixels[y + x] == from;
                if hit && !inside {
                    stack.push(y + x);
                }
                inside = hit;
            }
        }
    }
    area
}

fn clean(pixels: &mut [u8], w: usize) -> Result<u32, Failure> {
    let (mut best, mut second, mut seed) = (0, 0, 0);
    let mut queue = Vec::new();
    for x in pixels.iter_mut() {
        *x = u8::from(*x != 0);
    }
    for i in 0..pixels.len() {
        if pixels[i] != 1 {
            continue;
        }
        let area = flood(pixels, w, i, 1, 2, &mut queue);
        if area > best {
            second = best;
            best = area;
            seed = i;
        } else {
            second = second.max(area);
        }
    }
    if best == 0 {
        return Err(Failure::Empty);
    }
    let fraction = best as f64 / pixels.len() as f64;
    if !(0.004..=0.85).contains(&fraction) {
        return Err(Failure::Area);
    }
    flood(pixels, w, seed, 2, 1, &mut queue);
    for x in pixels.iter_mut() {
        *x = u8::from(*x == 1);
    }
    Ok(if 5 * second > best { MULTIPLE } else { 0 })
}

fn close_line(src: &[u8], dst: &mut [u8], tmp: &mut [u8], size: usize) {
    if size == 1 {
        dst.copy_from_slice(src);
        return;
    }
    // For even kernels dilation has origin -1 and erosion has origin 0.
    for (i, out) in tmp.iter_mut().enumerate() {
        let start = i as isize - ((size - 1) / 2) as isize;
        *out = u8::from((0..size).any(|d| src[reflect(start + d as isize, src.len())] != 0));
    }
    for (i, out) in dst.iter_mut().enumerate() {
        let start = i as isize - (size / 2) as isize;
        *out = u8::from((0..size).all(|d| tmp[reflect(start + d as isize, src.len())] != 0));
    }
}

#[derive(Clone)]
pub struct Profile {
    pub width: Rows,
    pub span: Rows,
    pub total: Rows,
    pub centre: Rows,
    pub count: Rows,
    pub height: usize,
    pub top: usize,
    pub left: f64,
    pub facing: f64,
    pub flags: u32,
}

#[derive(PartialEq, Eq, Debug, Clone, Copy)]
pub enum Direction {
    Ambiguous,
    Front,
    Side,
}

impl Profile {
    pub fn read(pixels: &mut [u8], w: usize, h: usize, side: bool) -> Result<Self, Failure> {
        if w < 16 || h < 16 || w > 4096 || h > 4096 || w * h != pixels.len() {
            return Err(Failure::Mask);
        }
        let mut flags = clean(pixels, w)?;
        let minimum = ((h as f64 * 0.003).round_ties_even() as usize).max(2);
        let mut valid_rows = Vec::new();
        for (i, row) in pixels.chunks_exact(w).enumerate() {
            if row.iter().filter(|&&x| x != 0).take(minimum).count() == minimum {
                valid_rows.push(i);
            }
            if row[0] | row[1] | row[w - 2] | row[w - 1] != 0 {
                flags |= EDGES;
            }
        }
        if valid_rows.len() < 60 {
            return Err(Failure::Small);
        }
        let top = valid_rows[0];
        let bottom = *valid_rows.last().unwrap();
        let height = bottom - top + 1;
        if height < 250 || (height as f64) < h as f64 * 0.35 {
            flags |= SMALL;
        }
        if top < 2 || bottom >= h - 2 {
            flags |= CROPPED;
        }
        let gap = ((height as f64 * 0.004).round_ties_even() as usize).max(1);
        let minimum = (height / 200).max(1);
        let mut tmp = vec![0; w];
        let mut line = vec![0; w];
        let mut width = [0.; ROWS];
        let mut span = [0.; ROWS];
        let mut total = [0.; ROWS];
        let mut centre = [0.; ROWS];
        let mut count = [0.; ROWS];
        let mut valid = [false; ROWS];
        for i in 0..ROWS {
            let row = bottom - (level(i) * height as f64) as usize;
            close_line(&pixels[row * w..row * w + w], &mut line, &mut tmp, gap);
            let (mut left, mut right) = (w, 0);
            let mut x = 0;
            while x < w {
                if line[x] == 0 {
                    x += 1;
                    continue;
                }
                let start = x;
                while x < w && line[x] != 0 {
                    x += 1;
                }
                let size = x - start;
                if size < minimum {
                    continue;
                }
                left = left.min(start);
                right = x;
                count[i] += 1.;
                total[i] += size as f64;
                if size as f64 >= width[i] {
                    width[i] = size as f64;
                    centre[i] = (x + start) as f64 * 0.5;
                }
            }
            if right > left {
                span[i] = (right - left) as f64;
                valid[i] = true;
            }
        }
        if valid.iter().filter(|&&ok| ok).count() < 150 {
            return Err(Failure::Missing);
        }
        for values in [&mut width, &mut span, &mut total, &mut centre] {
            interpolate(values, &valid);
            for x in values {
                *x /= height as f64;
            }
        }
        let origin = median(&centre[105..150]);
        for x in &mut centre {
            *x -= origin;
        }
        let mut toes = median(&centre[1..7]) - median(&centre[13..22]);
        if toes.abs() < 0.009 {
            toes = median(&centre[175..185]) - median(&centre[162..168]);
        }
        if !(0.045..=0.95).contains(&median(&span[100..135]))
            || max(&span) - min(&span) < 0.018
            || median(&width[175..192]) > 0.42
        {
            return Err(Failure::Torso);
        }
        if side {
            if median(&width[BELT]) > 0.26 || median(&span[BELT]) > 0.32 {
                flags |= SIDE_POSE;
            }
            if fraction(&count[BELT], 2.) > 0.3 {
                flags |= SIDE_GAP;
            }
        } else {
            if fraction(&median3(&count)[BELT], 3.) < 0.40 {
                flags |= if max(&span[146..186]) > 0.42 {
                    RAISED
                } else {
                    ARMS
                };
            }
            if fraction(&count[30..68], 2.) < 0.4 {
                flags |= STANCE;
            }
        }
        Ok(Self {
            width,
            span,
            total,
            centre,
            count,
            height,
            top,
            left: origin * height as f64,
            facing: if toes >= 0. { 1. } else { -1. },
            flags,
        })
    }

    pub fn arms(&self) -> Rows {
        from_fn(|i| (self.total[i] - self.width[i]).max(0.))
    }

    pub fn direction(&self) -> Direction {
        let legs = fraction(&self.count[24..69], 2.);
        let arms = fraction(&self.count[99..132], 3.);
        let span = median(&self.span[100..132]);
        if legs >= 0.55 && arms > 0.5 && span > 0.26 {
            Direction::Front
        } else if legs <= 0.3 && arms < 0.1 && span < 0.21 {
            Direction::Side
        } else {
            Direction::Ambiguous
        }
    }
}

pub struct Observations<'a> {
    pub front: &'a Profile,
    pub side: &'a Profile,
    pub trunk: Rows,
    pub depth: Rows,
    pub reliable: [bool; ROWS],
    pub shoulder: f64,
    pub crotch: Option<f64>,
    pub arm: Option<f64>,
    pub flags: u32,
}

fn arm_width(front: &Profile, reliable: &[bool; ROWS]) -> Option<f64> {
    let rows: Vec<_> = (124..147).filter(|&i| reliable[i]).collect();
    if rows.len() < 5 {
        return None;
    }
    let arms = front.arms();
    let y = rows.iter().map(|&i| level(i)).sum::<f64>() / rows.len() as f64;
    let mut cov = 0.;
    let mut variance = 0.;
    let mut diameters = Vec::with_capacity(rows.len());
    for i in rows {
        let dy = level(i) - y;
        cov += dy * (front.span[i] - arms[i] * 0.5) * 0.5;
        variance += dy * dy;
        diameters.push(arms[i]);
    }
    let slope = (cov / variance).clamp(-1.4, 0.);
    let d = median(&diameters) * 0.5 / (1. + slope * slope).sqrt();
    (d > 0.025 && d < 0.12).then_some(d)
}

impl<'a> Observations<'a> {
    pub fn new(f: &'a Profile, s: &'a Profile) -> Result<Self, Failure> {
        let mut flags = f.flags | s.flags;
        if median(&f.span[BELT]) < 0.85 * median(&s.span[BELT]) {
            flags |= ORDER;
        }
        let distance = |x: &Rows, y: &Rows| {
            x.iter().zip(y).map(|(a, b)| (a - b).abs()).sum::<f64>() / ROWS as f64
        };
        if distance(&f.span, &s.span) < 0.004 && distance(&f.total, &s.total) < 0.004 {
            return Err(Failure::Duplicate);
        }
        use Direction::*;
        match (f.direction(), s.direction()) {
            (Front, Front) => return Err(Failure::TwoFront),
            (Side, Side) => return Err(Failure::TwoSide),
            (Side, Front) => return Err(Failure::Swapped),
            _ if flags & ORDER != 0 && flags & SIDE_POSE != 0 => return Err(Failure::Swapped),
            _ => {}
        }
        // Non-blocking stance review from gnm_capture_check.check_alignment.
        let excess: Vec<_> = (34..71).map(|i| 2. * s.total[i] - f.total[i]).collect();
        if flags & STANCE == 0 && quantile(&excess, 0.2) > 0.05 {
            flags |= ALIGNMENT;
        }
        let fw = median3(&f.width);
        let gap = median3(&f.count).map(|c| c >= 3.);
        let mut reliable: [bool; ROWS] = from_fn(|i| gap[i] && fw[i] > 0.09 && fw[i] < 0.34);
        let span = smooth(&f.span);
        let neck = (152..176)
            .min_by(|&a, &b| (span[a + 1] - span[a - 1]).total_cmp(&(span[b + 1] - span[b - 1])))
            .unwrap();
        let shoulder = level(neck) - 0.024;
        let high = (2..ROWS - 2).rev().find(|&i| {
            (i - 2..=i + 2)
                .filter(|&k| {
                    (60..106).contains(&k) && f.count[k] >= 2. && fw[k] < 0.74 * f.total[k]
                })
                .count()
                >= 3
        });
        let crotch = high
            .map(level)
            .filter(|&y| y > 0.37 && y < 0.51)
            .map(|y| y + 0.0025);
        let arm = arm_width(f, &reliable);
        let visible: Vec<_> = BELT.filter(|&i| reliable[i]).map(|i| fw[i]).collect();
        let typical = if visible.is_empty() {
            quantile(&fw[BELT], 0.25)
        } else {
            median(&visible)
        };
        for i in 0..ROWS {
            reliable[i] |= fw[i] < 1.13 * typical && fw[i] > 0.63 * typical && level(i) < 0.70;
            reliable[i] &= (0.445..=0.76).contains(&level(i));
        }
        let depth = smooth(&s.width);
        if !reliable.iter().any(|&ok| ok) && flags & (ARMS | RAISED) == 0 {
            flags |= ARMS;
        }
        let mut torso = fw;
        if flags & RAISED != 0 {
            for i in 0..ROWS {
                reliable[i] = (0.46..=0.72).contains(&level(i)) && fw[i] > 0.08 && fw[i] < 0.35;
                torso[i] = fw[i].clamp(0.08, 0.35);
            }
        } else if flags & ARMS != 0 {
            let diameter = (0.055 * median(&depth[116..136]) / 0.14).clamp(0.038, 0.077);
            for i in 0..ROWS {
                reliable[i] &= gap[i];
                let lost = if gap[i] {
                    0.
                } else if f.count[i] == 2. {
                    1.
                } else {
                    2.
                };
                torso[i] -= lost * diameter * ((level(i) - 0.4) / 0.13).clamp(0., 1.);
                torso[i] = torso[i].max(0.94 * depth[i].min(0.23)).clamp(0.105, 0.305);
            }
        } else {
            interpolate(&mut torso, &reliable);
        }
        Ok(Self {
            front: f,
            side: s,
            trunk: smooth(&torso),
            depth,
            reliable,
            shoulder,
            crotch,
            arm,
            flags,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn keeps_diagonal_contact_and_flags_second_person() {
        let mut pixels = vec![0; 16 * 16];
        for i in 1..12 {
            pixels[i * 16 + i] = 255;
        }
        for i in 1..5 {
            pixels[14 * 16 + i] = 255;
        }
        assert_eq!(clean(&mut pixels, 16), Ok(MULTIPLE));
        assert_eq!(pixels.iter().map(|&x| x as usize).sum::<usize>(), 11);
    }
    #[test]
    fn even_closing_preserves_the_position_of_a_thin_run() {
        let x = [0, 0, 1, 1, 0, 1, 1, 0, 0, 1, 0, 0];
        let mut dst = [0; 12];
        close_line(&x, &mut dst, &mut [0; 12], 2);
        assert_eq!(dst, [0, 0, 1, 1, 1, 1, 1, 0, 0, 1, 0, 0]);
    }
    #[test]
    fn reflected_median_interpolation_and_normals() {
        let mut x = from_fn(|i| i as f64);
        let mut valid = [true; ROWS];
        valid[0] = false;
        valid[20..23].fill(false);
        x[20..23].fill(0.);
        interpolate(&mut x, &valid);
        assert_eq!(x[0], 1.);
        assert!((x[21] - 21.).abs() < 1e-12);
        assert!((smooth(&x)[50] - 50.).abs() < 1e-12);
        assert!((median3(&x)[199] - 199.).abs() < 1e-12);
    }
}
