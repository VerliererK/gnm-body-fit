import { EXPORT_ORDER, MEASUREMENT_BY_ID, type Lang } from '../data/measurements';
import type { BodyModelData } from './types';

function computeNormals(positions: Float32Array, faces: Uint16Array): Float32Array {
  const n = new Float32Array(positions.length);
  for (let i = 0; i < faces.length; i += 3) {
    const a = 3 * faces[i]!;
    const b = 3 * faces[i + 1]!;
    const c = 3 * faces[i + 2]!;
    const ux = positions[b]! - positions[a]!;
    const uy = positions[b + 1]! - positions[a + 1]!;
    const uz = positions[b + 2]! - positions[a + 2]!;
    const vx = positions[c]! - positions[a]!;
    const vy = positions[c + 1]! - positions[a + 1]!;
    const vz = positions[c + 2]! - positions[a + 2]!;
    const x = uy * vz - uz * vy;
    const y = uz * vx - ux * vz;
    const z = ux * vy - uy * vx;
    for (const j of [a, b, c]) {
      n[j]! += x;
      n[j + 1]! += y;
      n[j + 2]! += z;
    }
  }
  for (let j = 0; j < n.length; j += 3) {
    const scale = Math.hypot(n[j]!, n[j + 1]!, n[j + 2]!);
    if (scale > 0) {
      n[j]! /= scale;
      n[j + 1]! /= scale;
      n[j + 2]! /= scale;
    } else {
      n[j + 1] = 1;
    }
  }
  return n;
}

export function buildGlb(vertices: Float32Array, faces: Uint16Array): ArrayBuffer {
  const min: [number, number, number] = [Infinity, Infinity, Infinity];
  const max: [number, number, number] = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < vertices.length; i++) {
    const axis = (i % 3) as 0 | 1 | 2;
    const v = vertices[i]!;
    if (v < min[axis]) min[axis] = v;
    if (v > max[axis]) max[axis] = v;
  }
  const count = vertices.length / 3;
  const chunks: Array<Float32Array | Uint16Array> = [vertices, computeNormals(vertices, faces), faces];
  let length = 0;
  const bufferViews = chunks.map((chunk, i) => {
    const part = {
      buffer: 0,
      byteOffset: length,
      byteLength: chunk.byteLength,
      target: i === 2 ? 34963 : 34962,
    };
    length += (chunk.byteLength + 3) & ~3;
    return part;
  });
  const json = {
    asset: { version: '2.0', generator: 'GNM Body Fit' },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes: [{ mesh: 0 }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0, NORMAL: 1 }, indices: 2, material: 0 }] }],
    materials: [
      {
        pbrMetallicRoughness: {
          baseColorFactor: [0.82, 0.79, 0.75, 1],
          roughnessFactor: 0.84,
          metallicFactor: 0.02,
        },
      },
    ],
    buffers: [{ byteLength: length }],
    bufferViews,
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
  chunks.forEach((chunk, i) => {
    bytes.set(
      new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength),
      28 + padded + bufferViews[i]!.byteOffset,
    );
  });
  return bytes.buffer;
}

export function parseGlbGeometry(buffer: ArrayBuffer): {
  positions: Float32Array;
  normals: Float32Array;
  indices: Uint16Array;
  min: [number, number, number];
  max: [number, number, number];
  width: number;
  height: number;
} {
  const view = new DataView(buffer);
  const len = view.getUint32(12, true);
  const data = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 20, len))) as {
    meshes: Array<{ primitives: Array<{ attributes: { POSITION: number; NORMAL: number }; indices: number }> }>;
    accessors: Array<{
      bufferView: number;
      byteOffset?: number;
      componentType: number;
      count: number;
      type: string;
      min?: [number, number, number];
      max?: [number, number, number];
    }>;
    bufferViews: Array<{ byteOffset?: number }>;
  };
  const primitive = data.meshes[0]!.primitives[0]!;
  const read = (index: number) => {
    const part = data.accessors[index]!;
    const chunk = data.bufferViews[part.bufferView]!;
    const start = 28 + len + (chunk.byteOffset || 0) + (part.byteOffset || 0);
    const comps = part.type === 'VEC3' ? 3 : 1;
    if (part.componentType === 5123) return new Uint16Array(buffer, start, part.count * comps);
    if (part.componentType === 5125) return new Uint32Array(buffer, start, part.count * comps);
    return new Float32Array(buffer, start, part.count * comps);
  };
  const box = data.accessors[primitive.attributes.POSITION]!;
  const min = box.min ?? [0, 0, 0];
  const max = box.max ?? [0, 1.7, 0];
  return {
    positions: read(primitive.attributes.POSITION) as Float32Array,
    normals: read(primitive.attributes.NORMAL) as Float32Array,
    indices: new Uint16Array(read(primitive.indices)),
    min,
    max,
    width: max[0] - min[0],
    height: max[1] - min[1],
  };
}

export function buildObj(model: BodyModelData): string {
  const geom = parseGlbGeometry(model.glbBuffer);
  const lines = ['# GNM Body Fit, metres, +Y up'];
  for (let i = 0; i < geom.positions.length; i += 3) {
    lines.push(`v ${geom.positions[i]} ${geom.positions[i + 1]} ${geom.positions[i + 2]}`);
  }
  for (let i = 0; i < geom.indices.length; i += 3) {
    lines.push(`f ${geom.indices[i]! + 1} ${geom.indices[i + 1]! + 1} ${geom.indices[i + 2]! + 1}`);
  }
  return lines.join('\n') + '\n';
}

