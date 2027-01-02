import { base64ToArrayBuffer, buildGlb, uint16ToBase64 } from './export';
import type {
  BodyModelData,
  JobProgress,
  LengthGuide,
  MaskProfile,
  ProjectionData,
  TorsoRow,
  ViewPhotoEntry,
  ViewSlot,
} from './types';

interface PendingJob {
  resolve: (value: unknown) => void;
  reject: (err: Error & { code?: string }) => void;
  progress: (p: JobProgress) => void;
}

class WorkerQueue {
  private worker: Worker | null = null;
  private nextId = 0;
  private pending = new Map<number, PendingJob>();
  private readonly scriptPath: string;

  constructor(scriptPath: string) {
    this.scriptPath = scriptPath;
  }

  run<T>(
    command: string,
    data: unknown,
    progress: (p: JobProgress) => void = () => {},
    transfers: Transferable[] = [],
  ): Promise<T> {
    return new Promise((resolve, reject) => {
      if (!this.worker) {
        const url = new URL(this.scriptPath, window.location.href);
        const worker = new Worker(url, { type: 'module' });
        this.worker = worker;
        worker.onmessage = ({
          data: event,
        }: MessageEvent<{ id: number; progress?: JobProgress; error?: string; result?: unknown }>) => {
          const job = this.pending.get(event.id);
          if (!job) return;
          if (event.progress) {
            job.progress(event.progress);
            return;
          }
          this.pending.delete(event.id);
          if (event.error) {
            job.reject(Object.assign(new Error(event.error), { code: event.error }));
          } else {
            job.resolve(event.result);
          }
        };
        worker.onerror = () => {
          if (this.worker === worker) this.stop('worker');
        };
      }
      const id = ++this.nextId;
      this.pending.set(id, {
        resolve: resolve as (v: unknown) => void,
        reject,
        progress,
      });
      try {
        this.worker.postMessage({ id, command, data }, transfers);
      } catch (err) {
        this.pending.delete(id);
        reject(err instanceof Error ? err : new Error(String(err)));
      }
    });
  }

  stop(code = 'cancelled'): void {
    this.worker?.terminate();
    this.worker = null;
    for (const { reject } of this.pending.values()) {
      reject(Object.assign(new Error(code), { code }));
    }
    this.pending.clear();
  }
}

const photoWorker = new WorkerQueue('./engine/photo.mjs');
const fitWorker = new WorkerQueue('./engine/fit.mjs');

export function closeEngineWorkers(): void {
  photoWorker.stop();
  fitWorker.stop();
}

export function isSimdSupported(): boolean {
  try {
    return (
      typeof WebAssembly !== 'undefined' &&
      WebAssembly.validate(
        new Uint8Array([
          0, 97, 115, 109, 1, 0, 0, 0, 1, 5, 1, 96, 0, 1, 123, 3, 2, 1, 0, 10, 10, 1, 8, 0, 65, 0, 253, 15, 253,
          98, 11,
        ]),
      )
    );
  } catch {
    return false;
  }
}

export function isEnvironmentSupported(): boolean {
  return Boolean(window.isSecureContext && window.WebAssembly && window.Worker && crypto?.subtle);
}

export function captureToCanvas(
  source: HTMLImageElement | HTMLVideoElement | HTMLCanvasElement,
  limit = 1800,
  zoom = 1,
): HTMLCanvasElement {
  const w =
    source instanceof HTMLVideoElement
      ? source.videoWidth
      : source instanceof HTMLImageElement
        ? source.naturalWidth
        : source.width;
  const h =
    source instanceof HTMLVideoElement
      ? source.videoHeight
      : source instanceof HTMLImageElement
        ? source.naturalHeight
        : source.height;
  if (!w || !h || Math.min(w, h) < 48 || w * h > 50_000_000) {
    throw Object.assign(new Error('size'), { code: 'size' });
  }
  const scale = Math.min(limit / w, limit / h, 1 / zoom);
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(w * scale);
  canvas.height = Math.round(h * scale);
  const ctx = canvas.getContext('2d', { willReadFrequently: true })!;
  ctx.imageSmoothingQuality = 'high';
  const sw = w / zoom;
  const sh = h / zoom;
  ctx.drawImage(source, (w - sw) / 2, (h - sh) / 2, sw, sh, 0, 0, canvas.width, canvas.height);
  return canvas;
}

