import { asset, serve } from './worker.mjs';
import { lengthSites, review } from './assets.mjs';
import { inspect, unpack } from './review.mjs';
import { createEngine } from './mesh.mjs';
import { simd } from './support.mjs';

let engine, body, reviewer, calibrated = false;

// Only send the landmarks needed by the dimension lines. Read the f64
// coordinates before GLB conversion, using the same sites as gnm_measure.
function lengthGuides({vertices:v,joints,values}) {
    const point = (array,i) => Array.from(array.subarray(3*i,3*i+3));
    const guides = {};
    function add(key,points) { guides[key] = {points,cm:100*values[key]}; }
    for (const [key,ids] of Object.entries(lengthSites.joints))
        add(key,ids.map(i=>point(joints,i)));
    let floor=0, crown=0;
    for (let i=1;i<v.length/3;i++) {
        if (v[3*i+1]<v[3*floor+1]) floor=i;
        if (v[3*i+1]>v[3*crown+1]) crown=i;
    }
    const crotch=lengthSites.crotch.reduce((a,b)=>v[3*b+1]<v[3*a+1] ? b : a);
    add('height',[point(v,floor),point(v,crown)]);
    add('crotch_height',[point(v,floor),point(v,crotch)]);
    return guides;
}

async function start(progress) {
    if (engine) return;
    const bytes = simd && await asset('simd', progress);
    engine = await createEngine(bytes && WebAssembly.validate(bytes) ? bytes : await asset('scalar', progress));
}

async function load(progress) {
    if (!calibrated) {
        await asset('calibration', progress, { install:engine.loadCalibration });
        calibrated = true;
    }
    if (!body) body = await asset('body', progress, { install:engine.loadModel });
}

serve(async (command, data, progress) => {
    await start(progress);
    if (command === 'prepare') return [true];
    if (command === 'profile' || command === 'preview') {
        const { view, width, height, mask } = data;
        const p = engine.setMask(view, width, height, mask);
        if (command === 'profile') {
            // Optional checks for the full photo. A failed download must
            // never prevent the user from fitting the original silhouettes.
            if (!reviewer) {
                try {
                    reviewer = unpack(await asset('review', progress, { timeoutMs:5000 }), review);
                } catch (error) {
                    if (!['network', 'integrity'].includes(error.code)) throw error;
                }
            }
            if (reviewer) p.review = inspect(p, width, view, reviewer);
        }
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
        projection: fit.projection, lengths: lengthGuides(fit),
        faces: body.faces.slice(), edges: body.torsoEdges.slice(),
    };
    // Read after copying the typed arrays above. A full set of 5 mm
    // sections may grow the linear memory and detach previous views.
    result.torso = body.torsoProfile(fit.bounds);
    return [result, [result.vertices.buffer, result.faces.buffer, result.edges.buffer]];
});
