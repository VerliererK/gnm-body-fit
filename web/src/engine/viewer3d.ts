import { CAMERA_PRESETS, type CameraPresetId } from '../data/measurements';
import { base64ToArrayBuffer, parseGlbGeometry } from './export';
import type { BodyModelData, LengthGuide, ThemeMode, TorsoRow } from './types';

export interface RenderShape {
  positions: Float32Array;
  normals?: Float32Array;
  indices: Uint16Array;
}

interface PreparedShape {
  draw: (rgb?: [number, number, number]) => void;
  clear: () => void;
}

interface Theme3DColors {
  shadow: [number, number, number];
  light: [number, number, number];
  spec: number;
  rim: number;
  tapeActive: [number, number, number];
  tapeGhost: [number, number, number];
  tapeRuler: [number, number, number];
}

export const THEME_3D_COLORS: Record<ThemeMode, Theme3DColors> = {
  light: {
    shadow: [0.435, 0.4, 0.365], // #6F665D
    light: [0.863, 0.835, 0.796], // #DCD5CB
    spec: 0.045,
    rim: 0.1,
    tapeActive: [0.769, 0.271, 0.173], // #C4452C Vermilion
    tapeGhost: [0.51, 0.51, 0.52],
    tapeRuler: [0.18, 0.365, 0.341], // #2E5D57 Deep Teal
  },
  dark: {
    shadow: [0.196, 0.22, 0.255], // #323841
    light: [0.812, 0.831, 0.855], // #CFD4DA
    spec: 0.075,
    rim: 0.16,
    tapeActive: [0.898, 0.627, 0.208], // #E5A035 Optical Amber
    tapeGhost: [0.42, 0.45, 0.5],
    tapeRuler: [0.337, 0.722, 0.655], // #56B8A7
  },
};

export function computeTorsoSlice(
  positions: Float32Array,
  edges: Uint16Array,
  levelCm: number,
): TorsoRow | null {
  const height = levelCm / 100;
  const points: [number, number][] = [];
  for (let i = 0; i < edges.length; i += 2) {
    const a = 3 * edges[i]!;
    const b = 3 * edges[i + 1]!;
    const ya = positions[a + 1]! - height;
    const yb = positions[b + 1]! - height;
    if ((ya < 0) === (yb < 0)) continue;
    const t = ya / (ya - yb);
    points.push([
      positions[a]! + t * (positions[b]! - positions[a]!),
      positions[a + 2]! + t * (positions[b + 2]! - positions[a + 2]!),
    ]);
  }
  points.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const half = (items: [number, number][]) => {
    const out: [number, number][] = [];
    for (const p of items) {
      while (out.length >= 2) {
        const a = out[out.length - 2]!;
        const b = out[out.length - 1]!;
        if ((b[0] - a[0]) * (p[1] - a[1]) > (b[1] - a[1]) * (p[0] - a[0])) break;
        out.pop();
      }
      out.push(p);
    }
    out.pop();
    return out;
  };
  const hull = half(points).concat(half([...points].reverse()));
  if (hull.length < 3) return null;
  let girth = 0;
  let prev = hull[hull.length - 1]!;
  for (const p of hull) {
    girth += Math.hypot(p[0] - prev[0], p[1] - prev[1]);
    prev = p;
  }
  const xs = hull.map((p) => p[0]);
  const zs = hull.map((p) => p[1]);
  return {
    height_cm: levelCm,
    girth_cm: girth * 100,
    width_cm: (Math.max(...xs) - Math.min(...xs)) * 100,
    depth_cm: (Math.max(...zs) - Math.min(...zs)) * 100,
    path_xz_m: hull,
  };
}

const sliceMeshCache = new WeakMap<
  BodyModelData,
  { positions: Float32Array; edges: Uint16Array | null }
>();

/** Resolve a horizontal torso slice at any height for both 3D and Overlay views. */
export function resolveTorsoSlice(model: BodyModelData, levelCm: number): TorsoRow | null {
  if (model.torso.length) {
    const first = model.torso[0]!.height_cm;
    const idx = Math.round((levelCm - first) * 2);
    if (idx >= 0 && idx < model.torso.length) {
      const candidate = model.torso[idx]!;
      if (Math.abs(candidate.height_cm - levelCm) < 1e-4) {
        return candidate;
      }
    }
  }

  let cached = sliceMeshCache.get(model);
  if (!cached) {
    const geom = parseGlbGeometry(model.glbBuffer);
    const edges = model.torsoEdgesBase64
      ? new Uint16Array(base64ToArrayBuffer(model.torsoEdgesBase64))
      : null;
    cached = { positions: geom.positions, edges };
    sliceMeshCache.set(model, cached);
  }
  if (cached.edges) {
    const exact = computeTorsoSlice(cached.positions, cached.edges, levelCm);
    if (exact) return exact;
  }

  // Fallback to nearest precomputed row if torso edges are unavailable
  if (model.torso.length) {
    let best = model.torso[0]!;
    let bestDist = Math.abs(best.height_cm - levelCm);
    for (const row of model.torso) {
      const d = Math.abs(row.height_cm - levelCm);
      if (d < bestDist) {
        best = row;
        bestDist = d;
      }
    }
    return best;
  }
  return null;
}