export async function decodeImageFile(file: Blob): Promise<HTMLCanvasElement> {
  if (file.size > 50 * 1024 * 1024) {
    throw Object.assign(new Error('size'), { code: 'size' });
  }
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    return captureToCanvas(img);
  } catch (err) {
    if ((err as { code?: string }).code === 'size') throw err;
    throw Object.assign(new Error('decode'), { code: 'decode' });
  } finally {
    URL.revokeObjectURL(url);
  }
}

export async function segmentCanvas(
  canvas: HTMLCanvasElement,
  onProgress?: (p: JobProgress) => void,
): Promise<{ mask: Uint8Array; source: 'ppmattingv2' | 'alpha' | 'mask'; lighting?: string }> {
  const ctx = canvas.getContext('2d', { willReadFrequently: true })!;
  const image = ctx.getImageData(0, 0, canvas.width, canvas.height);
  try {
    return await photoWorker.run(
      'segment',
      { image },
      onProgress,
      [image.data.buffer],
    );
  } catch (err) {
    if ((err as { code?: string }).code !== 'cancelled') photoWorker.stop();
    throw err;
  }
}

export async function profileView(
  view: ViewSlot,
  canvas: HTMLCanvasElement,
  mask: Uint8Array,
  onProgress?: (p: JobProgress) => void,
): Promise<MaskProfile> {
  return fitWorker.run<MaskProfile>(
    'profile',
    { view, width: canvas.width, height: canvas.height, mask },
    onProgress,
  );
}

export async function inspectPhotoCanvas(
  view: ViewSlot,
  canvas: HTMLCanvasElement,
  onProgress?: (p: JobProgress) => void,
): Promise<ViewPhotoEntry> {
  const { mask, source, lighting } = await segmentCanvas(canvas, onProgress);
  try {
    const profile = await profileView(view, canvas, mask, onProgress);
    return {
      canvas,
      mask,
      original: mask,
      source,
      lighting,
      edited: false,
      profile,
    };
  } catch (err) {
    const code = (err as { code?: string }).code;
    if (lighting && code && ['empty', 'area', 'tiny', 'torso', 'missing'].includes(code)) {
      throw Object.assign(new Error(lighting), { code: lighting });
    }
    throw err;
  }
}

export async function observePhotoPair(
  front: ViewPhotoEntry,
  side: ViewPhotoEntry,
): Promise<{ flags: string[] }> {
  return fitWorker.run<{ flags: string[] }>('observe', {
    front: { width: front.canvas.width, height: front.canvas.height, mask: front.mask },
    side: { width: side.canvas.width, height: side.canvas.height, mask: side.mask },
  });
}

interface RawFitResult {
  values: Record<string, number>;
  paths: Record<string, [number, number, number][]>;
  bounds: [number, number];
  flags: string[];
  steps: number;
  residual: (number | null)[];
  cameras: number[][];
  calibrated: boolean;
  vertices: Float32Array;
  projection: ProjectionData | null;
  lengths: Record<string, LengthGuide>;
  faces: Uint16Array;
  edges: Uint16Array;
  torso: TorsoRow[];
}

