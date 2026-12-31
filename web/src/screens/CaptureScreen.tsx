import { useEffect, useRef, useState } from 'react';
import {
  ArrowLeft,
  ArrowLeftRight,
  ArrowRight,
  Brush,
  Camera,
  CheckCircle2,
  Image as ImageIcon,
  Moon,
  Play,
  ShieldCheck,
  Sun,
  Trash2,
  Volume2,
  X,
} from 'lucide-react';
import { CameraModal } from '../components/CameraModal';
import { MaskEditorModal } from '../components/MaskEditorModal';
import { RehearsalModal } from '../components/RehearsalModal';
import { errorMessage, flagMessage, text } from '../data/i18n';
import type { Lang } from '../data/measurements';
import {
  closeEngineWorkers,
  decodeImageFile,
  inspectPhotoCanvas,
  isEnvironmentSupported,
  isSimdSupported,
  loadSampleViewCanvases,
  observePhotoPair,
  profileView,
  solveBodyFit,
} from '../engine/client';
import type { BodyModelData, JobProgress, ThemeMode, ViewPhotoEntry, ViewSlot } from '../engine/types';

export interface CaptureScreenProps {
  theme: ThemeMode;
  lang: Lang;
  initialSample?: 'bodym' | 'comfi' | null;
  onToggleTheme: () => void;
  onBack: () => void;
  onSolved: (model: BodyModelData) => void;
}

function SilhouetteThumb({ entry, dark }: { entry: ViewPhotoEntry; dark: boolean }) {
  const ref = useRef<HTMLCanvasElement | null>(null);
  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const { width, height } = entry.canvas;
    const scale = Math.min(260 / width, 340 / height);
    c.width = Math.max(1, Math.round(width * scale));
    c.height = Math.max(1, Math.round(height * scale));
    const ctx = c.getContext('2d')!;
    ctx.fillStyle = dark ? '#181A1E' : '#EFECE5';
    ctx.fillRect(0, 0, c.width, c.height);

    // Render silhouette cleanly (privacy-safe preview)
    const tmp = document.createElement('canvas');
    tmp.width = width;
    tmp.height = height;
    const tctx = tmp.getContext('2d')!;
    const img = tctx.createImageData(width, height);
    const mask = entry.profile.mask;
    const [r, g, b] = dark ? [196, 202, 212] : [74, 70, 64];
    for (let i = 0; i < mask.length; i++) {
      if (!mask[i]) continue;
      const j = i * 4;
      img.data[j] = r;
      img.data[j + 1] = g;
      img.data[j + 2] = b;
      img.data[j + 3] = 255;
    }
    tctx.putImageData(img, 0, 0);
    ctx.drawImage(tmp, 0, 0, c.width, c.height);
  }, [entry, dark]);
  return <canvas ref={ref} className="w-full h-full object-contain" />;
}