export function buildJsonReport(model: BodyModelData): Record<string, unknown> {
  const geom = parseGlbGeometry(model.glbBuffer);
  return {
    schema: 2,
    model: 'GNM Body V4',
    pose: 'bind (A)',
    calibration: model.diagnostics.calibrated === false ? 'geometry' : 'BodyM v3 (CC BY-NC 4.0)',
    mesh: {
      units: 'm',
      up: '+Y',
      forward: '+Z',
      vertices: geom.positions.length / 3,
      triangles: geom.indices.length / 3,
    },
    inputs: model.inputs,
    measurements_cm: Object.fromEntries(
      EXPORT_ORDER.map((key) => [key, +(model.values_cm[key] ?? 0).toFixed(4)]),
    ),
    section_heights_cm: model.section_heights_cm,
    ruler_range_cm: model.bounds_cm,
    diagnostics: model.diagnostics,
  };
}

export function buildCsvReport(model: BodyModelData, lang: Lang): string {
  const header =
    lang === 'en'
      ? 'measurement,label,cm,mean_section_height_cm'
      : 'measurement,部位,cm,截面平均離地高度_cm';
  const rows = EXPORT_ORDER.map((key) => {
    const label = MEASUREMENT_BY_ID[key]?.label[lang] ?? key;
    const cm = (model.values_cm[key] ?? 0).toFixed(2);
    const height = model.section_heights_cm[key] != null ? model.section_heights_cm[key]!.toFixed(1) : '';
    return [key, label, cm, height].join(',');
  });
  return '\ufeff' + [header, ...rows].join('\r\n') + '\r\n';
}

export type ExportFormat = 'glb' | 'obj' | 'csv' | 'json';

export interface ExportArtifact {
  filename: string;
  data: BlobPart;
  mimeType: string;
}

export const EXPORT_FORMAT_META: Record<ExportFormat, { filename: string; mimeType: string }> = {
  glb: { filename: 'gnm-body-fit.glb', mimeType: 'model/gltf-binary' },
  obj: { filename: 'gnm-body-fit.obj', mimeType: 'model/obj' },
  csv: { filename: 'measurements.csv', mimeType: 'text/csv;charset=utf-8' },
  json: { filename: 'measurements.json', mimeType: 'application/json;charset=utf-8' },
};

export function buildExportArtifact(
  format: ExportFormat,
  model: BodyModelData,
  lang: Lang,
): ExportArtifact {
  const meta = EXPORT_FORMAT_META[format];
  if (format === 'glb') {
    return { ...meta, data: model.glbBuffer };
  }
  if (format === 'obj') {
    return { ...meta, data: buildObj(model) };
  }
  if (format === 'csv') {
    return { ...meta, data: buildCsvReport(model, lang) };
  }
  return { ...meta, data: JSON.stringify(buildJsonReport(model), null, 2) + '\n' };
}

export function createExportFile(format: ExportFormat, model: BodyModelData, lang: Lang): File {
  const artifact = buildExportArtifact(format, model, lang);
  return new File([artifact.data], artifact.filename, { type: artifact.mimeType });
}

export function canNativeShareFile(file: File): boolean {
  try {
    return (
      typeof navigator !== 'undefined' &&
      typeof navigator.share === 'function' &&
      typeof navigator.canShare === 'function' &&
      navigator.canShare({ files: [file] })
    );
  } catch {
    return false;
  }
}

export function canNativeShareFormat(format: ExportFormat): boolean {
  if (typeof File === 'undefined') return false;
  const meta = EXPORT_FORMAT_META[format];
  return canNativeShareFile(new File([' '], meta.filename, { type: meta.mimeType }));
}

export async function shareFileNative(
  file: File,
  title?: string,
): Promise<'shared' | 'cancelled' | 'unsupported' | 'failed'> {
  if (!canNativeShareFile(file)) return 'unsupported';
  try {
    await navigator.share({ files: [file], ...(title ? { title } : {}) });
    return 'shared';
  } catch (err) {
    if ((err as { name?: string })?.name === 'AbortError') return 'cancelled';
    return 'failed';
  }
}

export function triggerDownload(filename: string, data: BlobPart, mimeType: string): void {
  const blob = data instanceof Blob ? data : new Blob([data], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

export function exportModelFormat(format: ExportFormat, model: BodyModelData, lang: Lang): void {
  const artifact = buildExportArtifact(format, model, lang);
  triggerDownload(artifact.filename, artifact.data, artifact.mimeType);
}

export function base64ToArrayBuffer(encoded: string): ArrayBuffer {
  const raw = atob(encoded);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < out.length; i++) out[i] = raw.charCodeAt(i);
  return out.buffer;
}

export function uint16ToBase64(array: Uint16Array): string {
  const bytes = new Uint8Array(array.buffer, array.byteOffset, array.byteLength);
  let data = '';
  for (let i = 0; i < bytes.length; i += 8192) {
    data += String.fromCharCode(...bytes.subarray(i, i + 8192));
  }
  return btoa(data);
}