function buildRibbon(points: [number, number, number][], thickness: number): RenderShape {
  const n = [0, 0, 0];
  const c = [0, 0, 0];
  points.forEach((p, i) => {
    const q = points[(i + 1) % points.length]!;
    for (let j = 0; j < 3; j++) {
      const k = (j + 1) % 3;
      const l = (j + 2) % 3;
      n[j]! += (p[k]! - q[k]!) * (p[l]! + q[l]!);
      c[j]! += p[j]! / points.length;
    }
  });
  const mag = Math.hypot(n[0]!, n[1]!, n[2]!) || 1;
  const vertices: number[] = [];
  const ix: number[] = [];
  points.forEach((p, i) => {
    const a = i * 2;
    const b = (a + 2) % (points.length * 2);
    for (const sign of [-1, 1]) {
      for (let j = 0; j < 3; j++) {
        vertices.push(p[j]! + (p[j]! - c[j]!) * 0.032 + (sign * thickness * n[j]!) / mag);
      }
    }
    ix.push(a, b, a + 1, b, b + 1, a + 1);
  });
  return { positions: new Float32Array(vertices), indices: new Uint16Array(ix) };
}

interface LowLevelRenderer {
  prepare: (shape: RenderShape) => PreparedShape;
  start: (
    w: number,
    h: number,
    rotation: Float32Array,
    centre: [number, number, number],
    unit: number,
    theme: Theme3DColors,
  ) => void;
  finish: () => void;
  clear: () => void;
  isWebGL: boolean;
}

function createWebGLRenderer(gl: WebGLRenderingContext): LowLevelRenderer {
  const compile = (type: number, src: string) => {
    const sh = gl.createShader(type)!;
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      throw new Error(gl.getShaderInfoLog(sh) || 'Shader error');
    }
    return sh;
  };
  const prog = gl.createProgram()!;
  gl.attachShader(
    prog,
    compile(
      gl.VERTEX_SHADER,
      `attribute vec3 position, normal;
       uniform mat3 rotation;
       uniform vec3 origin, scale;
       varying vec3 N;
       void main() {
         vec3 p = rotation * (position - origin);
         gl_Position = vec4(p * scale, 1.0);
         N = rotation * normal;
       }`,
    ),
  );
  gl.attachShader(
    prog,
    compile(
      gl.FRAGMENT_SHADER,
      `precision mediump float;
       uniform vec3 color;
       uniform vec3 uShadow, uLight;
       uniform float uSpec, uRim;
       varying vec3 N;
       void main() {
         if (color.r >= 0.0) { gl_FragColor = vec4(color, 1.0); return; }
         vec3 n = normalize(N);
         vec3 l = normalize(vec3(-0.62, 0.92, 0.82));
         float key = max(0.0, dot(n, l));
         float wrap = max(0.0, dot(n, normalize(vec3(1.0, 0.4, -0.6))));
         float light = 0.44 + 0.46 * key + 0.14 * wrap + 0.08 * n.y;
         vec3 tint = mix(uShadow, uLight, smoothstep(0.22, 1.12, light));
         float spec = pow(max(dot(n, normalize(l + vec3(0.0, 0.0, 1.0))), 0.0), 18.0);
         float rim = pow(1.0 - max(0.0, n.z), 3.1);
         gl_FragColor = vec4(tint + uSpec * spec + uRim * rim, 1.0);
       }`,
    ),
  );
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    throw new Error(gl.getProgramInfoLog(prog) || 'Link error');
  }
  gl.useProgram(prog);
  gl.enable(gl.DEPTH_TEST);

  const posLoc = gl.getAttribLocation(prog, 'position');
  const normLoc = gl.getAttribLocation(prog, 'normal');
  const rotLoc = gl.getUniformLocation(prog, 'rotation');
  const originLoc = gl.getUniformLocation(prog, 'origin');
  const scaleLoc = gl.getUniformLocation(prog, 'scale');
  const colorLoc = gl.getUniformLocation(prog, 'color');
  const shadowLoc = gl.getUniformLocation(prog, 'uShadow');
  const lightLoc = gl.getUniformLocation(prog, 'uLight');
  const specLoc = gl.getUniformLocation(prog, 'uSpec');
  const rimLoc = gl.getUniformLocation(prog, 'uRim');

  const makeBuf = (data: ArrayBufferView, target: number) => {
    const id = gl.createBuffer()!;
    gl.bindBuffer(target, id);
    gl.bufferData(target, data, gl.STATIC_DRAW);
    return id;
  };

  return {
    isWebGL: true,
    prepare(shape) {
      const pBuf = makeBuf(shape.positions, gl.ARRAY_BUFFER);
      const nBuf = shape.normals ? makeBuf(shape.normals, gl.ARRAY_BUFFER) : null;
      const iBuf = makeBuf(shape.indices, gl.ELEMENT_ARRAY_BUFFER);
      return {
        draw(rgb) {
          gl.uniform3fv(colorLoc, rgb ?? [-1, 0, 0]);
          gl.bindBuffer(gl.ARRAY_BUFFER, pBuf);
          gl.enableVertexAttribArray(posLoc);
          gl.vertexAttribPointer(posLoc, 3, gl.FLOAT, false, 0, 0);
          if (nBuf) {
            gl.bindBuffer(gl.ARRAY_BUFFER, nBuf);
            gl.enableVertexAttribArray(normLoc);
            gl.vertexAttribPointer(normLoc, 3, gl.FLOAT, false, 0, 0);
          } else {
            gl.disableVertexAttribArray(normLoc);
          }
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, iBuf);
          gl.drawElements(gl.TRIANGLES, shape.indices.length, gl.UNSIGNED_SHORT, 0);
        },
        clear() {
          gl.deleteBuffer(pBuf);
          if (nBuf) gl.deleteBuffer(nBuf);
          gl.deleteBuffer(iBuf);
        },
      };
    },
    start(w, h, rotation, centre, unit, theme) {
      gl.viewport(0, 0, w, h);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.uniformMatrix3fv(rotLoc, false, rotation);
      gl.uniform3fv(originLoc, centre);
      gl.uniform3f(scaleLoc, (unit * 2) / w, (unit * 2) / h, -0.45);
      gl.uniform3fv(shadowLoc, theme.shadow);
      gl.uniform3fv(lightLoc, theme.light);
      gl.uniform1f(specLoc, theme.spec);
      gl.uniform1f(rimLoc, theme.rim);
    },
    finish() {},
    clear() {
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    },
  };
}

