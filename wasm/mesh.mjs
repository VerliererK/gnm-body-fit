// No filesystem or network access. Both buffers are Uint8Arrays. The digest
// binds fit.x to the SVD basis used by this particular Python export.
export async function loadBody(wasm, model, expectedSha256) {
    const { module, instance } = await WebAssembly.instantiate(wasm);
    if (WebAssembly.Module.imports(module).length) throw Error('Unexpected WASM imports');
    const api = instance.exports;
    if (model.byteLength !== api.model_size()) throw Error('Invalid GNM model size');
    const memory = api.memory.buffer;
    const offset = api.model_ptr();
    const packed = new Uint8Array(memory, offset, model.byteLength);
    packed.set(model);
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', packed));
    const hex = Array.from(hash, byte => byte.toString(16).padStart(2, '0')).join('');
    if (hex !== expectedSha256) throw Error('GNM model and parameter digest mismatch');

    if (!api.validate_model()) throw Error('Invalid GNM model layout or data');
    const [p, v, j, f] = new Uint32Array(memory, offset + 8, 4);
    const parameters = new Float64Array(memory, api.parameters_ptr(), p);
    const vertices = new Float64Array(memory, api.output_ptr(), v * 3);
    const joints = new Float64Array(memory, api.output_ptr() + vertices.byteLength, j * 3);
    const faces = new Uint16Array(memory, api.faces_ptr(), f * 3);

    // Views into the current instance. Copy with .slice() to retain a fit.
    return {
        faces,
        memoryBytes: memory.byteLength,
        generate(x) {
            if (x.length !== p || !x.every(Number.isFinite)) {
                throw RangeError(`Expected ${p} finite GNM shape parameters`);
            }
            parameters.set(x);
            if (!api.generate()) throw RangeError('Non-finite GNM parameters or coordinates');
            return { vertices, joints };
        },
    };
}
