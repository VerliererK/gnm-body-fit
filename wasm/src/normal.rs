//! Damped normal equations for the 115 shape and four camera variables.
//! Only store the lower triangle and update it one weighted residual at a time.

use super::{Failure, P};

pub const D: usize = P + 4;
pub type Vector = [f64; D];

pub struct System {
    matrix: Vec<Vector>,
    rhs: Vector,
    pub cost: f64,
}

impl System {
    pub fn new() -> Self {
        Self {
            matrix: vec![[0.; D]; D],
            rhs: [0.; D],
            cost: 0.,
        }
    }

    pub fn add<const N: usize>(&mut self, value: f64, mut jac: [f64; N], sigma: f64, robust: bool) {
        let mut r = value / sigma;
        let scale = if robust && r.abs() > 1.7 {
            (1.7 / r.abs()).sqrt()
        } else {
            1.
        };
        r *= scale;
        self.cost += r * r;
        for x in &mut jac {
            *x = (*x / sigma) * scale;
        }
        for (i, &w) in jac.iter().enumerate() {
            if w == 0. {
                continue;
            }
            self.rhs[i] -= w * r;
            let row = &mut self.matrix[i];
            for k in 0..=i {
                row[k] += w * jac[k];
            }
        }
    }

    pub fn prior(&mut self, x: &Vector) {
        for (i, &value) in x.iter().enumerate() {
            let sigma = if i == 0 {
                3.
            } else if i >= P {
                [0.018, 0.013][(i - P) % 2]
            } else {
                1.
            };
            let r = value / sigma;
            self.cost += r * r;
            self.rhs[i] -= r / sigma;
            self.matrix[i][i] += 1. / (sigma * sigma);
        }
    }

    fn element(&self, i: usize, j: usize) -> f64 {
        self.matrix[i.max(j)][i.min(j)]
    }

    // The prior and damping keep the free submatrix positive definite.
    // Solve by Cholesky after subtracting the fixed directions from the RHS.
    fn solve(&self, free: &[bool; D], delta: &mut Vector) -> Result<(), Failure> {
        let rows: Vec<_> = (0..D).filter(|&i| free[i]).collect();
        let fixed: Vec<_> = (0..D).filter(|&i| !free[i]).collect();
        let mut l = vec![[0.; D]; rows.len()];
        for (i, &a) in rows.iter().enumerate() {
            let mut rhs = self.rhs[a];
            for &b in &fixed {
                rhs -= self.element(a, b) * delta[b];
            }
            for (j, &b) in rows[..=i].iter().enumerate() {
                let mut v = self.element(a, b);
                for k in 0..j {
                    v -= l[i][k] * l[j][k];
                }
                if j == i {
                    if v <= 0. || !v.is_finite() {
                        return Err(Failure::Fit);
                    }
                    l[i][i] = v.sqrt();
                    delta[a] = rhs / l[i][i];
                } else {
                    l[i][j] = v / l[j][j];
                    rhs -= l[i][j] * delta[b];
                }
            }
        }
        for (i, &a) in rows.iter().enumerate().rev() {
            for j in i + 1..rows.len() {
                delta[a] -= l[j][i] * delta[rows[j]];
            }
            delta[a] /= l[i][i];
        }
        Ok(())
    }

    pub fn step(&mut self, x: &Vector, bounds: &Vector, damping: f64) -> Result<Vector, Failure> {
        for (i, row) in self.matrix.iter_mut().enumerate() {
            row[i] += damping;
        }
        let mut delta = [0.; D];
        let mut free = [true; D];
        self.solve(&free, &mut delta)?;
        for _ in 0..6 {
            let mut hit = false;
            for i in 0..D {
                let v = x[i] + delta[i];
                if free[i] && v.abs() > bounds[i] {
                    free[i] = false;
                    hit = true;
                    delta[i] = v.signum() * bounds[i] - x[i];
                }
            }
            if !hit {
                break;
            }
            self.solve(&free, &mut delta)?;
        }
        Ok(delta)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn active_bound_recomputes_other_direction() {
        let mut s = System::new();
        s.add(-8., [1., 1.], 1., false);
        let mut bounds = [100.; D];
        bounds[0] = 1.;
        // With damping one, the unconstrained solution is (8/3, 8/3).
        // Fixing the first coordinate to one leaves 2*x1 = 7.
        let dx = s.step(&[0.; D], &bounds, 1.).unwrap();
        assert_eq!(dx[0], 1.);
        assert!((dx[1] - 3.5).abs() < 1e-12);
    }
    #[test]
    fn robust_cost_is_linear_above_threshold() {
        let mut s = System::new();
        s.add(0.2, [1.], 0.02, true);
        assert!((s.cost - 17.).abs() < 1e-12);
    }
}