function createSoftwareRenderer(canvas: HTMLCanvasElement): LowLevelRenderer {
  const ctx = canvas.getContext('2d')!;
  let width = 0;
  let height = 0;
  let rot: Float32Array | null = null;
  let centre: [number, number, number] = [0, 0, 0];
  let unit = 1;
  let theme: Theme3DColors = THEME_3D_COLORS.light;
  let z: Float32Array | null = null;
  let frame: ImageData | null = null;

  const drawShape = (shape: RenderShape, rgb: [number, number, number] | undefined, points: Float32Array) => {
    if (!rot || !z || !frame) return;
    const { positions: p, normals: n, indices: ix } = shape;
    const [a, b, c, d, e, f, g, h, i] = rot;
    for (let k = 0, j = 0; k < p.length; k += 3, j += 4) {
      const x = p[k]! - centre[0];
      const y = p[k + 1]! - centre[1];
      const v = p[k + 2]! - centre[2];
      points[j] = width * 0.5 + unit * (a! * x + d! * y + g! * v);
      points[j + 1] = height * 0.5 - unit * (b! * x + e! * y + h! * v);
      points[j + 2] = c! * x + f! * y + i! * v;
      if (n) {
        const nx = a! * n[k]! + d! * n[k + 1]! + g! * n[k + 2]!;
        const ny = b! * n[k]! + e! * n[k + 1]! + h! * n[k + 2]!;
        const nz = c! * n[k]! + f! * n[k + 1]! + i! * n[k + 2]!;
        points[j + 3] = Math.min(
          1,
          Math.max(0, 0.25 + 0.62 * Math.max(0, -0.46 * nx + 0.67 * ny + 0.58 * nz) + 0.14 * ny),
        );
      }
    }
    const sh = theme.shadow;
    const lt = theme.light;
    for (let t = 0; t < ix.length; t += 3) {
      const A = 4 * ix[t]!;
      const B = 4 * ix[t + 1]!;
      const C = 4 * ix[t + 2]!;
      const x = points[A]!, y = points[A + 1]!;
      const u = points[B]!, v = points[B + 1]!;
      const s = points[C]!, r = points[C + 1]!;
      const det = (v - r) * (x - s) + (s - u) * (y - r);
      if (Math.abs(det) < 1e-6 || (!rgb && det > 0)) continue;
      const x0 = Math.max(0, Math.ceil(Math.min(x, u, s)));
      const x1 = Math.min(width - 1, Math.floor(Math.max(x, u, s)));
      const y0 = Math.max(0, Math.ceil(Math.min(y, v, r)));
      const y1 = Math.min(height - 1, Math.floor(Math.max(y, v, r)));
      for (let py = y0; py <= y1; py++) {
        for (let px = x0; px <= x1; px++) {
          const m = ((v - r) * (px - s) + (s - u) * (py - r)) / det;
          const l = ((r - y) * (px - s) + (x - s) * (py - r)) / det;
          const o = 1 - m - l;
          if (m < 0 || l < 0 || o < 0) continue;
          const q = py * width + px;
          const depth = m * points[A + 2]! + l * points[B + 2]! + o * points[C + 2]!;
          if (z[q]! >= depth) continue;
          z[q] = depth;
          const L = m * points[A + 3]! + l * points[B + 3]! + o * points[C + 3]!;
          frame.data[q * 4] = rgb ? rgb[0] * 255 : (sh[0] + (lt[0] - sh[0]) * L) * 255;
          frame.data[q * 4 + 1] = rgb ? rgb[1] * 255 : (sh[1] + (lt[1] - sh[1]) * L) * 255;
          frame.data[q * 4 + 2] = rgb ? rgb[2] * 255 : (sh[2] + (lt[2] - sh[2]) * L) * 255;
          frame.data[q * 4 + 3] = 255;
        }
      }
    }
  };

  return {
    isWebGL: false,
    prepare(shape) {
      const p = new Float32Array((4 * shape.positions.length) / 3);
      return {
        draw(rgb) {
          drawShape(shape, rgb, p);
        },
        clear() {},
      };
    },
    start(w, h, r, c, u, t) {
      if (width !== w || height !== h) {
        width = w;
        height = h;
        frame = ctx.createImageData(w, h);
        z = new Float32Array(w * h);
      }
      rot = r;
      centre = c;
      unit = u;
      theme = t;
      z!.fill(-10);
      frame!.data.fill(0);
    },
    finish() {
      if (frame) ctx.putImageData(frame, 0, 0);
    },
    clear() {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
    },
  };
}

