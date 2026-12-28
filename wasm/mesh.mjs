// The caller supplies bytes. No requests, storage or callbacks into JavaScript
// are needed by the WASM module. One instance holds one front/side pair.
export const dimensions = [
    'chest', 'waist', 'hip', 'natural_waist', 'neck', 'thigh', 'calf', 'bicep',
    'forearm', 'ankle', 'wrist', 'height', 'upper_arm_length', 'forearm_length',
    'thigh_length', 'shin_length', 'arm_length', 'shoulder_width', 'crotch_height',
];

const failures = [
    '', 'mask', 'empty', 'area', 'tiny', 'missing', 'torso',
    'duplicate', 'two_front', 'two_side', 'swapped', 'no_pair',
    'height', 'weight', 'calibration', 'prediction', 'section', 'fit',
];
const warnings = [
    'small', 'cropped', 'edges', 'multiple', 'arms', 'raised', 'stance',
    'side_pose', 'side_gap', 'order', 'alignment', 'shape', 'unstable',
    'residual', 'limit', 'height', 'weight', 'conflict',
];
function flags(bits) {
    return warnings.filter((_, i) => bits & (1 << i));
}

const targetKeys = [
    'chest', 'waist', 'hip', 'thigh', 'calf', 'bicep', 'forearm', 'ankle', 'wrist',
    'arm-length', 'leg-length', 'shoulder-breadth',
];
function prediction(r) {
    const targets = r.length === 2 ? {} :
        Object.fromEntries(targetKeys.map((key, i) => [key, r[i + 2]]));
    return { flags: flags(r[0]), score: r[1] < 0 ? null : r[1], targets };
}
function weightInput(value) {
    if (value == null) return 0;
    if (!Number.isFinite(value) || value === 0)
        throw Object.assign(new RangeError('weight'), {code: 'weight'});
    return value;
}

function stature(value) {
    if (!Number.isFinite(value))
        throw Object.assign(new RangeError('height'), {code: 'height'});
    return value;
}

function read(api, size) {
    if (size <= 0) {
        const code = failures[-size] || 'section';
        throw Object.assign(new RangeError(code), {code});
    }
    const result = new Float64Array(api.memory.buffer, api.result_ptr(), size);
    if (!result.every(Number.isFinite)) throw RangeError('Non-finite WASM output');
    return result;
}

function measurements(result) {
    const values = Object.fromEntries(dimensions.map((key, i) => [key, result[i]]));
    const bounds = [result[19], result[20]];
    const paths = {};
    let offset = 21;
    for (const key of dimensions.slice(0, 11)) {
        const count = result[offset++];
        paths[key] = Array.from({ length: count }, () =>
            [result[offset++], result[offset++], result[offset++]]);
    }
    if (offset !== result.length) throw Error('Invalid tape data');
    return { values, bounds, paths };
}

async function verify(bytes, expected) {
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
    const hex = Array.from(hash, byte => byte.toString(16).padStart(2, '0')).join('');
    if (hex !== expected) throw Error('GNM asset digest mismatch');
}

