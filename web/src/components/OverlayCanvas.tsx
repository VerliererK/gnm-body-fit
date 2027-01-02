import { useEffect, useRef, useState } from 'react';
import { text } from '../data/i18n';
import { formatLength, MEASUREMENT_BY_ID, type Lang, type Unit } from '../data/measurements';
import type { BodyModelData, ProjectedTape, ThemeMode, TorsoRow } from '../engine/types';

export interface OverlayCanvasProps {
  model: BodyModelData;
  theme: ThemeMode;
  lang: Lang;
  unit: Unit;
  activeKey: string;
  sliceRow: TorsoRow | null;
}

const OVERLAY_SITES = ['chest', 'waist', 'natural_waist', 'hip'];

function projectTape(
  path: [number, number, number][],
  camera: {
    axis: number;
    distance: number;
    height: number;
    scale: [number, number];
    centre: [number, number];
  },
): ProjectedTape {
  const { axis, distance, height, scale, centre } = camera;
  const first = path[0]!;
  const last = path[path.length - 1]!;
  const ring =
    first[0] === last[0] && first[1] === last[1] && first[2] === last[2] ? path.slice(0, -1) : path;
  const depth = ring.map((p) => p[2 - axis]!);
  const points: [number, number][] = ring.map((p, i) => {
    const z = 1 / (1 - depth[i]! / distance);
    return [centre[0] + scale[0] * p[axis]! * z, centre[1] + scale[1] * (p[1] - height) * z];
  });
  const xs = points.map((p) => p[0]);
  const a = xs.indexOf(Math.min(...xs));
  const b = xs.indexOf(Math.max(...xs));
  const lo = Math.min(a, b);
  const hi = Math.max(a, b);
  const seg1 = points.slice(lo, hi + 1);
  const seg2 = points.slice(hi).concat(points.slice(0, lo + 1));
  const mean = (arr: number[]) => arr.reduce((s, v) => s + v, 0) / arr.length;
  const d1 = depth.slice(lo, hi + 1);
  const d2 = depth.slice(hi).concat(depth.slice(0, lo + 1));
  return mean(d1) >= mean(d2) ? { near: seg1, far: seg2 } : { near: seg2, far: seg1 };
}

export function extractForegroundMaskFromRgba(
  data: Uint8ClampedArray,
  width: number,
  height: number,
): Uint8Array {
  const mask = new Uint8Array(width * height);
  for (let i = 0; i < mask.length; i++) {
    const j = i * 4;
    // Demo mask PNGs encode white silhouette on opaque black background; strip black backdrop.
    if (data[j + 3]! > 128 && data[j]! + data[j + 1]! + data[j + 2]! > 384) {
      mask[i] = 1;
    }
  }
  return mask;
}

export function buildSilhouetteCanvas(
  width: number,
  height: number,
  mask: Uint8Array,
  dark: boolean,
): HTMLCanvasElement {
  const layer = document.createElement('canvas');
  layer.width = width;
  layer.height = height;
  const ctx = layer.getContext('2d')!;
  const pixels = ctx.createImageData(width, height);
  const [r, g, b] = dark ? [98, 106, 118] : [188, 182, 173];
  for (let i = 0; i < mask.length; i++) {
    if (!mask[i]) continue;
    const j = i * 4;
    pixels.data[j] = r;
    pixels.data[j + 1] = g;
    pixels.data[j + 2] = b;
    pixels.data[j + 3] = 255;
  }
  ctx.putImageData(pixels, 0, 0);
  return layer;
}

interface ExtractedDemoMask {
  width: number;
  height: number;
  mask: Uint8Array;
}

function extractDemoMaskFromImage(img: HTMLImageElement): ExtractedDemoMask | null {
  const width = img.naturalWidth || img.width;
  const height = img.naturalHeight || img.height;
  if (!width || !height) return null;
  try {
    const tmp = document.createElement('canvas');
    tmp.width = width;
    tmp.height = height;
    const ctx = tmp.getContext('2d', { willReadFrequently: true });
    if (!ctx) return null;
    ctx.drawImage(img, 0, 0, width, height);
    const { data } = ctx.getImageData(0, 0, width, height);
    return { width, height, mask: extractForegroundMaskFromRgba(data, width, height) };
  } catch {
    return null;
  }
}

function drawStroke(
  ctx: CanvasRenderingContext2D,
  pts: [number, number][],
  color: string,
  width: number,
  dashed: boolean,
  zoom: number,
) {
  ctx.strokeStyle = color;
  ctx.lineWidth = width / zoom;
  ctx.setLineDash(dashed ? [8 / zoom, 7 / zoom] : []);
  ctx.beginPath();
  for (const [x, y] of pts) ctx.lineTo(x, y);
  ctx.stroke();
}

