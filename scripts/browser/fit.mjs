import { asset, serve } from './worker.mjs';
import { assets } from './assets.mjs';
import { createEngine } from './mesh.mjs';

let engine, body, calibrated = false;

async function start(progress) {
    if (engine) return;
    const bytes = await asset('simd', progress);
    engine = await createEngine(WebAssembly.validate(bytes) ? bytes : await asset('scalar', progress));
}

async function load(progress) {
    if (!calibrated) {
        await engine.loadCalibration(await asset('calibration', progress, false), assets.calibration.sha256);
        calibrated = true;
    }
    if (!body) body = await engine.loadModel(await asset('body', progress, false), assets.body.sha256);
}

serve(async (command, data, progress) => {
    await start(progress);
    if (command === 'profile') {
        const { view, width, height, mask } = data;
        const p = engine.setMask(view, width, height, mask);
        return [p, [p.mask.buffer]];
    }
    // Use a fresh copy for every pair. A retake, edit or swap must never fit
    // an earlier photo that happened to be in a WASM slot.
    for (const view of ['front', 'side']) {
        const { width, height, mask } = data[view];
        engine.setMask(view, width, height, mask);
    }
    const observation = engine.observe();
    if (command === 'observe') return [{ flags: observation.flags }];
    await load(progress);
    progress('fitting');
    const fit = body.fit(data.height, data.weight);
    const result = {
        values: fit.values, paths: fit.paths, bounds: fit.bounds, flags: fit.flags,
        steps: fit.steps, residual: fit.residual_mm, cameras: fit.cameras,
        calibrated: fit.score !== null, vertices: Float32Array.from(fit.vertices),
        faces: body.faces.slice(), edges: body.torsoEdges.slice(),
    };
    // Read after copying the typed arrays above. A full set of 5 mm
    // sections may grow the linear memory and detach previous views.
    result.torso = body.torsoProfile(fit.bounds);
    return [result, [result.vertices.buffer, result.faces.buffer, result.edges.buffer]];
});
