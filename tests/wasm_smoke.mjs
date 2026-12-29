// Run against one completed local gnm_wasm.py evaluation directory.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { createEngine, dimensions, loadBody, projectTape } from '../wasm/mesh.mjs';

const read = name => readFile(join(process.argv[2], name));
const wasm = await read('gnm_mesh.wasm');
const model = await read('model.bin');
const { parameters, model_sha256, coefficients_sha256, pairs } = JSON.parse(await read('parameters.json'));
const digest = () => createHash('sha256').update(model).digest('hex');

assert.deepEqual(WebAssembly.Module.imports(new WebAssembly.Module(wasm)), []);
const engine = await createEngine(wasm);
const masks = await read('masks.bin');
const calibration = await read('calibration.bin');
const pair = pairs[0];
function set(view, source = view) {
    const { width, height, offset } = pair[source];
    return engine.setMask(view, width, height, masks.subarray(offset, offset + width * height));
}
assert.throws(() => engine.observe(), {code: 'no_pair'});
assert.throws(() => engine.setMask('unknown', 16, 16, new Uint8Array(256)), RangeError);
assert.throws(() => engine.setMask('front', 16, 32, new Uint8Array(256)), RangeError);
assert.throws(() => engine.setMask('side', 2049, 2048, new Uint8Array(2049 * 2048)), /too large/);
assert.throws(() => engine.setMask('side', 512, 512, new Uint8Array(512 * 512)), {code: 'empty'});
const front = set('front');
assert.equal(front.width.length, 200);
assert.equal(front.direction, 'front');
set('side', 'front');
assert.throws(() => engine.observe(), {code: 'duplicate'});
set('front', 'side');
assert.throws(() => engine.observe(), {code: 'swapped'});
set('front');
set('side');
const obs = engine.observe();
assert.deepEqual(obs.flags, []);
assert.equal(obs.trunk_width.length, 200);
const descriptors = engine.descriptors();
assert.equal(descriptors.full.length, 1367);
assert.equal(descriptors.compact.length, 236);
assert.throws(() => engine.predict(174), {code: 'calibration'});
for (const height of [119.9, 230.1, 0, '174', NaN, Infinity]) {
    assert.throws(() => engine.predict(height), {code: 'height'});
}
for (const kg of [0, 19.9, 300.1, NaN, '56.7', -1]) {
    assert.throws(() => engine.predict(174, kg), {code: 'weight'});
}
assert.equal(engine.predict(174, null, true).score, null);
await assert.rejects(engine.loadCalibration(calibration.subarray(1), coefficients_sha256), /size/);
await assert.rejects(engine.loadCalibration(calibration, '0'.repeat(64)), /digest/);
assert.throws(() => engine.predict(174), {code: 'calibration'});
function stream(bytes, length = bytes.byteLength) {
    return {
        byteLength:bytes.byteLength,
        async readInto(view) {
            assert.equal(view.byteLength,bytes.byteLength);
            view.set(bytes.subarray(0,length));
            return length;
        },
    };
}
await assert.rejects(engine.loadCalibration(stream(calibration,7), coefficients_sha256), {code:'integrity'});
assert.throws(() => engine.predict(174), {code:'calibration'});
await engine.loadCalibration(stream(calibration), coefficients_sha256);
const prediction = engine.predict(174, 56.7);
assert.equal(Object.keys(prediction.targets).length, 12);
assert.notEqual(prediction.targets.chest, engine.predict(174).targets.chest);
await assert.rejects(engine.loadModel(stream(model,64), model_sha256), {code:'integrity'});
await assert.rejects(engine.loadModel(stream(model), '0'.repeat(64)), {code:'integrity'});
const body = await engine.loadModel(stream(model), model_sha256);
assert.equal(body.faces.length, 74000 * 3);
assert.equal(body.torsoEdges.length, 14884 * 2);
const result = body.fit(174, 56.7);
assert.equal(result.projection.views.length,2);
for (const [index,view] of result.projection.views.entries()) {
    assert.equal(view.camera.axis,index*2);
    assert.equal(view.boundary[0].length,145);
    const path=result.paths.waist;
    assert.deepEqual(projectTape(path.concat([path[0]]),view.camera),view.lines.waist);
    assert.ok(view.lines.waist.far.length>3 && view.lines.waist.near.length>3);
}
assert.deepEqual(result.targets, prediction.targets);
assert.deepEqual(Object.keys(result.values), dimensions);
assert.deepEqual(Object.keys(result.paths), dimensions.slice(0, 11));
assert.deepEqual(body.measure().values, result.values);
const rows = body.torsoProfile(result.bounds);
assert.equal(rows.at(0).height_cm, Math.ceil(result.bounds[0] * 200) / 2);
assert.equal(rows.at(-1).height_cm, Math.floor(result.bounds[1] * 200) / 2);
assert.ok(rows.every(row => row.path_xz_m.length > 2 && row.girth_cm > row.width_cm * 2));
assert.throws(() => body.torsoProfile([0.8, Infinity]), {code:'section'});
assert(Math.abs(result.values.height - 1.74) < 1e-6);
assert(result.parameters.every((v, i) => Math.abs(v - parameters.bodym[i]) < 0.0001));
const fit = body.fit(174);
const mesh = fit.vertices.slice();
assert.deepEqual(body.generate(fit.parameters).vertices, mesh);
assert.throws(() => engine.setMask('front', 128, 128, new Uint8Array(128 * 128)), {code: 'empty'});
assert.throws(() => body.fit(174), {code: 'no_pair'});
assert.throws(() => body.generate(parameters.zero.slice(1)), RangeError);
assert.throws(() => body.generate(new Float64Array(352)), RangeError);
for (const value of [null, NaN, Infinity, Number.MAX_VALUE]) {
    assert.throws(() => body.generate(parameters.zero.with(0, value)), RangeError);
}

const { vertices, joints } = body.generate(parameters.zero);
assert.equal(vertices.length, 37105 * 3);
assert.equal(joints.length, 64 * 3);
const template = vertices.slice();
for (const mode of [0, 14, 15, 114]) {
    const changed = body.generate(parameters.zero.with(mode, 0.5)).vertices;
    assert(changed.some((v, i) => Math.abs(v - template[i]) > 1e-6));
}
assert.deepEqual(body.generate(parameters.zero).vertices, template);

await assert.rejects(loadBody(wasm, model.subarray(1), model_sha256), /size/);
model[0] ^= 1;
await assert.rejects(loadBody(wasm, model, model_sha256), /digest/);
await assert.rejects(loadBody(wasm, model, digest()), /layout/);
model[0] ^= 1;
model.writeUInt16LE(37105, model.length - 2);
await assert.rejects(loadBody(wasm, model, digest()), /layout/);
console.log('WASM masks, calibration, fit, tapes, projection, reuse and model validation passed.');
