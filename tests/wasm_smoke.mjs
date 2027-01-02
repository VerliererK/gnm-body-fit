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
// Reload original v2 model bytes for v3 conversion check.
const v2 = await read('model.bin');
const f32View = new Float32Array(1);
const u32View = new Uint32Array(f32View.buffer);
function f32ToF16(x) {
    f32View[0] = x;
    const bits = u32View[0];
    const sign = (bits >>> 16) & 0x8000;
    const exp = (bits >>> 23) & 0xff;
    const mant = bits & 0x007fffff;
    if (exp === 0xff) return sign | 0x7c00 | (mant ? 0x0200 | (mant >>> 13) : 0);
    if (exp === 0) return sign;
    const e = exp - 127 + 15;
    if (e >= 31) return sign | 0x7c00;
    if (e <= 0) {
        if (e < -10) return sign;
        const m = mant | 0x00800000;
        const shift = 14 - e;
        const half = 1 << (shift - 1);
        const rem = m & ((1 << shift) - 1);
        let rounded = m >>> shift;
        if (rem > half || (rem === half && (rounded & 1))) rounded++;
        return sign | rounded;
    }
    const rem = mant & 0x1fff;
    let rounded = (e << 10) | (mant >>> 13);
    if (rem > 0x1000 || (rem === 0x1000 && (rounded & 1))) rounded++;
    return sign | rounded;
}
function toF16Model(src) {
    const prefix = 48 + 37105 * 3 * 4;
    const jacCount = 37105 * 3 * 115;
    const tailOffset = prefix + jacCount * 4;
    const tail = src.subarray(tailOffset);
    const out = Buffer.allocUnsafe(prefix + jacCount * 2 + tail.length);
    src.copy(out, 0, 0, prefix);
    out.writeUInt32LE(3, 4);
    for (let i = 0; i < jacCount; i++) {
        out.writeUInt16LE(f32ToF16(src.readFloatLE(prefix + i * 4)), prefix + i * 2);
    }
    tail.copy(out, prefix + jacCount * 2);
    return out;
}
const v3 = toF16Model(v2);
assert.equal(v3.length, 26_887_470);
const v3Digest = () => createHash('sha256').update(v3).digest('hex');
const v3Sha = v3Digest();
const engineF16 = await createEngine(wasm);
await engineF16.loadCalibration(stream(calibration), coefficients_sha256);
for (const view of ['front', 'side']) {
    const { width, height, offset } = pair[view];
    engineF16.setMask(view, width, height, masks.subarray(offset, offset + width * height));
}
await assert.rejects(engineF16.loadModel(stream(v3, 64), v3Sha), {code: 'integrity'});
await assert.rejects(engineF16.loadModel(stream(v3), '0'.repeat(64)), {code: 'integrity'});
const bodyF16 = await engineF16.loadModel(stream(v3), v3Sha);
const resultF16 = bodyF16.fit(174, 56.7);
for (const key of dimensions) {
    const limit = ['chest', 'waist', 'hip'].includes(key) ? 0.001 : 0.002;
    const diff = Math.abs(resultF16.values[key] - result.values[key]);
    assert.ok(diff < limit, `${key} v3 diff ${diff} >= ${limit}`);
}
assert.deepEqual(bodyF16.generate(parameters.zero).vertices, template);
const bodymV2 = body.generate(parameters.bodym).vertices.slice();
const bodymV3 = bodyF16.generate(parameters.bodym).vertices;
let maxVertexDiff = 0;
for (let i = 0; i < bodymV2.length; i += 3) {
    const d = Math.hypot(
        bodymV3[i] - bodymV2[i],
        bodymV3[i + 1] - bodymV2[i + 1],
        bodymV3[i + 2] - bodymV2[i + 2],
    );
    if (d > maxVertexDiff) maxVertexDiff = d;
}
assert.ok(maxVertexDiff < 0.0001, `v3 bodym vertex diff ${maxVertexDiff} >= 0.0001 m`);

await assert.rejects(loadBody(wasm, v3.subarray(1), v3Sha), /size/);
await assert.rejects(loadBody(wasm, v3, '0'.repeat(64)), /digest/);
v3[0] ^= 1;
await assert.rejects(loadBody(wasm, v3, v3Digest()), /layout/);
v3[0] ^= 1;
v3.writeUInt32LE(2, 4);
await assert.rejects(loadBody(wasm, v3, v3Digest()), /layout/);
v3.writeUInt32LE(3, 4);
const savedFace = v3.readUInt16LE(v3.length - 2);
v3.writeUInt16LE(37105, v3.length - 2);
await assert.rejects(loadBody(wasm, v3, v3Digest()), /layout/);
v3.writeUInt16LE(savedFace, v3.length - 2);
const prefix = 48 + 37105 * 3 * 4;
const savedJac = v3.readUInt16LE(prefix);
v3.writeUInt16LE(0x7c00, prefix); // f16 +Inf
await assert.rejects(loadBody(wasm, v3, v3Digest()), /layout/);
v3.writeUInt16LE(savedJac, prefix);

// Simulate a legacy WASM build without v3 FP16 exports.
const realInstantiate = WebAssembly.instantiate;
WebAssembly.instantiate = async (...args) => {
    const instantiated = await realInstantiate.apply(WebAssembly, args);
    const { model_f16_size, load_model_f16, ...legacyExports } = instantiated.instance.exports;
    assert.equal(typeof model_f16_size, 'function');
    assert.equal(typeof load_model_f16, 'function');
    return {
        module: instantiated.module,
        instance: { exports: legacyExports },
    };
};
try {
    const legacyBody = await loadBody(wasm, v2, model_sha256);
    assert.deepEqual(legacyBody.generate(parameters.zero).vertices, template);
    await assert.rejects(loadBody(wasm, v3, v3Sha), /Invalid GNM model size/);
} finally {
    WebAssembly.instantiate = realInstantiate;
}
console.log('WASM masks, calibration, fit, tapes, projection, reuse and v2/v3 validation passed.');
