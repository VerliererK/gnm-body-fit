// Run against one completed local gnm_wasm.py evaluation directory.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { loadBody } from '../wasm/mesh.mjs';

const read = name => readFile(join(process.argv[2], name));
const wasm = await read('gnm_mesh.wasm');
const model = await read('model.bin');
const { parameters, model_sha256 } = JSON.parse(await read('parameters.json'));
const digest = () => createHash('sha256').update(model).digest('hex');

assert.deepEqual(WebAssembly.Module.imports(new WebAssembly.Module(wasm)), []);
const body = await loadBody(wasm, model, model_sha256);
assert.equal(body.faces.length, 74000 * 3);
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
console.log('WASM inputs, projection, reuse and model validation passed.');