export function OverlayCanvas({ model, theme, lang, unit, activeKey, sliceRow }: OverlayCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [showPhoto, setShowPhoto] = useState(false);
  const [zoomTorso, setZoomTorso] = useState(false);
  const [demoMasks, setDemoMasks] = useState<[ExtractedDemoMask, ExtractedDemoMask] | null>(null);

  const hasPhotos = Boolean(
    model.sourceViews &&
      (model.sourceViews.front.source === 'ppmattingv2' ||
        model.sourceViews.front.source === 'alpha' ||
        model.sourceViews.side.source === 'ppmattingv2' ||
        model.sourceViews.side.source === 'alpha'),
  );

  // Load demo mask PNGs and strip opaque black background so front & side align cleanly without mismatched boxes
  useEffect(() => {
    if (!model.demoMaskUrls || model.sourceViews) {
      setDemoMasks(null);
      return;
    }
    let alive = true;
    const load = (src: string) =>
      new Promise<HTMLImageElement>((resolve, reject) => {
        const img = new Image();
        img.onload = () => resolve(img);
        img.onerror = reject;
        img.src = src;
      });
    Promise.all([load(model.demoMaskUrls.front), load(model.demoMaskUrls.side)])
      .then(([frontImg, sideImg]) => {
        if (!alive) return;
        const frontMask = extractDemoMaskFromImage(frontImg);
        const sideMask = extractDemoMaskFromImage(sideImg);
        if (frontMask && sideMask) {
          setDemoMasks([frontMask, sideMask]);
        }
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [model]);

  const effectiveKey =
    activeKey === 'slice' && sliceRow
      ? 'slice'
      : OVERLAY_SITES.includes(activeKey)
        ? activeKey
        : 'waist';

  useEffect(() => {
    const canvas = canvasRef.current;
    const proj = model.projection;
    if (!canvas || !proj) return;
    const { views, width, height } = proj;
    const ratio = 2;
    if (canvas.width !== width * ratio || canvas.height !== height * ratio) {
      canvas.width = width * ratio;
      canvas.height = height * ratio;
    }
    const ctx = canvas.getContext('2d', { alpha: false })!;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const dark = theme === 'dark';
    ctx.fillStyle = dark ? '#16181C' : '#EFECE5';
    ctx.fillRect(0, 0, width, height);
    ctx.lineJoin = ctx.lineCap = 'round';

    const panel = width / 2;
    const tapes = views.map((v) =>
      effectiveKey === 'slice' && sliceRow
        ? projectTape(
            sliceRow.path_xz_m.map(([x, z]) => [x, sliceRow.height_cm / 100, z]),
            v.camera,
          )
        : v.lines[effectiveKey] ?? v.lines.waist!,
    );
    const allPts = tapes.flatMap((tape, i) =>
      tape.near.concat(tape.far).map(([x, y]) => [Math.abs(x - (i + 0.5) * panel), y] as [number, number]),
    );
    const extent = Math.max(1, ...allPts.map((p) => p[0]));
    const zoom = zoomTorso ? Math.max(1, Math.min(2.35, (panel * 0.41) / extent)) : 1;
    const ys = allPts.map((p) => p[1]);
    const mid = zoomTorso ? (Math.min(...ys) + Math.max(...ys)) * 0.5 : height * 0.5;

    const sources = model.sourceViews ? [model.sourceViews.front, model.sourceViews.side] : null;
    const outlineColor = dark ? '#56B8A7' : '#2E5D57';
    const tapeColor = dark ? '#E5A035' : '#C4452C';
    const haloColor = dark ? 'rgba(19,20,22,0.85)' : 'rgba(250,248,244,0.92)';

    // Subtle ground/feet baseline in full-length view matching mesh.mjs normalized projection floor (y = 45 + 540 = 585)
    if (!zoomTorso) {
      const floorY = 585;
      ctx.strokeStyle = dark ? 'rgba(70, 76, 88, 0.55)' : 'rgba(194, 185, 172, 0.75)';
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(20, floorY);
      ctx.lineTo(width - 20, floorY);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    views.forEach((view, i) => {
      const centre = (i + 0.5) * panel;
      ctx.save();
      ctx.beginPath();
      ctx.rect(i * panel + 2, 0, panel - 4, height);
      ctx.clip();
      ctx.translate(centre, height / 2);
      ctx.scale(zoom, zoom);
      ctx.translate(-centre, -mid);

      if (sources) {
        const src = sources[i]!;
        const img =
          showPhoto && (src.source === 'ppmattingv2' || src.source === 'alpha')
            ? src.canvas
            : buildSilhouetteCanvas(src.canvas.width, src.canvas.height, src.profile.mask, dark);
        ctx.drawImage(img, ...view.image_rect);
      } else if (demoMasks) {
        const dm = demoMasks[i]!;
        const layer = buildSilhouetteCanvas(dm.width, dm.height, dm.mask, dark);
        ctx.drawImage(layer, ...view.image_rect);
      }

      for (const edge of view.boundary) {
        drawStroke(ctx, edge, haloColor, 7.5, false, zoom);
        drawStroke(ctx, edge, outlineColor, 4, false, zoom);
      }
      const tape = tapes[i]!;
      drawStroke(ctx, tape.far, haloColor, 5.5, true, zoom);
      drawStroke(ctx, tape.far, tapeColor, 2.8, true, zoom);
      drawStroke(ctx, tape.near, haloColor, 9.5, false, zoom);
      drawStroke(ctx, tape.near, tapeColor, 5.2, false, zoom);
      ctx.restore();
    });

    // Subtle divider between front & side
    ctx.strokeStyle = dark ? '#2E323A' : '#DDD6CB';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(panel, 18);
    ctx.lineTo(panel, height - 18);
    ctx.stroke();
  }, [model, theme, effectiveKey, sliceRow, showPhoto, zoomTorso, demoMasks]);

  const readingCm =
    effectiveKey === 'slice' && sliceRow
      ? sliceRow.girth_cm
      : model.values_cm[effectiveKey] ?? 0;
  const levelCm =
    effectiveKey === 'slice' && sliceRow
      ? sliceRow.height_cm
      : model.section_heights_cm[effectiveKey] ?? 0;
  const label =
    effectiveKey === 'slice'
      ? text('freeRuler', lang)
      : MEASUREMENT_BY_ID[effectiveKey]?.label[lang] ?? effectiveKey;

  return (
    <div
      className="relative w-full h-full flex flex-col items-center justify-center p-3 pb-10"
      style={{ paddingTop: 'calc(env(safe-area-inset-top, 0px) + 56px)' }}
    >
      <div className="flex-1 min-h-0 w-full flex items-center justify-center">
        <div
          className="relative max-w-full max-h-full aspect-[720/640] rounded-2xl overflow-hidden border"
          style={{ borderColor: 'var(--border-hairline)' }}
        >
          <canvas ref={canvasRef} className="w-full h-full block" />
          <div
            className="absolute top-2.5 left-3 text-xs font-medium px-2 py-0.5 rounded-full glass-surface"
            style={{ color: 'var(--ink-secondary)' }}
          >
            {text('front', lang)}
          </div>
          <div
            className="absolute top-2.5 right-3 text-xs font-medium px-2 py-0.5 rounded-full glass-surface"
            style={{ color: 'var(--ink-secondary)' }}
          >
            {text('side', lang)}
          </div>
        </div>
      </div>

      {/* Bottom compact controls for Overlay */}
      <div className="shrink-0 mt-2.5 flex flex-wrap items-center justify-center gap-2 text-xs">
        <span className="glass-surface px-3 py-1 rounded-full tnum font-medium" style={{ color: 'var(--ink-primary)' }}>
          {label} {formatLength(readingCm, unit)} {unit} ·{' '}
          <span style={{ color: 'var(--ink-secondary)' }}>
            {lang === 'zh-TW' ? '離地' : 'Floor'} {formatLength(levelCm, unit)} {unit}
          </span>
        </span>
        <button
          type="button"
          onClick={() => setZoomTorso((z) => !z)}
          className="glass-surface px-3 py-1 rounded-full font-medium transition hover:opacity-80 cursor-pointer"
          style={{ color: 'var(--ink-primary)' }}
        >
          {zoomTorso ? text('fullLength', lang) : text('zoomTorso', lang)}
        </button>
        {hasPhotos && (
          <button
            type="button"
            onClick={() => setShowPhoto((v) => !v)}
            className="glass-surface px-3 py-1 rounded-full font-medium transition hover:opacity-80 cursor-pointer"
            style={{ color: showPhoto ? 'var(--accent-tape)' : 'var(--ink-primary)' }}
          >
            {showPhoto ? text('showMasks', lang) : text('showPhotos', lang)}
          </button>
        )}
      </div>
    </div>
  );
}
