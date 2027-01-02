import { useEffect, useRef, useState } from 'react';
import { Brush, Eraser, Hand, Redo2, RotateCcw, Undo2, X, ZoomIn, ZoomOut } from 'lucide-react';
import type { Lang } from '../data/measurements';
import { identicalMasks, MaskHistory } from '../engine/maskHistory';
import type { ViewPhotoEntry, ViewSlot } from '../engine/types';

export interface MaskEditorModalProps {
  open: boolean;
  view: ViewSlot;
  entry: ViewPhotoEntry | null;
  lang: Lang;
  onClose: () => void;
  onApply: (mask: Uint8Array, edited: boolean) => void;
}

export function MaskEditorModal({ open, view, entry, lang, onClose, onApply }: MaskEditorModalProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const historyRef = useRef<MaskHistory | null>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const dragRef = useRef<{ lastX: number; lastY: number; imgPt?: { x: number; y: number } } | null>(null);

  const [tool, setTool] = useState<'keep' | 'erase' | 'pan'>('keep');
  const [brushSize, setBrushSize] = useState(28);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [rev, setRev] = useState(0);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const redrawOverlay = () => {
    const hist = historyRef.current;
    const ov = overlayCanvasRef.current;
    if (!hist || !ov) return;
    const ctx = ov.getContext('2d')!;
    const img = ctx.createImageData(hist.width, hist.height);
    for (let i = 0; i < hist.width * hist.height; i++) {
      if (hist.pixel(i)) {
        const j = i * 4;
        img.data[j] = 46;
        img.data[j + 1] = 158;
        img.data[j + 2] = 132;
        img.data[j + 3] = 138;
      }
    }
    ctx.putImageData(img, 0, 0);
  };

  const renderCanvas = () => {
    const canvas = canvasRef.current;
    const ov = overlayCanvasRef.current;
    if (!canvas || !entry || !ov) return;
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.round(rect.width * dpr));
    const h = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext('2d')!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#141311';
    ctx.fillRect(0, 0, rect.width, rect.height);

    const baseScale = Math.min((rect.width - 24) / entry.canvas.width, (rect.height - 24) / entry.canvas.height);
    const scale = baseScale * zoom;
    const drawW = entry.canvas.width * scale;
    const drawH = entry.canvas.height * scale;
    const ox = (rect.width - drawW) / 2 + pan.x;
    const oy = (rect.height - drawH) / 2 + pan.y;

    ctx.drawImage(entry.canvas, ox, oy, drawW, drawH);
    ctx.drawImage(ov, ox, oy, drawW, drawH);
  };

  useEffect(() => {
    if (!open || !entry) return;
    const hist = new MaskHistory(entry.mask, entry.canvas.width, entry.canvas.height);
    historyRef.current = hist;
    const ov = document.createElement('canvas');
    ov.width = entry.canvas.width;
    ov.height = entry.canvas.height;
    overlayCanvasRef.current = ov;
    setZoom(1);
    setPan({ x: 0, y: 0 });
    setTool('keep');
    redrawOverlay();
    setRev((r) => r + 1);
  }, [open, entry]);

  useEffect(() => {
    if (open) renderCanvas();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, zoom, pan, rev]);

  if (!open || !entry) return null;

  const toImagePoint = (clientX: number, clientY: number) => {
    const canvas = canvasRef.current!;
    const rect = canvas.getBoundingClientRect();
    const baseScale = Math.min((rect.width - 24) / entry.canvas.width, (rect.height - 24) / entry.canvas.height);
    const scale = baseScale * zoom;
    const drawW = entry.canvas.width * scale;
    const drawH = entry.canvas.height * scale;
    const ox = (rect.width - drawW) / 2 + pan.x;
    const oy = (rect.height - drawH) / 2 + pan.y;
    return {
      x: (clientX - rect.left - ox) / scale,
      y: (clientY - rect.top - oy) / scale,
      scale,
    };
  };

  const onPointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    if (tool === 'pan') {
      dragRef.current = { lastX: e.clientX, lastY: e.clientY };
      return;
    }
    const pt = toImagePoint(e.clientX, e.clientY);
    dragRef.current = { lastX: e.clientX, lastY: e.clientY, imgPt: pt };
    const hist = historyRef.current;
    if (hist) {
      const diameter = Math.max(4, brushSize / pt.scale);
      if (hist.draw(pt, pt, diameter, tool === 'keep')) {
        redrawOverlay();
        renderCanvas();
      }
    }
  };

  const onPointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const st = dragRef.current;
    if (!st) return;
    if (tool === 'pan') {
      const dx = e.clientX - st.lastX;
      const dy = e.clientY - st.lastY;
      st.lastX = e.clientX;
      st.lastY = e.clientY;
      setPan((p) => ({ x: p.x + dx, y: p.y + dy }));
      return;
    }
    const pt = toImagePoint(e.clientX, e.clientY);
    const hist = historyRef.current;
    if (hist && st.imgPt) {
      const diameter = Math.max(4, brushSize / pt.scale);
      if (hist.draw(st.imgPt, pt, diameter, tool === 'keep')) {
        redrawOverlay();
        renderCanvas();
      }
      st.imgPt = pt;
    }
  };

  const onPointerUp = () => {
    if (!dragRef.current) return;
    dragRef.current = null;
    if (tool !== 'pan') {
      historyRef.current?.finish(true);
      setRev((r) => r + 1);
    }
  };

  const hist = historyRef.current;

  return (
    <div
      className="fixed inset-0 z-50 flex flex-col"
      style={{ background: '#141311', color: '#F2F0EC' }}
      role="dialog"
      aria-modal="true"
    >
      {/* Header */}
      <div
        className="shrink-0 px-4 border-b border-white/10"
        style={{ paddingTop: 'env(safe-area-inset-top, 0px)' }}
      >
        <div className="h-14 flex items-center justify-between">
          <span className="text-xs font-semibold">
            {view === 'front'
              ? lang === 'zh-TW'
                ? '修正正面剪影（綠色為保留區）'
                : 'Refine front silhouette (green = kept)'
              : lang === 'zh-TW'
                ? '修正側面剪影（綠色為保留區）'
                : 'Refine side silhouette (green = kept)'}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                const pixels = historyRef.current?.pixels();
                if (pixels) onApply(pixels, !identicalMasks(pixels, entry.original));
                onClose();
              }}
              className="h-8 px-3.5 rounded-full text-xs font-semibold cursor-pointer"
              style={{ background: '#E5A035', color: '#141311' }}
            >
              {lang === 'zh-TW' ? '套用剪影' : 'Apply mask'}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="w-8 h-8 rounded-full bg-white/10 flex items-center justify-center cursor-pointer"
              aria-label="Close"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>

      {/* Interactive Canvas */}
      <div className="flex-1 min-h-0 relative">
        <canvas
          ref={canvasRef}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onWheel={(e) => {
            e.preventDefault();
            setZoom((z) => Math.max(1, Math.min(6, z * (e.deltaY < 0 ? 1.15 : 1 / 1.15))));
          }}
          className="w-full h-full block touch-none cursor-crosshair"
        />
      </div>

      {/* Clean Bottom Tool Strip */}
      <div
        className="shrink-0 px-3 py-3 border-t border-white/10 flex flex-wrap items-center justify-between gap-2 text-xs"
        style={{ paddingBottom: 'calc(env(safe-area-inset-bottom, 0px) + 12px)' }}
      >
        <div className="flex items-center gap-1">
          {(
            [
              ['keep', Brush, lang === 'zh-TW' ? '補回' : 'Keep'],
              ['erase', Eraser, lang === 'zh-TW' ? '擦除' : 'Erase'],
              ['pan', Hand, lang === 'zh-TW' ? '移動' : 'Pan'],
            ] as const
          ).map(([id, Icon, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTool(id)}
              className="h-8 px-3 rounded-full flex items-center gap-1.5 font-medium cursor-pointer"
              style={{
                background: tool === id ? '#E5A035' : 'rgba(255,255,255,0.1)',
                color: tool === id ? '#141311' : '#F2F0EC',
              }}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{label}</span>
            </button>
          ))}
        </div>

        <label className="flex items-center gap-2 text-white/75">
          <span>{lang === 'zh-TW' ? '筆刷' : 'Brush'}</span>
          <input
            type="range"
            min={10}
            max={64}
            value={brushSize}
            onChange={(e) => setBrushSize(Number(e.target.value))}
            className="w-20 accent-[#E5A035]"
          />
        </label>

        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={!hist?.canUndo}
            onClick={() => {
              hist?.undo();
              redrawOverlay();
              setRev((r) => r + 1);
            }}
            className="w-8 h-8 rounded-full bg-white/10 flex items-center justify-center disabled:opacity-30 cursor-pointer"
            aria-label="Undo"
          >
            <Undo2 className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            disabled={!hist?.canRedo}
            onClick={() => {
              hist?.redo();
              redrawOverlay();
              setRev((r) => r + 1);
            }}
            className="w-8 h-8 rounded-full bg-white/10 flex items-center justify-center disabled:opacity-30 cursor-pointer"
            aria-label="Redo"
          >
            <Redo2 className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => {
              hist?.replace(entry.original);
              redrawOverlay();
              setRev((r) => r + 1);
            }}
            className="w-8 h-8 rounded-full bg-white/10 flex items-center justify-center cursor-pointer"
            title={lang === 'zh-TW' ? '還原初始剪影' : 'Reset mask'}
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(1, z / 1.4))}
            className="w-8 h-8 rounded-full bg-white/10 flex items-center justify-center cursor-pointer"
            aria-label="Zoom out"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(6, z * 1.4))}
            className="w-8 h-8 rounded-full bg-white/10 flex items-center justify-center cursor-pointer"
            aria-label="Zoom in"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