export interface DimensionOverlayFrame {
  key: string;
  points: [number, number][];
  line: [number, number][];
  tag: [number, number];
  tx: number;
  ty: number;
  width: number;
  height: number;
}

export interface CalloutAnchor {
  x: number;
  y: number;
  side: 'left' | 'right';
}

export interface FrameState {
  width: number;
  height: number;
  callout: CalloutAnchor | null;
  dimension: DimensionOverlayFrame | null;
}

export class Body3DEngine {
  private readonly canvas: HTMLCanvasElement;
  private readonly renderer: LowLevelRenderer;
  private readonly dprCap: number;
  private assets: Record<string, PreparedShape> = {};
  private positions: Float32Array | null = null;
  private edges: Uint16Array | null = null;
  private paths: Record<string, [number, number, number][]> = {};
  private lengths: Record<string, LengthGuide> = {};
  private torsoRows: TorsoRow[] = [];
  private bodyWidth = 0.6;
  private bodyHeight = 1.7;
  private minY = 0;

  private theme: ThemeMode = 'light';
  private activeKey = 'waist';
  private yaw = 0.38;
  private pitch = 0.05;
  private zoom = 1;
  private targetY = 0.5;
  private autoSpin = false;

  private animFrom: { yaw: number; pitch: number; zoom: number; targetY: number } | null = null;
  private animTo: { yaw: number; pitch: number; zoom: number; targetY: number } | null = null;
  private animStart = 0;
  private readonly animDur = 340;
  private raf: number | null = null;
  private spinRaf: number | null = null;

  private onFrame?: (state: FrameState) => void;
  private onPickZone?: (zone: 'core' | 'upper' | 'lower') => void;
  private resizeObserver: ResizeObserver;
  private lastScreenBounds = { top: 0, bottom: 1, left: 0, right: 1 };

  constructor(
    canvas: HTMLCanvasElement,
    options: {
      theme?: ThemeMode;
      autoSpin?: boolean;
      onFrame?: (state: FrameState) => void;
      onPickZone?: (zone: 'core' | 'upper' | 'lower') => void;
    } = {},
  ) {
    this.canvas = canvas;
    this.theme = options.theme ?? 'light';
    this.autoSpin = options.autoSpin ?? false;
    this.onFrame = options.onFrame;
    this.onPickZone = options.onPickZone;

    const gl = canvas.getContext('webgl', { alpha: true, antialias: true, preserveDrawingBuffer: true });
    this.renderer = gl ? createWebGLRenderer(gl) : createSoftwareRenderer(canvas);
    this.dprCap = gl ? 2.25 : 1.35;

    this.bindInput();
    this.resizeObserver = new ResizeObserver(() => this.requestRender());
    this.resizeObserver.observe(canvas);
  }