export function CaptureScreen({
  theme,
  lang,
  initialSample = null,
  onToggleTheme,
  onBack,
  onSolved,
}: CaptureScreenProps) {
  const [heightStr, setHeightStr] = useState('');
  const [weightStr, setWeightStr] = useState('');
  const [views, setViews] = useState<{ front?: ViewPhotoEntry; side?: ViewPhotoEntry }>({});
  const [sampleKey, setSampleKey] = useState<'bodym' | 'comfi' | null>(null);
  const [pairFlags, setPairFlags] = useState<string[]>([]);
  const [pairError, setPairError] = useState<string | null>(null);
  const [voiceEnabled, setVoiceEnabled] = useState(true);

  const [busyTitle, setBusyTitle] = useState<string | null>(null);
  const [busyProgress, setBusyProgress] = useState<JobProgress | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);

  const [cameraMode, setCameraMode] = useState<ViewSlot | 'pair' | null>(null);
  const [rehearsalOpen, setRehearsalOpen] = useState(false);
  const [editingSlot, setEditingSlot] = useState<ViewSlot | null>(null);

  const frontInputRef = useRef<HTMLInputElement | null>(null);
  const sideInputRef = useRef<HTMLInputElement | null>(null);
  const autoSampleRan = useRef(false);

  const supported = isEnvironmentSupported();
  const simd = isSimdSupported();

  // Validate basics
  const heightVal = Number(heightStr);
  const heightValid = heightStr.trim() !== '' && Number.isFinite(heightVal) && heightVal >= 120 && heightVal <= 230;
  const weightVal = weightStr.trim() === '' ? null : Number(weightStr);
  const weightValid =
    weightVal === null || (Number.isFinite(weightVal) && weightVal >= 20 && weightVal <= 300);

  const updateViewsAndCheck = async (
    next: { front?: ViewPhotoEntry; side?: ViewPhotoEntry },
    srcSample: 'bodym' | 'comfi' | null,
  ) => {
    setViews(next);
    setSampleKey(srcSample);
    setPairError(null);
    setPairFlags([]);
    if (next.front && next.side) {
      try {
        const obs = await observePhotoPair(next.front, next.side);
        setPairFlags(obs.flags);
      } catch (err) {
        setPairError((err as { code?: string }).code ?? 'runtime');
      }
    }
  };

  const processCanvases = async (
    inputs: Partial<Record<ViewSlot, HTMLCanvasElement>>,
    srcSample: 'bodym' | 'comfi' | null = null,
    autoSolveWith?: { height_cm: number; weight_kg: number },
  ) => {
    setErrorCode(null);
    const slots = Object.keys(inputs) as ViewSlot[];
    setBusyTitle(
      slots.length === 2
        ? lang === 'zh-TW'
          ? '處理正側面照片'
          : 'Processing front & side'
        : slots[0] === 'front'
          ? lang === 'zh-TW'
            ? '處理正面照'
            : 'Processing front photo'
          : lang === 'zh-TW'
            ? '處理側面照'
            : 'Processing side photo',
    );
    setBusyProgress({ step: 'loading' });
    try {
      const additions: { front?: ViewPhotoEntry; side?: ViewPhotoEntry } = {};
      for (const slot of slots) {
        const canvas = inputs[slot]!;
        additions[slot] = await inspectPhotoCanvas(slot, canvas, (p) => setBusyProgress(p));
      }
      const merged = srcSample ? additions : { ...views, ...additions };
      await updateViewsAndCheck(merged, srcSample);

      if (autoSolveWith && merged.front && merged.side) {
        setHeightStr(String(autoSolveWith.height_cm));
        setWeightStr(String(autoSolveWith.weight_kg));
        setBusyTitle(lang === 'zh-TW' ? '建立 3D 身形中…' : 'Building 3D body…');
        const model = await solveBodyFit(
          { front: merged.front, side: merged.side },
          autoSolveWith.height_cm,
          autoSolveWith.weight_kg,
          srcSample,
          (p) => setBusyProgress(p),
        );
        setBusyTitle(null);
        setBusyProgress(null);
        onSolved(model);
        return;
      }
    } catch (err) {
      closeEngineWorkers();
      const code = (err as { code?: string }).code ?? 'runtime';
      if (code !== 'cancelled') setErrorCode(code);
    } finally {
      setBusyTitle(null);
      setBusyProgress(null);
    }
  };

  const handleLoadSample = async (key: 'bodym' | 'comfi', autoSolve = false) => {
    setErrorCode(null);
    setBusyTitle(key === 'comfi' ? 'COMFI' : 'BodyM');
    setBusyProgress({ step: 'loading' });
    try {
      const data = await loadSampleViewCanvases(key);
      setHeightStr(String(data.height_cm));
      setWeightStr(String(data.weight_kg));
      await processCanvases(
        { front: data.front, side: data.side },
        key,
        autoSolve ? { height_cm: data.height_cm, weight_kg: data.weight_kg } : undefined,
      );
    } catch (err) {
      closeEngineWorkers();
      const code = (err as { code?: string }).code ?? 'network';
      if (code !== 'cancelled') setErrorCode(code);
      setBusyTitle(null);
      setBusyProgress(null);
    }
  };

  useEffect(() => {
    if (initialSample && !autoSampleRan.current) {
      autoSampleRan.current = true;
      void handleLoadSample(initialSample, true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialSample]);

  const handleFile = async (slot: ViewSlot, file: File) => {
    setErrorCode(null);
    try {
      const canvas = await decodeImageFile(file);
      await processCanvases({ [slot]: canvas }, null);
    } catch (err) {
      setErrorCode((err as { code?: string }).code ?? 'decode');
    }
  };

  const handleApplyEditedMask = async (slot: ViewSlot, mask: Uint8Array, edited: boolean) => {
    const entry = views[slot];
    if (!entry) return;
    setBusyTitle(lang === 'zh-TW' ? '更新剪影中…' : 'Updating mask…');
    try {
      const prof = await profileView(slot, entry.canvas, mask, (p) => setBusyProgress(p));
      const updated: ViewPhotoEntry = { ...entry, mask, edited, profile: prof };
      await updateViewsAndCheck({ ...views, [slot]: updated }, edited ? null : sampleKey);
    } catch (err) {
      closeEngineWorkers();
      setErrorCode((err as { code?: string }).code ?? 'runtime');
    } finally {
      setBusyTitle(null);
      setBusyProgress(null);
    }
  };

  const handleSwap = async () => {
    if (!views.front || !views.side) return;
    setBusyTitle(text('swapViews', lang));
    try {
      const [fp, sp] = await Promise.all([
        profileView('front', views.side.canvas, views.side.mask),
        profileView('side', views.front.canvas, views.front.mask),
      ]);
      await updateViewsAndCheck(
        {
          front: { ...views.side, profile: fp },
          side: { ...views.front, profile: sp },
        },
        sampleKey,
      );
    } catch (err) {
      setErrorCode((err as { code?: string }).code ?? 'runtime');
    } finally {
      setBusyTitle(null);
    }
  };

  const handleBuild = async () => {
    if (!views.front || !views.side || !heightValid || !weightValid || pairError) return;
    setErrorCode(null);
    setBusyTitle(text('buildModel', lang));
    setBusyProgress({ step: 'fitting' });
    try {
      const model = await solveBodyFit(
        { front: views.front, side: views.side },
        heightVal,
        weightVal,
        sampleKey,
        (p) => setBusyProgress(p),
      );
      setBusyTitle(null);
      setBusyProgress(null);
      onSolved(model);
    } catch (err) {
      const code = (err as { code?: string }).code ?? 'runtime';
      if (code !== 'cancelled') setErrorCode(code);
      setBusyTitle(null);
      setBusyProgress(null);
    }
  };

  const formatProgressLabel = (p: JobProgress | null): string => {
    if (!p) return lang === 'zh-TW' ? '準備中…' : 'Preparing…';
    if (p.total && p.bytes != null) {
      const names: Record<string, string> = {
        ort: 'ONNX Runtime',
        matte: 'PP-MattingV2',
        simd: 'GNM WASM',
        scalar: 'GNM WASM',
        body: 'GNM Body V4',
        calibration: 'BodyM',
      };
      const label = names[p.step] ?? p.step;
      return `${label} · ${(p.bytes / 1e6).toFixed(1)} / ${(p.total / 1e6).toFixed(1)} MB`;
    }
    const steps: Record<string, { 'zh-TW': string; en: string }> = {
      loading: { 'zh-TW': '載入模型中…', en: 'Loading model…' },
      segmenting: { 'zh-TW': '正在裝置內去背…', en: 'Removing background on-device…' },
      fitting: { 'zh-TW': '正在擬合 3D 網格與 19 項尺寸…', en: 'Fitting 3D mesh & 19 measurements…' },
    };
    return steps[p.step]?.[lang] ?? (lang === 'zh-TW' ? '檢查輪廓中…' : 'Checking silhouette…');
  };

  const canBuild = Boolean(supported && views.front && views.side && heightValid && weightValid && !pairError && !busyTitle);

  return (
    <div className="h-full w-full flex flex-col stage-surface overflow-hidden">
      {/* Header */}
      <header className="shrink-0 h-14 px-4 sm:px-6 flex items-center justify-between border-b" style={{ borderColor: 'var(--border-hairline)', background: 'var(--surface)' }}>
        <button
          type="button"
          onClick={onBack}
          className="h-9 px-3 rounded-full text-xs font-medium flex items-center gap-1.5 hover:opacity-75 cursor-pointer"
          style={{ color: 'var(--ink-primary)' }}
        >
          <ArrowLeft className="w-4 h-4" />
          <span>{text('back', lang)}</span>
        </button>

        <span className="text-sm font-semibold" style={{ color: 'var(--ink-primary)' }}>
          {text('ctaStart', lang)}
        </span>

        <button
          type="button"
          onClick={onToggleTheme}
          className="w-9 h-9 rounded-full flex items-center justify-center hover:opacity-75 cursor-pointer"
          style={{ color: 'var(--ink-secondary)' }}
          aria-label="Toggle theme"
        >
          {theme === 'light' ? <Moon className="w-4 h-4" /> : <Sun className="w-4 h-4" />}
        </button>
      </header>

      {/* Scrollable Clean 3-Step Flow */}
      <main className="flex-1 min-h-0 list-scroll">
        <div className="max-w-2xl mx-auto px-4 sm:px-6 py-6 space-y-6 pb-24">
          {!supported && (
            <div
              className="rounded-xl p-3.5 text-xs border"
              style={{
                background: 'var(--status-warn-bg)',
                borderColor: 'var(--status-warn-border)',
                color: 'var(--status-warn)',
              }}
            >
              {lang === 'zh-TW'
                ? '目前環境缺少 WebAssembly、Web Worker 或 HTTPS 安全連線，無法執行本機建模。'
                : 'This environment lacks WebAssembly, Web Workers, or HTTPS required for local modeling.'}
            </div>
          )}

          {errorCode && (
            <div
              className="rounded-xl p-3.5 text-xs border flex items-center justify-between gap-3"
              style={{
                background: 'var(--accent-tape-soft)',
                borderColor: 'var(--accent-tape)',
                color: 'var(--accent-tape)',
              }}
            >
              <span>{errorMessage(errorCode, lang)}</span>
              <button type="button" onClick={() => setErrorCode(null)} className="shrink-0 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
          )}

          {/* Non-blocking inline progress card when processing */}
          {busyTitle && (
            <div
              className="rounded-2xl p-4 border space-y-2.5"
              style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}
              role="status"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-semibold" style={{ color: 'var(--ink-primary)' }}>
                  {busyTitle}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    closeEngineWorkers();
                    setBusyTitle(null);
                    setBusyProgress(null);
                  }}
                  className="text-xs px-2.5 py-1 rounded-full border cursor-pointer"
                  style={{ borderColor: 'var(--border-hairline)', color: 'var(--ink-secondary)' }}
                >
                  {lang === 'zh-TW' ? '取消' : 'Cancel'}
                </button>
              </div>
              <div className="text-xs tnum" style={{ color: 'var(--ink-secondary)' }}>
                {formatProgressLabel(busyProgress)}
              </div>
              <div className="h-1.5 w-full rounded-full overflow-hidden" style={{ background: 'var(--surface-muted)' }}>
                <div
                  className="h-full transition-[width] duration-150"
                  style={{
                    width:
                      busyProgress?.total && busyProgress.bytes != null
                        ? `${Math.min(100, (busyProgress.bytes / busyProgress.total) * 100)}%`
                        : '45%',
                    background: 'var(--accent-tape)',
                  }}
                />
              </div>
            </div>
          )}

          {/* STEP 1: Basics */}
          <section className="rounded-2xl p-5 border space-y-4" style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--ink-primary)' }}>
              {text('stepBasics', lang)}
            </h2>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <label className="block space-y-1.5">
                <span className="text-xs font-medium" style={{ color: 'var(--ink-secondary)' }}>
                  {text('heightLabel', lang)}
                </span>
                <div
                  className="flex items-center h-12 px-3.5 rounded-xl border"
                  style={{
                    background: 'var(--bg-stage)',
                    borderColor: heightStr && !heightValid ? 'var(--status-error)' : 'var(--border-hairline)',
                  }}
                >
                  <input
                    type="number"
                    inputMode="decimal"
                    min={120}
                    max={230}
                    step="any"
                    placeholder="170"
                    value={heightStr}
                    onChange={(e) => {
                      setHeightStr(e.target.value);
                      setSampleKey(null);
                    }}
                    className="w-full bg-transparent text-lg font-semibold tnum focus:outline-none"
                    style={{ color: 'var(--ink-primary)' }}
                  />
                  <span className="text-xs font-medium ml-2" style={{ color: 'var(--ink-tertiary)' }}>
                    cm
                  </span>
                </div>
                {heightStr && !heightValid && (
                  <p className="text-xs" style={{ color: 'var(--status-error)' }}>
                    {text('heightError', lang)}
                  </p>
                )}
              </label>

              <label className="block space-y-1.5">
                <span className="text-xs font-medium" style={{ color: 'var(--ink-secondary)' }}>
                  {text('weightLabel', lang)}
                </span>
                <div
                  className="flex items-center h-12 px-3.5 rounded-xl border"
                  style={{
                    background: 'var(--bg-stage)',
                    borderColor: weightStr && !weightValid ? 'var(--status-error)' : 'var(--border-hairline)',
                  }}
                >
                  <input
                    type="number"
                    inputMode="decimal"
                    min={20}
                    max={300}
                    step="any"
                    placeholder="65"
                    value={weightStr}
                    onChange={(e) => {
                      setWeightStr(e.target.value);
                      setSampleKey(null);
                    }}
                    className="w-full bg-transparent text-lg font-semibold tnum focus:outline-none"
                    style={{ color: 'var(--ink-primary)' }}
                  />
                  <span className="text-xs font-medium ml-2" style={{ color: 'var(--ink-tertiary)' }}>
                    kg
                  </span>
                </div>
                {weightStr && !weightValid && (
                  <p className="text-xs" style={{ color: 'var(--status-error)' }}>
                    {text('weightError', lang)}
                  </p>
                )}
              </label>
            </div>

            <p className="text-xs leading-relaxed" style={{ color: 'var(--ink-tertiary)' }}>
              {text('weightHint', lang)}
            </p>
          </section>

          {/* STEP 2: Front & Side Photos */}
          <section className="rounded-2xl p-5 border space-y-4" style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold" style={{ color: 'var(--ink-primary)' }}>
                {text('stepPhotos', lang)}
              </h2>
              <div className="flex items-center gap-2">
                {views.front && views.side && (
                  <button
                    type="button"
                    onClick={handleSwap}
                    className="text-xs font-medium flex items-center gap-1 hover:opacity-75 cursor-pointer"
                    style={{ color: 'var(--accent-tape)' }}
                  >
                    <ArrowLeftRight className="w-3.5 h-3.5" />
                    <span>{text('swapViews', lang)}</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setRehearsalOpen(true)}
                  className="text-xs font-medium flex items-center gap-1 px-2.5 py-1 rounded-full border hover:opacity-80 cursor-pointer"
                  style={{ borderColor: 'var(--border-hairline)', color: 'var(--ink-secondary)' }}
                >
                  <Play className="w-3 h-3" style={{ color: 'var(--accent-tape)' }} />
                  <span>{text('rehearsalBtn', lang)}</span>
                </button>
              </div>
            </div>

            {/* Dual-view self-timer shortcut + Taiwanese natural voice toggle */}
            {simd && typeof navigator.mediaDevices?.getUserMedia === 'function' && (
              <div
                className="rounded-xl p-3 border flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                style={{ background: 'var(--bg-stage)', borderColor: 'var(--border-hairline)' }}
              >
                <label className="flex items-center gap-2 text-xs cursor-pointer" style={{ color: 'var(--ink-secondary)' }}>
                  <input
                    type="checkbox"
                    checked={voiceEnabled}
                    onChange={(e) => setVoiceEnabled(e.target.checked)}
                    style={{ accentColor: 'var(--accent-tape)' }}
                  />
                  <Volume2 className="w-3.5 h-3.5 shrink-0" style={{ color: 'var(--accent-tape)' }} />
                  <span>{text('voiceGuideLabel', lang)}</span>
                </label>

                <button
                  type="button"
                  onClick={() => setCameraMode('pair')}
                  disabled={Boolean(busyTitle)}
                  className="h-9 px-3.5 rounded-lg text-xs font-semibold flex items-center justify-center gap-1.5 shrink-0 cursor-pointer disabled:opacity-40"
                  style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
                >
                  <Camera className="w-3.5 h-3.5" />
                  <span>{text('selfiePair', lang)}</span>
                </button>
              </div>
            )}

            {/* Two Clean Photo Cards */}
            <div className="grid grid-cols-2 gap-3">
              {(['front', 'side'] as const).map((slot) => {
                const entry = views[slot];
                const inputRef = slot === 'front' ? frontInputRef : sideInputRef;
                return (
                  <div
                    key={slot}
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={(e) => {
                      e.preventDefault();
                      const file = e.dataTransfer.files[0];
                      if (file && !busyTitle) void handleFile(slot, file);
                    }}
                    className="rounded-xl border overflow-hidden flex flex-col"
                    style={{ background: 'var(--bg-stage)', borderColor: 'var(--border-hairline)' }}
                  >
                    <input
                      ref={inputRef}
                      type="file"
                      accept="image/jpeg,image/png,image/webp,image/avif,image/heic,image/heif"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        e.target.value = '';
                        if (f) void handleFile(slot, f);
                      }}
                    />

                    {/* Preview stage */}
                    <div className="relative aspect-[3/4] flex items-center justify-center overflow-hidden">
                      {entry ? (
                        <SilhouetteThumb entry={entry} dark={theme === 'dark'} />
                      ) : (
                        <div className="text-center px-3 space-y-1.5">
                          <div className="text-xs font-semibold" style={{ color: 'var(--ink-primary)' }}>
                            {slot === 'front' ? text('front', lang) : text('side', lang)}
                          </div>
                          <p className="text-[11px] leading-snug" style={{ color: 'var(--ink-tertiary)' }}>
                            {slot === 'front'
                              ? lang === 'zh-TW'
                                ? '面向鏡頭，雙臂微張 30°'
                                : 'Face camera, arms ~30° out'
                              : lang === 'zh-TW'
                                ? '原地轉 90°，雙臂放鬆'
                                : 'Turn 90°, arms relaxed'}
                          </p>
                        </div>
                      )}
                      {entry && (
                        <span
                          className="absolute top-2 left-2 text-[11px] font-medium px-2 py-0.5 rounded-full flex items-center gap-1"
                          style={{ background: 'var(--surface-glass)', color: 'var(--status-ok)' }}
                        >
                          <CheckCircle2 className="w-3 h-3" />
                          {slot === 'front' ? text('front', lang) : text('side', lang)}
                        </span>
                      )}
                    </div>

                    {/* Card actions */}
                    <div className="p-2 border-t flex items-center justify-between gap-1.5" style={{ borderColor: 'var(--border-hairline)', background: 'var(--surface)' }}>
                      {entry ? (
                        <>
                          <button
                            type="button"
                            onClick={() => setEditingSlot(slot)}
                            className="flex-1 h-8 rounded-lg text-xs font-medium flex items-center justify-center gap-1 hover:opacity-80 cursor-pointer"
                            style={{ background: 'var(--surface-muted)', color: 'var(--ink-primary)' }}
                          >
                            <Brush className="w-3 h-3" />
                            <span>{text('editMask', lang)}</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              const next = { ...views };
                              delete next[slot];
                              void updateViewsAndCheck(next, sampleKey);
                            }}
                            className="w-8 h-8 rounded-lg flex items-center justify-center hover:opacity-70 cursor-pointer"
                            style={{ color: 'var(--ink-tertiary)' }}
                            aria-label="Remove photo"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </>
                      ) : (
                        <>
                          {simd && typeof navigator.mediaDevices?.getUserMedia === 'function' && (
                            <button
                              type="button"
                              disabled={Boolean(busyTitle)}
                              onClick={() => setCameraMode(slot)}
                              className="flex-1 h-8 rounded-lg text-xs font-medium flex items-center justify-center gap-1 cursor-pointer disabled:opacity-40"
                              style={{ background: 'var(--surface-muted)', color: 'var(--ink-primary)' }}
                            >
                              <Camera className="w-3 h-3" />
                              <span>{text('takePhoto', lang)}</span>
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={Boolean(busyTitle)}
                            onClick={() => inputRef.current?.click()}
                            className="flex-1 h-8 rounded-lg border text-xs font-medium flex items-center justify-center gap-1 cursor-pointer disabled:opacity-40"
                            style={{ borderColor: 'var(--border-hairline)', color: 'var(--ink-primary)' }}
                          >
                            <ImageIcon className="w-3 h-3" />
                            <span>{text('chooseAlbum', lang)}</span>
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Pair warnings or error */}
            {(pairError || pairFlags.length > 0) && (
              <div
                className="rounded-xl p-3 text-xs space-y-1 border"
                style={{
                  background: pairError ? 'var(--accent-tape-soft)' : 'var(--status-warn-bg)',
                  borderColor: pairError ? 'var(--accent-tape)' : 'var(--status-warn-border)',
                  color: pairError ? 'var(--accent-tape)' : 'var(--status-warn)',
                }}
              >
                {pairError && <p>{errorMessage(pairError, lang)}</p>}
                {pairFlags.map((f) => {
                  const m = flagMessage(f, lang);
                  return m ? <p key={f}>{m}</p> : null;
                })}
              </div>
            )}

            {/* Quick public sample loaders for demo */}
            <div className="flex flex-wrap items-center gap-2 pt-1 text-xs">
              <span style={{ color: 'var(--ink-tertiary)' }}>
                {lang === 'zh-TW' ? '或試用公開素材：' : 'Or load public samples:'}
              </span>
              <button
                type="button"
                disabled={Boolean(busyTitle)}
                onClick={() => void handleLoadSample('bodym', false)}
                className="underline underline-offset-2 hover:opacity-75 disabled:opacity-40 cursor-pointer"
                style={{ color: 'var(--ink-secondary)' }}
              >
                {text('trySampleBodyM', lang)}
              </button>
              {simd && (
                <>
                  <span style={{ color: 'var(--ink-tertiary)' }}>·</span>
                  <button
                    type="button"
                    disabled={Boolean(busyTitle)}
                    onClick={() => void handleLoadSample('comfi', false)}
                    className="underline underline-offset-2 hover:opacity-75 disabled:opacity-40 cursor-pointer"
                    style={{ color: 'var(--ink-secondary)' }}
                  >
                    {text('trySampleComfi', lang)}
                  </button>
                </>
              )}
            </div>
          </section>

          {/* STEP 3: Build CTA */}
          <div className="space-y-2.5">
            <button
              type="button"
              disabled={!canBuild}
              onClick={() => void handleBuild()}
              className="w-full h-12 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition disabled:opacity-40 cursor-pointer"
              style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
            >
              <span>{text('buildModel', lang)}</span>
              <ArrowRight className="w-4 h-4" />
            </button>
            <div className="flex items-center justify-center gap-1.5 text-xs" style={{ color: 'var(--ink-tertiary)' }}>
              <ShieldCheck className="w-3.5 h-3.5" style={{ color: 'var(--status-ok)' }} />
              <span>{text('privacyBadge', lang)}</span>
            </div>
          </div>
        </div>
      </main>

      <RehearsalModal
        open={rehearsalOpen}
        lang={lang}
        onClose={() => setRehearsalOpen(false)}
        onStartPairCamera={
          simd && typeof navigator.mediaDevices?.getUserMedia === 'function'
            ? () => setCameraMode('pair')
            : undefined
        }
      />

      <CameraModal
        open={cameraMode !== null}
        mode={cameraMode ?? 'front'}
        lang={lang}
        voiceEnabled={voiceEnabled}
        onClose={() => setCameraMode(null)}
        onCaptureSingle={(slot, canvas) => void processCanvases({ [slot]: canvas }, null)}
        onCapturePair={(front, side) => void processCanvases({ front, side }, null)}
        onFallbackAlbum={(slot) => (slot === 'front' ? frontInputRef : sideInputRef).current?.click()}
      />

      <MaskEditorModal
        open={editingSlot !== null}
        view={editingSlot ?? 'front'}
        entry={editingSlot ? views[editingSlot] ?? null : null}
        lang={lang}
        onClose={() => setEditingSlot(null)}
        onApply={(mask, edited) => {
          if (editingSlot) void handleApplyEditedMask(editingSlot, mask, edited);
        }}
      />
    </div>
  );
}
