//! One input buffer and two profiles per instance. The browser can review a
//! single mask, then run the pair checks before offering a fit.
use super::{
    Failure, RESULT,
    profile::{Observations, Profile},
};
use std::cell::RefCell;

thread_local! {
    static MASK: RefCell<Vec<u8>> = const { RefCell::new(Vec::new()) };
    static VIEWS: RefCell<[Option<Profile>;2]> = const { RefCell::new([None,None]) };
}

#[unsafe(no_mangle)]
pub extern "C" fn mask_buffer(size: usize) -> *mut u8 {
    if size > 4 * 1024 * 1024 || size == 0 {
        return std::ptr::null_mut();
    }
    MASK.with_borrow_mut(|mask| {
        mask.resize(size, 0);
        mask.as_mut_ptr()
    })
}

fn report(build: impl FnOnce(&mut Vec<f64>) -> Result<(), Failure>) -> i32 {
    RESULT.with_borrow_mut(|result| {
        result.clear();
        match build(result) {
            Ok(()) => result.len() as i32,
            Err(reason) => -(reason as i32),
        }
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn read_mask(slot: usize, width: usize, height: usize) -> i32 {
    report(|out| {
        VIEWS.with_borrow_mut(|views| {
            let view = views.get_mut(slot).ok_or(Failure::Mask)?;
            *view = None;
            let p = MASK.with_borrow_mut(|mask| Profile::read(mask, width, height, slot == 1))?;
            out.extend([
                p.height as f64,
                p.top as f64,
                p.left,
                p.facing,
                p.flags as f64,
                p.direction() as u8 as f64,
            ]);
            for rows in [&p.width, &p.span, &p.total, &p.centre, &p.count] {
                out.extend(rows);
            }
            *view = Some(p);
            Ok(())
        })
    })
}

fn with_pair(visit: impl FnOnce(&Observations, &mut Vec<f64>) -> Result<(), Failure>) -> i32 {
    report(|out| {
        VIEWS.with_borrow(|views| {
            let [Some(front), Some(side)] = views else {
                return Err(Failure::NoPair);
            };
            let obs = Observations::new(front, side)?;
            visit(&obs, out)
        })
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn observe() -> i32 {
    with_pair(|obs, out| {
        out.extend([
            obs.flags as f64,
            obs.shoulder,
            obs.crotch.unwrap_or(0.),
            obs.arm.unwrap_or(0.),
        ]);
        out.extend(&obs.trunk);
        out.extend(&obs.depth);
        out.extend(obs.reliable.map(f64::from));
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn torso_profile(bottom: f64, top: f64) -> i32 {
    use super::{MODEL, OUTPUT, V, measure};
    report(|out| {
        MODEL.with_borrow(|model| {
            OUTPUT.with_borrow(|coords| {
                let v = &coords.as_chunks::<3>().0[..V];
                measure::torso_profile(v, &model.torso, bottom, top, out).ok_or(Failure::Section)
            })
        })
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn descriptors() -> i32 {
    with_pair(|obs, out| {
        let (full, compact) = crate::features::descriptors(obs);
        out.extend(full);
        out.extend(compact);
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn predict_targets(height_cm: f64, weight_kg: f64, geometry: bool) -> i32 {
    with_pair(|obs, out| {
        let weight = (weight_kg != 0.).then_some(weight_kg);
        crate::predict::predict(obs, height_cm / 100., weight, geometry)?.write(out);
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn fit_body(height_cm: f64, weight_kg: f64, geometry: bool) -> i32 {
    use super::{MODEL, OUTPUT, V, X, measure, solver};
    let weight = (weight_kg != 0.).then_some(weight_kg);
    let height = height_cm / 100.;
    with_pair(|obs, out| {
        let prediction = crate::predict::predict(obs, height, weight, geometry)?;
        MODEL.with_borrow(|m| {
            OUTPUT.with_borrow_mut(|coords| {
                let fit = solver::fit(m, obs, height, weight, &prediction, coords)?;
                X.with_borrow_mut(|x| *x = fit.shape);
                out.extend([fit.flags as f64, fit.steps as f64]);
                out.extend(fit.diagnostics.map(|x| x.unwrap_or(-1.)));
                out.extend(fit.cameras);
                prediction.write(out);
                let start = out.len();
                let (v, j) = coords.as_chunks::<3>().0.split_at(V);
                measure::measure(m, v, j, out).ok_or(Failure::Section)?;
                if let Some(t) = prediction.targets
                    && (0..3).any(|i| (out[start + i] - t[i]).abs() > 0.02)
                {
                    out[0] = (fit.flags | solver::CONFLICT) as f64;
                }
                crate::projection::overlay(m, obs, v, height, &fit, out);
                Ok(())
            })
        })
    })
}