export async function solveBodyFit(
  views: { front: ViewPhotoEntry; side: ViewPhotoEntry },
  heightCm: number,
  weightKg: number | null,
  sample: 'bodym' | 'comfi' | null,
  onProgress?: (p: JobProgress) => void,
): Promise<BodyModelData> {
  // Release ONNX RAM before allocating 52 MB GNM basis inside WASM
  photoWorker.stop();
  const raw = await fitWorker.run<RawFitResult>(
    'solve',
    {
      front: { width: views.front.canvas.width, height: views.front.canvas.height, mask: views.front.mask },
      side: { width: views.side.canvas.width, height: views.side.canvas.height, mask: views.side.mask },
      height: heightCm,
      weight: weightKg,
    },
    onProgress,
  );

  const glbBuffer = buildGlb(raw.vertices, raw.faces);
  const values_cm: Record<string, number> = {};
  for (const [k, v] of Object.entries(raw.values)) {
    values_cm[k] = v * 100;
  }
  const section_heights_cm: Record<string, number> = {};
  for (const [k, pts] of Object.entries(raw.paths)) {
    if (pts.length) {
      const meanY = pts.reduce((sum, p) => sum + p[1], 0) / pts.length;
      section_heights_cm[k] = +(meanY * 100).toFixed(3);
    }
  }
  const bounds_cm: [number, number] = [
    Math.ceil(raw.bounds[0] * 1000) / 10,
    Math.floor(raw.bounds[1] * 1000) / 10,
  ];
  const edited_views: ViewSlot[] = (['front', 'side'] as const).filter((s) => views[s].edited);
  const capture_advice: string[] = [];
  if (sample === null) {
    for (const slot of ['front', 'side'] as const) {
      const v = views[slot];
      if (v.lighting) capture_advice.push(`${slot}_${v.lighting}`);
      for (const cov of v.profile.review?.coverage ?? []) {
        capture_advice.push(`${slot}_${cov}`);
      }
    }
    const tiltFlag = await computeCombinedTiltWarning(
      views.front.profile.review?.tilt,
      views.side.profile.review?.tilt,
    );
    if (tiltFlag) capture_advice.push(tiltFlag);
  }

  return {
    id: `fit-${Date.now()}`,
    sample,
    inputs: {
      height_cm: heightCm,
      weight_kg: weightKg,
      front: views.front.source,
      side: views.side.source,
    },
    glbBuffer,
    vertices: raw.vertices,
    faces: raw.faces,
    values_cm,
    section_heights_cm,
    paths: raw.paths,
    lengths: raw.lengths,
    torso: raw.torso,
    torsoEdgesBase64: uint16ToBase64(raw.edges),
    bounds_cm,
    projection: raw.projection,
    sourceViews: views,
    diagnostics: {
      iterations: raw.steps,
      median_width_residual_mm: raw.residual,
      flags: raw.flags,
      edited_views,
      calibrated: raw.calibrated,
      ...(capture_advice.length ? { capture_advice } : {}),
    },
  };
}

interface DemoPayloadJson {
  sample: 'bodym';
  inputs: { height_cm: number; weight_kg: number | null; front: string; side: string };
  glb: string;
  values_cm: Record<string, number>;
  section_heights_cm: Record<string, number>;
  paths: Record<string, [number, number, number][]>;
  lengths: Record<string, LengthGuide>;
  torso: TorsoRow[];
  torso_edges: string;
  bounds_cm: [number, number];
  projection: ProjectionData | null;
  diagnostics: BodyModelData['diagnostics'];
}

let cachedDemoPromise: Promise<BodyModelData> | null = null;

/** Load the pre-baked BodyM 3D demo in < 200ms with 0 MB AI model downloads. */
export function loadPrebakedDemo(): Promise<BodyModelData> {
  if (!cachedDemoPromise) {
    cachedDemoPromise = (async () => {
      const url = new URL('./engine/demo-bodym.json', window.location.href).href;
      const resp = await fetch(url, { credentials: 'omit', referrerPolicy: 'no-referrer' });
      if (!resp.ok) throw Object.assign(new Error('network'), { code: 'network' });
      const data = (await resp.json()) as DemoPayloadJson;
      return {
        id: 'demo-bodym',
        sample: 'bodym',
        inputs: data.inputs,
        glbBuffer: base64ToArrayBuffer(data.glb),
        values_cm: data.values_cm,
        section_heights_cm: data.section_heights_cm,
        paths: data.paths,
        lengths: data.lengths,
        torso: data.torso,
        torsoEdgesBase64: data.torso_edges,
        bounds_cm: data.bounds_cm,
        projection: data.projection,
        demoMaskUrls: {
          front: new URL('./engine/bodym-front.png', window.location.href).href,
          side: new URL('./engine/bodym-side.png', window.location.href).href,
        },
        diagnostics: data.diagnostics,
      };
    })();
  }
  return cachedDemoPromise;
}

export interface PublicSampleMeta {
  height_cm: number;
  weight_kg: number;
  front: string;
  side: string;
}

export interface AssetsReviewConfig {
  tilt: {
    high: number;
    low: number;
    singleHigh: number;
    singleLow: number;
  };
}