  private bindInput(): void {
    const pointers = new Map<number, { x: number; y: number }>();
    let drag: {
      pointerId: number;
      x0: number;
      y0: number;
      yaw0: number;
      pitch0: number;
      downAt: number;
      maxMove: number;
      hadMultiTouch: boolean;
    } | null = null;
    let pinch: { dist0: number; zoom0: number } | null = null;

    const getPinchDist = (): number => {
      const pts = Array.from(pointers.values());
      if (pts.length < 2) return 0;
      return Math.hypot(pts[0]!.x - pts[1]!.x, pts[0]!.y - pts[1]!.y);
    };

    this.canvas.addEventListener('pointerdown', (e) => {
      this.stopAutoSpin();
      this.animTo = null;
      this.canvas.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

      if (pointers.size === 1) {
        pinch = null;
        drag = {
          pointerId: e.pointerId,
          x0: e.clientX,
          y0: e.clientY,
          yaw0: this.yaw,
          pitch0: this.pitch,
          downAt: performance.now(),
          maxMove: 0,
          hadMultiTouch: false,
        };
      } else if (pointers.size >= 2) {
        if (drag) drag.hadMultiTouch = true;
        drag = null;
        const dist0 = getPinchDist();
        if (dist0 > 8) {
          pinch = { dist0, zoom0: this.zoom };
        }
      }
    });

    this.canvas.addEventListener('pointermove', (e) => {
      if (!pointers.has(e.pointerId)) return;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

      if (pointers.size >= 2 && pinch) {
        const dist = getPinchDist();
        if (dist > 8 && pinch.dist0 > 8) {
          this.zoom = Math.max(0.72, Math.min(3.0, pinch.zoom0 * (dist / pinch.dist0)));
          this.requestRender();
        }
        return;
      }

      if (drag && drag.pointerId === e.pointerId) {
        const d = Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0);
        if (d > drag.maxMove) drag.maxMove = d;
        this.yaw = drag.yaw0 + (e.clientX - drag.x0) * 0.011;
        this.pitch = Math.max(-0.58, Math.min(0.58, drag.pitch0 + (e.clientY - drag.y0) * 0.006));
        this.requestRender();
      }
    });

    const endPointer = (e: PointerEvent, allowTap: boolean) => {
      pointers.delete(e.pointerId);

      // Clean handoff when releasing one finger from a pinch back to single-finger orbit
      if (pointers.size === 1) {
        pinch = null;
        const [remId, remPt] = Array.from(pointers.entries())[0]!;
        drag = {
          pointerId: remId,
          x0: remPt.x,
          y0: remPt.y,
          yaw0: this.yaw,
          pitch0: this.pitch,
          downAt: performance.now(),
          maxMove: 99,
          hadMultiTouch: true,
        };
        return;
      }

      if (pointers.size === 0) {
        pinch = null;
        const finished = drag;
        drag = null;
        if (
          allowTap &&
          finished &&
          !finished.hadMultiTouch &&
          finished.maxMove <= 4 &&
          performance.now() - finished.downAt <= 220 &&
          this.onPickZone
        ) {
          const rect = this.canvas.getBoundingClientRect();
          const py = e.clientY - rect.top;
          const px = e.clientX - rect.left;
          const { top, bottom, left, right } = this.lastScreenBounds;
          if (px >= left - 18 && px <= right + 18 && py >= top - 12 && py <= bottom + 12) {
            const frac = (bottom - py) / Math.max(20, bottom - top);
            if (frac < 0.46) this.onPickZone('lower');
            else if (frac > 0.77) this.onPickZone('upper');
            else {
              const centerX = (left + right) / 2;
              const halfW = (right - left) / 2;
              if (Math.abs(px - centerX) > halfW * 0.55) this.onPickZone('upper');
              else this.onPickZone('core');
            }
          }
        }
      }
    };