// Start mask inspection before downloading the full body model.
export async function createEngine(wasm) {
    const { module, instance } = await WebAssembly.instantiate(wasm);
    if (WebAssembly.Module.imports(module).length) throw Error('Unexpected WASM imports');
    const api = instance.exports;
    let modelLoaded = false;
    let calibrationLoaded = false;
    async function install(bytes, digest, pointer, validate, name) {
        const data = new Uint8Array(api.memory.buffer, pointer, bytes.byteLength);
        data.set(bytes);
        try {
            await verify(data, digest);
            if (!validate()) throw Error('Invalid ' + name + ' layout or data');
        } catch (error) {
            // A rejected asset must not remain usable by subsequent calls.
            new Uint8Array(api.memory.buffer, pointer, 4).fill(0);
            throw error;
        }
    }
    return {
        setMask(view, width, height, mask) {
            const slot = ['front', 'side'].indexOf(view);
            if (slot < 0 || !Number.isInteger(width) || !Number.isInteger(height)
                || width * height !== mask.length || width < 16 || height < 16)
                throw RangeError('Invalid binary mask');
            const ptr = api.mask_buffer(mask.length);
            if (!ptr) throw RangeError('Mask too large');
            new Uint8Array(api.memory.buffer, ptr, mask.length).set(mask);
            const r = read(api, api.read_mask(slot, width, height));
            return {
                mask: new Uint8Array(api.memory.buffer, ptr, mask.length).slice(),
                height_px: r[0], top: r[1], left: r[2], facing: r[3],
                flags: flags(r[4]), direction: [null, 'front', 'side'][r[5]],
                width: r.slice(6, 206), span: r.slice(206, 406), total: r.slice(406, 606),
                centre: r.slice(606, 806), count: r.slice(806, 1006),
            };
        },
        observe() {
            const r = read(api, api.observe());
            return {
                flags: flags(r[0]), shoulder: r[1], crotch: r[2] || null, arm_width: r[3] || null,
                trunk_width: r.slice(4, 204), trunk_depth: r.slice(204, 404), reliable: r.slice(404),
            };
        },
        descriptors() {
            const r = read(api, api.descriptors());
            return {full: r.slice(0, 1367), compact: r.slice(1367)};
        },
        async loadCalibration(coefficients, expectedSha256) {
            if (coefficients.byteLength !== api.calibration_size()) throw Error('Invalid calibration size');
            if (calibrationLoaded) throw Error('Calibration already loaded');
            calibrationLoaded = true;
            try {
                await install(coefficients, expectedSha256, api.calibration_ptr(), api.validate_calibration, 'calibration');
            } catch (error) {
                calibrationLoaded = false;
                throw error;
            }
        },
        predict(heightCm, weightKg = null, geometryOnly = false) {
            return prediction(read(api, api.predict_targets(stature(heightCm), weightInput(weightKg), geometryOnly)));
        },
        async loadModel(model, expectedSha256) {
            if (model.byteLength !== api.model_size()) throw Error('Invalid GNM model size');
            if (modelLoaded) throw Error('Model already loaded');
            modelLoaded = true;
            const offset = api.model_ptr();
            try {
                await install(model, expectedSha256, offset, api.validate_model, 'GNM model');
            } catch (error) {
                modelLoaded = false;
                throw error;
            }
            return bodyInterface(api, offset);
        },
    };
}

function bodyInterface(api, offset) {
    const [p, v, j, f, , , torso] = new Uint32Array(api.memory.buffer, offset + 8, 7);
    const coords = () => ({
        vertices: new Float64Array(api.memory.buffer, api.output_ptr(), v * 3),
        joints: new Float64Array(api.memory.buffer, api.output_ptr() + 24 * v, j * 3),
    });
    // A measurement or fit may grow memory. Copy views with .slice() if
    // keeping a mesh across calls, and read fresh views after growth.
    return {
        get faces() { return new Uint16Array(api.memory.buffer, api.faces_ptr(), f * 3); },
        get torsoEdges() { return new Uint16Array(api.memory.buffer, api.torso_ptr(), torso * 2); },
        get memoryBytes() { return api.memory.buffer.byteLength; },
        measure() { return measurements(read(api, api.measure_mesh())); },
        torsoProfile([bottom, top]) {
            const r = read(api, api.torso_profile(bottom, top));
            const rows = [];
            let i = 0;
            while (i < r.length) {
                const height_cm = r[i++], girth_cm = r[i++], width_cm = r[i++], depth_cm = r[i++];
                const count = r[i++];
                const path_xz_m = Array.from({length: count}, () => [r[i++],r[i++]]);
                rows.push({height_cm, girth_cm, width_cm, depth_cm, path_xz_m});
            }
            if (i !== r.length) throw Error('Invalid torso data');
            return rows;
        },
        fit(heightCm, weightKg = null, geometryOnly = false) {
            const r = read(api, api.fit_body(stature(heightCm), weightInput(weightKg), geometryOnly));
            const end = r[9] < 0 ? 10 : 10 + targetKeys.length;
            return {
                ...prediction(r.subarray(8, end)),
                ...measurements(r.subarray(end)),
                ...coords(),
                flags: flags(r[0]), steps: r[1],
                residual_mm: [r[2], r[3]].map(x => x < 0 ? null : x),
                cameras: [[r[4], r[5]], [r[6], r[7]]],
                parameters: new Float64Array(api.memory.buffer, api.parameters_ptr(), p).slice(),
            };
        },
        generate(x) {
            if (x.length !== p || !x.every(Number.isFinite)) {
                throw RangeError(`Expected ${p} finite GNM shape parameters`);
            }
            new Float64Array(api.memory.buffer, api.parameters_ptr(), p).set(x);
            if (!api.generate()) throw RangeError('Non-finite GNM parameters or coordinates');
            return coords();
        },
    };
}

export async function loadBody(wasm, model, expectedSha256) {
    return (await createEngine(wasm)).loadModel(model, expectedSha256);
}