interface EngineAssetsModule {
  samples: Record<'bodym' | 'comfi', PublicSampleMeta>;
  review: AssetsReviewConfig;
}

interface EngineReviewModule {
  tiltWarning: (
    frontTilt: number | null | undefined,
    sideTilt: number | null | undefined,
    thresholds: AssetsReviewConfig['tilt'],
  ) => 'high' | 'low' | null;
}

let cachedEngineModules: Promise<{
  assetsUrl: string;
  assetsMod: EngineAssetsModule;
  reviewMod: EngineReviewModule;
}> | null = null;

function loadEngineMetadataModules() {
  if (!cachedEngineModules) {
    cachedEngineModules = (async () => {
      const assetsUrl = new URL('./engine/assets.mjs', window.location.href).href;
      const reviewUrl = new URL('./engine/review.mjs', window.location.href).href;
      const [assetsMod, reviewMod] = (await Promise.all([
        import(/* @vite-ignore */ assetsUrl),
        import(/* @vite-ignore */ reviewUrl),
      ])) as [EngineAssetsModule, EngineReviewModule];
      return { assetsUrl, assetsMod, reviewMod };
    })().catch((err) => {
      cachedEngineModules = null;
      throw err;
    });
  }
  return cachedEngineModules;
}

/** Load authoritative public sample metadata generated by scripts/gnm_pages.py (engine/assets.mjs). */
export async function loadPublicSampleMeta(
  key: 'bodym' | 'comfi',
): Promise<PublicSampleMeta & { frontUrl: string; sideUrl: string }> {
  const { assetsUrl, assetsMod } = await loadEngineMetadataModules();
  const cfg = assetsMod.samples?.[key];
  if (!cfg) {
    throw Object.assign(new Error(`Unknown sample: ${key}`), { code: 'runtime' });
  }
  return {
    ...cfg,
    frontUrl: new URL(cfg.front, assetsUrl).href,
    sideUrl: new URL(cfg.side, assetsUrl).href,
  };
}

/** Compute combined front+side camera tilt warning using the canonical engine/review.mjs thresholds. */
export async function computeCombinedTiltWarning(
  frontTilt: number | null | undefined,
  sideTilt: number | null | undefined,
): Promise<'tilt_high' | 'tilt_low' | null> {
  try {
    const { assetsMod, reviewMod } = await loadEngineMetadataModules();
    const res = reviewMod.tiltWarning(frontTilt, sideTilt, assetsMod.review.tilt);
    return res ? (`tilt_${res}` as 'tilt_high' | 'tilt_low') : null;
  } catch {
    return null;
  }
}

export async function loadSampleViewCanvases(
  key: 'bodym' | 'comfi',
  signal?: AbortSignal,
): Promise<{ front: HTMLCanvasElement; side: HTMLCanvasElement; height_cm: number; weight_kg: number }> {
  if (signal?.aborted) throw Object.assign(new Error('cancelled'), { code: 'cancelled' });
  const cfg = await loadPublicSampleMeta(key);
  if (signal?.aborted) throw Object.assign(new Error('cancelled'), { code: 'cancelled' });

  const loadOne = async (absUrl: string) => {
    let resp: Response;
    try {
      resp = await fetch(absUrl, { credentials: 'omit', referrerPolicy: 'no-referrer', signal });
    } catch (err) {
      if (signal?.aborted || (err as { name?: string })?.name === 'AbortError') {
        throw Object.assign(new Error('cancelled'), { code: 'cancelled' });
      }
      throw Object.assign(new Error('network'), { code: 'network' });
    }
    if (!resp.ok) throw Object.assign(new Error('network'), { code: 'network' });
    const blob = await resp.blob();
    if (signal?.aborted) throw Object.assign(new Error('cancelled'), { code: 'cancelled' });
    return decodeImageFile(blob);
  };

  const [front, side] = await Promise.all([loadOne(cfg.frontUrl), loadOne(cfg.sideUrl)]);
  if (signal?.aborted) throw Object.assign(new Error('cancelled'), { code: 'cancelled' });
  return { front, side, height_cm: cfg.height_cm, weight_kg: cfg.weight_kg };
}