    this.canvas.addEventListener('pointerup', (e) => endPointer(e, true));
    this.canvas.addEventListener('pointercancel', (e) => endPointer(e, false));
    this.canvas.addEventListener('lostpointercapture', (e) => endPointer(e, false));
    this.canvas.addEventListener(
      'wheel',
      (e) => {
        e.preventDefault();
        this.stopAutoSpin();
        this.animTo = null;
        this.zoom = Math.max(0.72, Math.min(3.0, this.zoom * (e.deltaY < 0 ? 1.08 : 1 / 1.08)));
        this.requestRender();
      },
      { passive: false },
    );
  }

  load(model: BodyModelData): void {
    this.clearShapes();
    const geom = parseGlbGeometry(model.glbBuffer);
    this.positions = geom.positions;
    this.bodyWidth = Math.max(0.35, geom.width);
    this.bodyHeight = Math.max(1.0, geom.height);
    this.minY = geom.min[1];
    this.paths = { ...model.paths };
    this.lengths = { ...model.lengths };
    this.torsoRows = model.torso;
    this.edges = model.torsoEdgesBase64 ? new Uint16Array(base64ToArrayBuffer(model.torsoEdgesBase64)) : null;

    this.assets.body = this.renderer.prepare({
      positions: geom.positions,
      normals: geom.normals,
      indices: geom.indices,
    });
    for (const [key, pts] of Object.entries(model.paths)) {
      if (pts.length >= 3) {
        this.assets[key] = this.renderer.prepare(buildRibbon(pts, 0.0032 * this.bodyHeight));
      }
    }
    this.requestRender();
    if (this.autoSpin) this.startAutoSpin();
  }

  setTheme(theme: ThemeMode): void {
    this.theme = theme;
    this.requestRender();
  }

  setActive(key: string, animate = false, preset?: CameraPresetId): void {
    this.activeKey = key;
    if (animate && preset) {
      this.animateToPreset(preset);
    } else {
      this.requestRender();
    }
  }

  setSliceRow(row: TorsoRow | null): TorsoRow | null {
    if (!row) return null;
    this.activeKey = 'slice';
    const pts: [number, number, number][] = row.path_xz_m.map(([x, z]) => [x, row.height_cm / 100, z]);
    this.assets.slice?.clear();
    this.paths.slice = pts;
    this.assets.slice = this.renderer.prepare(buildRibbon(pts, 0.0032 * this.bodyHeight));
    this.requestRender();
    return row;
  }

  setSliceLevel(levelCm: number): TorsoRow | null {
    let row: TorsoRow | null = null;
    if (this.torsoRows.length) {
      const idx = Math.round((levelCm - this.torsoRows[0]!.height_cm) * 2);
      if (idx >= 0 && idx < this.torsoRows.length) {
        const candidate = this.torsoRows[idx]!;
        if (Math.abs(candidate.height_cm - levelCm) < 1e-4) {
          row = candidate;
        }
      }
    }
    if (!row && this.positions && this.edges) {
      row = computeTorsoSlice(this.positions, this.edges, levelCm);
    }
    return this.setSliceRow(row);
  }

  setViewAngle(angle: 'front' | 'angle' | 'side' | 'back'): void {
    this.stopAutoSpin();
    const map: Record<typeof angle, CameraPresetId> = {
      front: 'full_front',
      angle: 'full_angle',
      side: 'torso_side',
      back: 'torso_back',
    };
    const preset = CAMERA_PRESETS[map[angle]];
    this.animateTo({ yaw: preset.yaw, pitch: 0.03, zoom: 1.0, targetY: 0.5 });
  }

  animateToPreset(presetId: CameraPresetId): void {
    this.stopAutoSpin();
    const p = CAMERA_PRESETS[presetId] ?? CAMERA_PRESETS.full_angle;
    this.animateTo(p);
  }

  /** Direct frame-accurate camera positioning for scripted 3D animations (e.g. voice rehearsal). */
  setCameraImmediate(yaw: number, pitch = 0.04, zoom = 1.0, targetY = 0.5): void {
    this.stopAutoSpin();
    this.animTo = null;
    this.yaw = yaw;
    this.pitch = pitch;
    this.zoom = zoom;
    this.targetY = targetY;
    this.render();
  }

  private animateTo(target: { yaw: number; pitch: number; zoom: number; targetY: number }): void {
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduced) {
      this.yaw = target.yaw;
      this.pitch = target.pitch;
      this.zoom = target.zoom;
      this.targetY = target.targetY;
      this.animTo = null;
      this.requestRender();
      return;
    }
    this.animFrom = { yaw: this.yaw, pitch: this.pitch, zoom: this.zoom, targetY: this.targetY };
    let dYaw = target.yaw - this.yaw;
    while (dYaw > Math.PI) dYaw -= Math.PI * 2;
    while (dYaw < -Math.PI) dYaw += Math.PI * 2;
    this.animTo = {
      yaw: this.yaw + dYaw,
      pitch: target.pitch,
      zoom: target.zoom,
      targetY: target.targetY,
    };
    this.animStart = performance.now();
    this.requestRender();
  }

  private startAutoSpin(): void {
    this.stopAutoSpin();
    let prev = performance.now();
    const tick = (now: number) => {
      if (!this.autoSpin) return;
      const dt = Math.min(50, now - prev);
      prev = now;
      this.yaw += dt * 0.00028;
      this.render();
      this.spinRaf = requestAnimationFrame(tick);
    };
    this.spinRaf = requestAnimationFrame(tick);
  }

  stopAutoSpin(): void {
    this.autoSpin = false;
    if (this.spinRaf !== null) {
      cancelAnimationFrame(this.spinRaf);
      this.spinRaf = null;
    }
  }

  requestRender(): void {
    if (this.raf !== null) return;
    this.raf = requestAnimationFrame(() => {
      this.raf = null;
      this.render();
    });
  }

  private rotationMatrix(): Float32Array {
    const co = Math.cos(this.yaw);
    const si = Math.sin(this.yaw);
    const cx = Math.cos(this.pitch);
    const sx = Math.sin(this.pitch);
    return new Float32Array([co, sx * si, -cx * si, 0, cx, sx, si, -sx * co, cx * co]);
  }

  render(): void {
    if (this.animTo && this.animFrom) {
      const t = Math.min(1, (performance.now() - this.animStart) / this.animDur);
      const e = 1 - Math.pow(1 - t, 3);
      this.yaw = this.animFrom.yaw + (this.animTo.yaw - this.animFrom.yaw) * e;
      this.pitch = this.animFrom.pitch + (this.animTo.pitch - this.animFrom.pitch) * e;
      this.zoom = this.animFrom.zoom + (this.animTo.zoom - this.animFrom.zoom) * e;
      this.targetY = this.animFrom.targetY + (this.animTo.targetY - this.animFrom.targetY) * e;
      if (t < 1) {
        this.requestRender();
      } else {
        this.animTo = null;
      }
    }

    const c = this.canvas;
    if (!this.assets.body || !c.clientWidth || !c.clientHeight) return;
    const cssW = c.clientWidth;
    const cssH = c.clientHeight;
    const dpr = Math.min(this.dprCap, Math.max(window.devicePixelRatio || 1, 1.5));
    const w = Math.round(cssW * dpr);
    const h = Math.round(cssH * dpr);
    if (c.width !== w || c.height !== h) {
      c.width = w;
      c.height = h;
    }

    const rot = this.rotationMatrix();
    const safeH = Math.max(120, cssH - 104);
    const baseUnit = Math.min((0.92 * safeH) / this.bodyHeight, (0.86 * cssW) / this.bodyWidth);
    const unitCss = baseUnit * this.zoom;
    const centre: [number, number, number] = [0, this.minY + this.bodyHeight * this.targetY, 0];

    // If zoomed in on a girth path, subtly center toward that loop horizontally too
    const activePath = this.paths[this.activeKey];
    if (this.zoom > 1.05 && activePath?.length) {
      const xs = activePath.map((p) => p[0]);
      const zs = activePath.map((p) => p[2]);
      const midX = (Math.min(...xs) + Math.max(...xs)) / 2;
      const midZ = (Math.min(...zs) + Math.max(...zs)) / 2;
      const blend = Math.min(1, this.zoom - 1);
      centre[0] += midX * blend;
      centre[2] += midZ * blend;
    }

    const pal = THEME_3D_COLORS[this.theme];
    this.renderer.start(w, h, rot, centre, unitCss * dpr, pal);
    this.assets.body.draw();

    // Draw context + active tapes with zero clutter
    if (this.activeKey === 'none') {
      // Clean sculptural mannequin only (used in 3D posture rehearsal)
    } else if (this.activeKey === 'main') {
      for (const k of ['chest', 'waist', 'hip']) {
        this.assets[k]?.draw(pal.tapeActive);
      }
    } else if (this.activeKey === 'slice') {
      this.assets.slice?.draw(pal.tapeRuler);
    } else {
      for (const ghost of ['chest', 'waist', 'hip']) {
        if (ghost !== this.activeKey && !this.lengths[this.activeKey]) {
          this.assets[ghost]?.draw(pal.tapeGhost);
        }
      }
      this.assets[this.activeKey]?.draw(pal.tapeActive);
    }
    this.renderer.finish();

    // Project 3D coordinates into CSS pixels for SVG length guides, callout pill, and click zones
    const project = (pt: [number, number, number]): [number, number] => {
      const x = pt[0] - centre[0];
      const y = pt[1] - centre[1];
      const z = pt[2] - centre[2];
      const sx = cssW * 0.5 + unitCss * (rot[0]! * x + rot[3]! * y + rot[6]! * z);
      const sy = cssH * 0.5 - unitCss * (rot[1]! * x + rot[4]! * y + rot[7]! * z);
      return [sx, sy];
    };

    const topPt = project([0, this.minY + this.bodyHeight, 0]);
    const botPt = project([0, this.minY, 0]);
    const leftPt = project([-this.bodyWidth * 0.5, this.minY + this.bodyHeight * 0.5, 0]);
    const rightPt = project([this.bodyWidth * 0.5, this.minY + this.bodyHeight * 0.5, 0]);
    this.lastScreenBounds = {
      top: Math.min(topPt[1], botPt[1]),
      bottom: Math.max(topPt[1], botPt[1]),
      left: Math.min(leftPt[0], rightPt[0]),
      right: Math.max(leftPt[0], rightPt[0]),
    };

    // Compute length overlay OR girth callout anchor
    let dimension: DimensionOverlayFrame | null = null;
    let callout: CalloutAnchor | null = null;

    const lengthGuide = this.lengths[this.activeKey];
    if (lengthGuide && lengthGuide.points.length >= 2) {
      const anchors = lengthGuide.points.map((pt) => project(pt));
      const vertical = this.activeKey === 'height' || this.activeKey === 'crotch_height';
      const breadth = this.activeKey === 'shoulder_width';
      let line: [number, number][];
      let tag: [number, number];
      if (vertical) {
        const railX = Math.min(cssW - 48, this.lastScreenBounds.right + 30);
        line = anchors.map(([, y]) => [railX, y]);
        tag = [railX, (anchors[0]![1] + anchors[anchors.length - 1]![1]) / 2];
      } else if (breadth) {
        const railY = Math.max(58, this.lastScreenBounds.top - 16);
        line = anchors.map(([x]) => [x, railY]);
        tag = [(anchors[0]![0] + anchors[1]![0]) / 2, railY - 18];
      } else {
        const a = anchors[0]!;
        const b = anchors[anchors.length - 1]!;
        const dx = b[0] - a[0];
        const dy = b[1] - a[1];
        const span = Math.hypot(dx, dy) || 1;
        const sign = (a[0] + b[0] < cssW ? -1 : 1) * (dy < 0 ? -1 : 1);
        const nx = (sign * dy) / span;
        const ny = (-sign * dx) / span;
        const offset = 28;
        line = anchors.map(([x, y]) => [x + nx * offset, y + ny * offset]);
        tag = [(line[0]![0] + line[line.length - 1]![0]) / 2 + nx * 24, (line[0]![1] + line[line.length - 1]![1]) / 2 + ny * 24];
      }
      dimension = {
        key: this.activeKey,
        points: anchors,
        line,
        tag: [Math.max(56, Math.min(cssW - 56, tag[0])), Math.max(60, Math.min(cssH - 46, tag[1]))],
        tx: 0,
        ty: 0,
        width: cssW,
        height: cssH,
      };
    } else if (activePath?.length && this.activeKey !== 'main' && this.activeKey !== 'slice') {
      const projected = activePath.map((pt) => project(pt));
      let rightMost = projected[0]!;
      let leftMost = projected[0]!;
      for (const p of projected) {
        if (p[0] > rightMost[0]) rightMost = p;
        if (p[0] < leftMost[0]) leftMost = p;
      }
      const useRight = rightMost[0] + 124 < cssW;
      const anchor = useRight ? rightMost : leftMost;
      callout = {
        x: Math.max(82, Math.min(cssW - 82, anchor[0] + (useRight ? 62 : -62))),
        y: Math.max(62, Math.min(cssH - 54, anchor[1])),
        side: useRight ? 'right' : 'left',
      };
    }

    this.onFrame?.({ width: cssW, height: cssH, callout, dimension });
  }

  /** Render a clean offscreen snapshot at a given yaw for the privacy-safe PNG share card. */
  static renderOffscreenSnapshot(
    model: BodyModelData,
    options: { width: number; height: number; yaw: number; theme: ThemeMode; highlightKeys: string[] },
  ): HTMLCanvasElement {
    const canvas = document.createElement('canvas');
    canvas.width = options.width;
    canvas.height = options.height;
    const geom = parseGlbGeometry(model.glbBuffer);
    const gl = canvas.getContext('webgl', { alpha: true, antialias: true, preserveDrawingBuffer: true });
    const renderer = gl ? createWebGLRenderer(gl) : createSoftwareRenderer(canvas);
    const bodyShape = renderer.prepare({
      positions: geom.positions,
      normals: geom.normals,
      indices: geom.indices,
    });
    const ribbons: PreparedShape[] = [];
    for (const key of options.highlightKeys) {
      const pts = model.paths[key];
      if (pts?.length) {
        ribbons.push(renderer.prepare(buildRibbon(pts, 0.0036 * geom.height)));
      }
    }
    const co = Math.cos(options.yaw);
    const si = Math.sin(options.yaw);
    const rot = new Float32Array([co, 0, -si, 0, 1, 0, si, 0, co]);
    const unit = Math.min((0.88 * options.height) / geom.height, (0.86 * options.width) / Math.max(0.35, geom.width));
    const centre: [number, number, number] = [0, geom.min[1] + geom.height * 0.5, 0];
    const pal = THEME_3D_COLORS[options.theme];

    renderer.start(options.width, options.height, rot, centre, unit, pal);
    bodyShape.draw();
    for (const r of ribbons) r.draw(pal.tapeActive);
    renderer.finish();

    bodyShape.clear();
    for (const r of ribbons) r.clear();
    return canvas;
  }

  private clearShapes(): void {
    for (const item of Object.values(this.assets)) item.clear();
    this.assets = {};
    this.renderer.clear();
  }

  dispose(): void {
    this.stopAutoSpin();
    if (this.raf !== null) cancelAnimationFrame(this.raf);
    this.resizeObserver.disconnect();
    this.clearShapes();
  }
}
