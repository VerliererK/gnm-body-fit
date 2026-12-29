// The viewer consumes the same binary users download. All coordinates are
// in metres. There is no photo, texture, filename or input metadata in it.
import { english, t } from './language.mjs';

function normals(positions, faces) {
    const n = new Float32Array(positions.length);
    for (let i = 0; i < faces.length; i += 3) {
        const a = 3 * faces[i], b = 3 * faces[i + 1], c = 3 * faces[i + 2];
        const ux = positions[b] - positions[a], uy = positions[b+1] - positions[a+1], uz = positions[b+2] - positions[a+2];
        const vx = positions[c] - positions[a], vy = positions[c+1] - positions[a+1], vz = positions[c+2] - positions[a+2];
        const x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
        for (const j of [a, b, c]) {
            n[j] += x;
            n[j+1] += y;
            n[j+2] += z;
        }
    }
    for (let j = 0; j < n.length; j += 3) {
        const scale = Math.hypot(n[j], n[j+1], n[j+2]);
        if (scale) {
            n[j] /= scale;
            n[j+1] /= scale;
            n[j+2] /= scale;
        } else n[j+1] = 1;
    }
    return n;
}

export function glb({ vertices, faces }) {
    const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < vertices.length; i++) {
        min[i % 3] = Math.min(min[i % 3], vertices[i]);
        max[i % 3] = Math.max(max[i % 3], vertices[i]);
    }
    const count = vertices.length / 3;
    const chunks = [vertices, normals(vertices, faces), faces];
    let length = 0;
    const bufferViews = chunks.map((chunk, i) => {
        const part = { buffer: 0, byteOffset: length, byteLength: chunk.byteLength, target: i === 2 ? 34963 : 34962 };
        length += (chunk.byteLength + 3) & ~3;
        return part;
    });
    const json = {
        asset: { version: '2.0', generator: 'GNM Body Fit' },
        scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }],
        meshes: [{ primitives: [{ attributes: { POSITION: 0, NORMAL: 1 }, indices: 2, material: 0 }] }],
        materials: [{ pbrMetallicRoughness: {
            baseColorFactor: [0.43, 0.6, 0.6, 1], roughnessFactor: 0.78, metallicFactor: 0.04,
        }}],
        buffers: [{ byteLength: length }], bufferViews,
        accessors: [
            { bufferView: 0, componentType: 5126, type: 'VEC3', count, min, max },
            { bufferView: 1, componentType: 5126, type: 'VEC3', count },
            { bufferView: 2, componentType: 5123, type: 'SCALAR', count: faces.length },
        ],
    };
    const header = new TextEncoder().encode(JSON.stringify(json));
    const padded = (header.byteLength + 3) & ~3;
    const bytes = new Uint8Array(28 + padded + length);
    new Uint32Array(bytes.buffer, 0, 5).set([0x46546c67, 2, bytes.byteLength, padded, 0x4e4f534a]);
    bytes.fill(32, 20, 20 + padded);
    bytes.set(header, 20);
    new Uint32Array(bytes.buffer, 20 + padded, 2).set([length, 0x004e4942]);
    chunks.forEach((chunk, i) => bytes.set(new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength),
        28 + padded + bufferViews[i].byteOffset));
    return bytes.buffer;
}

function obj({ vertices, faces }) {
    const lines = ['# GNM Body Fit, metres, +Y up'];
    for (let i = 0; i < vertices.length; i += 3)
        lines.push(`v ${vertices[i]} ${vertices[i+1]} ${vertices[i+2]}`);
    for (let i = 0; i < faces.length; i += 3)
        lines.push(`f ${faces[i]+1} ${faces[i+1]+1} ${faces[i+2]+1}`);
    return lines.join('\n') + '\n';
}

export const limits = fit => [Math.ceil(fit.bounds[0] * 1000) / 10, Math.floor(fit.bounds[1] * 1000) / 10];
export const level = points => points.reduce((sum, p) => sum + p[1], 0) * 100 / points.length;
export const order = ['height','chest','waist','hip','natural_waist','shoulder_width','crotch_height',
    'arm_length','thigh','calf','bicep','forearm','wrist','ankle','neck','upper_arm_length',
    'forearm_length','thigh_length','shin_length'];

export function report(fit) {
    return {
        schema: 2, model: 'GNM Body V4', pose: 'bind (A)',
        calibration: fit.calibrated ? 'BodyM v3 (CC BY-NC 4.0)' : 'geometry',
        mesh: { units: 'm', up: '+Y', forward: '+Z', vertices: fit.vertices.length / 3, triangles: fit.faces.length / 3 },
        inputs: fit.inputs,
        measurements_cm: Object.fromEntries(order.map(key => [key, +(fit.values[key] * 100).toFixed(4)])),
        section_heights_cm: Object.fromEntries(Object.entries(fit.paths).map(([key, path]) => [key, +level(path).toFixed(3)])),
        ruler_range_cm: limits(fit),
        diagnostics: {
            iterations: fit.steps, median_width_residual_mm: fit.residual,
            flags: fit.flags, capture_advice: fit.advice, edited_views: fit.editedViews,
        },
    };
}

function csv(fit) {
    const { measurements_cm: values, section_heights_cm: levels } = report(fit);
    const header = english ? 'measurement,label,cm,mean_section_height_cm' : 'measurement,部位,cm,截面平均離地高度_cm';
    const rows = order.map(key => [key, t(key), values[key].toFixed(2), levels[key] ?? ''].join(','));
    return '\ufeff' + [header, ...rows].join('\r\n') + '\r\n';
}

export function save(format, fit, buffer) {
    const [name, data, type] = {
        glb: () => ['model.glb', buffer, 'model/gltf-binary'],
        obj: () => ['model.obj', obj(fit), 'text/plain'],
        json: () => ['measurements.json', JSON.stringify(report(fit), null, 2) + '\n', 'application/json'],
        csv: () => ['measurements.csv', csv(fit), 'text/csv;charset=utf-8'],
    }[format]();
    const url = URL.createObjectURL(new Blob([data], { type }));
    const link = document.createElement('a');
    link.href = url;
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    return url;
}
