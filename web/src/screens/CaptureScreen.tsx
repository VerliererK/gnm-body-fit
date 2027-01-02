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
  ShieldCheck,
  Sun,
  Trash2,
  X,
} from 'lucide-react';
import { CameraModal } from '../components/CameraModal';
import { MaskEditorModal } from '../components/MaskEditorModal';
import { VoiceRehearsalStage } from '../components/VoiceRehearsalStage';
import { errorMessage, flagMessage, text } from '../data/i18n';
import type { Lang } from '../data/measurements';
import { CAMERA_AUDIO_CUES, cuePlayer } from '../engine/audio';
import {
  closeEngineWorkers,
  computeCombinedTiltWarning,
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
  demoModel: BodyModelData | null;
  theme: ThemeMode;
  lang: Lang;
  initialSample?: 'bodym' | 'comfi' | null;
  initialMetrics?: { heightStr: string; weightStr: string };
  onManualMetricsChange?: (patch: Partial<{ heightStr: string; weightStr: string }>) => void;
  onToggleTheme: () => void;
  onBack: () => void;
  onSolved: (model: BodyModelData) => void;
}

type WizardStep = 'basics' | 'method' | 'selfie-prep' | 'photos';

function collectViewIssues(
  slot: ViewSlot,
  entry: ViewPhotoEntry,
  includeCaptureAdvice = true,
): string[] {
  const p = entry.profile;
  const lighting = includeCaptureAdvice && entry.lighting ? [entry.lighting] : [];
  if (p.direction && p.direction !== slot) {
    return [
      ...lighting,
      ...p.flags.filter((k) => ['small', 'cropped', 'edges', 'multiple'].includes(k)),
      `${slot}Only`,
    ];
  }
  return [
    ...lighting,
    ...(includeCaptureAdvice ? (p.review?.coverage ?? []) : []),
    ...p.flags,
  ];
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
    const ctx = c.getContext('2d');
    if (!ctx) return;
    ctx.fillStyle = dark ? '#181A1E' : '#EFECE5';
    ctx.fillRect(0, 0, c.width, c.height);

    const tmp = document.createElement('canvas');
    tmp.width = width;
    tmp.height = height;
    const tctx = tmp.getContext('2d');
    if (!tctx) return;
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
  demoModel,
  theme,
  lang,
  initialSample = null,
  initialMetrics,
  onManualMetricsChange,
  onToggleTheme,
  onBack,
  onSolved,
}: CaptureScreenProps) {
  const [step, setStep] = useState<WizardStep>('basics');
  const [heightStr, setHeightStr] = useState(initialMetrics?.heightStr ?? '');
  const [weightStr, setWeightStr] = useState(initialMetrics?.weightStr ?? '');
  const [views, setViews] = useState<{ front?: ViewPhotoEntry; side?: ViewPhotoEntry }>({});
  const [sampleKey, setSampleKey] = useState<'bodym' | 'comfi' | null>(null);
  const [pairFlags, setPairFlags] = useState<string[]>([]);
  const [pairError, setPairError] = useState<string | null>(null);
  const [voiceEnabled, setVoiceEnabled] = useState(true);

  const [busyTitle, setBusyTitle] = useState<string | null>(null);
  const [busyProgress, setBusyProgress] = useState<JobProgress | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);

  const [cameraMode, setCameraMode] = useState<ViewSlot | 'pair' | null>(null);
  const [editingSlot, setEditingSlot] = useState<ViewSlot | null>(null);

  const frontInputRef = useRef<HTMLInputElement | null>(null);
  const sideInputRef = useRef<HTMLInputElement | null>(null);

  // Per-operation cancellation guard: invalidates stale fetches, workers, progress, and navigation
  const opIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const viewsRef = useRef(views);
  viewsRef.current = views;

  const isActive = (opId: number, signal?: AbortSignal) =>
    opIdRef.current === opId && !signal?.aborted;

  const beginOperation = () => {
    opIdRef.current += 1;
    abortRef.current?.abort();
    closeEngineWorkers();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    return { opId: opIdRef.current, signal: ctrl.signal };
  };

  const cancelOperation = () => {
    opIdRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    closeEngineWorkers();
    setBusyTitle(null);
    setBusyProgress(null);
  };

  useEffect(() => {
    return () => {
      opIdRef.current += 1;
      abortRef.current?.abort();
      abortRef.current = null;
      closeEngineWorkers();
    };
  }, []);

  const supported = isEnvironmentSupported();
  const simd = isSimdSupported();
  const canUseCamera = Boolean(simd && typeof navigator.mediaDevices?.getUserMedia === 'function');

  const heightVal = Number(heightStr);
  const heightValid =
    heightStr.trim() !== '' && Number.isFinite(heightVal) && heightVal >= 120 && heightVal <= 230;
  const weightVal = weightStr.trim() === '' ? null : Number(weightStr);
  const weightValid =
    weightVal === null || (Number.isFinite(weightVal) && weightVal >= 20 && weightVal <= 300);

  const updateViewsAndCheck = async (
    next: { front?: ViewPhotoEntry; side?: ViewPhotoEntry },
    srcSample: 'bodym' | 'comfi' | null,
    opId?: number,
    signal?: AbortSignal,
    sampleInputs?: { height_cm: number; weight_kg: number },
  ): Promise<boolean> => {
    let activeOp = opId;
    let activeSignal = signal;
    if (activeOp === undefined) {
      // Preempting an existing busy operation (e.g. removing a photo mid-job) must clear busy UI too
      setBusyTitle(null);
      setBusyProgress(null);
      const started = beginOperation();
      activeOp = started.opId;
      activeSignal = started.signal;
    }
    if (!isActive(activeOp, activeSignal)) return false;
    setViews(next);
    setSampleKey(srcSample);
    if (sampleInputs) {
      setHeightStr(String(sampleInputs.height_cm));
      setWeightStr(String(sampleInputs.weight_kg));
    }
    setPairError(null);
    setPairFlags([]);
    if (next.front && next.side) {
      try {
        const [obs, tiltFlag] = await Promise.all([
          observePhotoPair(next.front, next.side),
          srcSample === null
            ? computeCombinedTiltWarning(
                next.front.profile.review?.tilt,
                next.side.profile.review?.tilt,
              )
            : Promise.resolve(null),
        ]);
        if (!isActive(activeOp, activeSignal)) return false;
        const singleFlags = new Set([
          ...next.front.profile.flags,
          ...next.side.profile.flags,
        ]);
        const mergedFlags = obs.flags.filter((f) => !singleFlags.has(f));
        if (tiltFlag) mergedFlags.push(tiltFlag);
        setPairFlags(mergedFlags);
        return true;
      } catch (err) {
        if (!isActive(activeOp, activeSignal)) return false;
        const code = (err as { code?: string }).code ?? 'runtime';
        if (code !== 'cancelled') setPairError(code);
        return false;
      }
    }
    return true;
  };

  const runProcessCanvases = async (
    opId: number,
    signal: AbortSignal,
    inputs: Partial<Record<ViewSlot, HTMLCanvasElement>>,
    srcSample: 'bodym' | 'comfi' | null = null,
    sampleInputs?: { height_cm: number; weight_kg: number },
    autoSolve = false,
  ) => {
    if (!isActive(opId, signal)) return;
    setErrorCode(null);
    setStep('photos');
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
        if (!isActive(opId, signal)) return;
        const canvas = inputs[slot]!;
        additions[slot] = await inspectPhotoCanvas(slot, canvas, (p) => {
          if (isActive(opId, signal)) setBusyProgress(p);
        });
      }
      if (!isActive(opId, signal)) return;
      const merged = srcSample ? additions : { ...viewsRef.current, ...additions };
      const pairOk = await updateViewsAndCheck(merged, srcSample, opId, signal, sampleInputs);
      if (!isActive(opId, signal)) return;

      if (autoSolve && sampleInputs && pairOk && merged.front && merged.side) {
        setBusyTitle(lang === 'zh-TW' ? '建立 3D 身形中…' : 'Building 3D body…');
        const model = await solveBodyFit(
          { front: merged.front, side: merged.side },
          sampleInputs.height_cm,
          sampleInputs.weight_kg,
          srcSample,
          (p) => {
            if (isActive(opId, signal)) setBusyProgress(p);
          },
        );
        if (!isActive(opId, signal)) return;
        setBusyTitle(null);
        setBusyProgress(null);
        onSolved(model);
        return;
      }
    } catch (err) {
      if (!isActive(opId, signal)) return;
      closeEngineWorkers();
      const code = (err as { code?: string }).code ?? 'runtime';
      if (code !== 'cancelled') setErrorCode(code);
    } finally {
      if (isActive(opId, signal)) {
        setBusyTitle(null);
        setBusyProgress(null);
      }
    }
  };

  const processCanvases = async (
    inputs: Partial<Record<ViewSlot, HTMLCanvasElement>>,
    srcSample: 'bodym' | 'comfi' | null = null,
    sampleInputs?: { height_cm: number; weight_kg: number },
    autoSolve = false,
  ) => {
    const { opId, signal } = beginOperation();
    await runProcessCanvases(opId, signal, inputs, srcSample, sampleInputs, autoSolve);
  };

  const handleLoadSample = async (key: 'bodym' | 'comfi', autoSolve = false) => {
    const { opId, signal } = beginOperation();
    setErrorCode(null);
    setStep('photos');
    setBusyTitle(key === 'comfi' ? 'COMFI' : 'BodyM');
    setBusyProgress({ step: 'loading' });
    try {
      const data = await loadSampleViewCanvases(key, signal);
      if (!isActive(opId, signal)) return;
      // Hold sample height/weight until both views finish inspecting so cancelling
      // or failing mid-switch never mixes new height/weight with previous photos.
      await runProcessCanvases(
        opId,
        signal,
        { front: data.front, side: data.side },
        key,
        { height_cm: data.height_cm, weight_kg: data.weight_kg },
        autoSolve,
      );
    } catch (err) {
      if (!isActive(opId, signal)) return;
      closeEngineWorkers();
      const code = (err as { code?: string }).code ?? 'network';
      if (code !== 'cancelled') setErrorCode(code);
      setBusyTitle(null);
      setBusyProgress(null);
    }
  };

  useEffect(() => {
    if (!initialSample) return;
    void handleLoadSample(initialSample, true);
    return () => {
      cancelOperation();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialSample]);

  const handleFile = async (slot: ViewSlot, file: File) => {
    const { opId, signal } = beginOperation();
    setErrorCode(null);
    try {
      const canvas = await decodeImageFile(file);
      if (!isActive(opId, signal)) return;
      await runProcessCanvases(opId, signal, { [slot]: canvas }, null);
    } catch (err) {
      if (!isActive(opId, signal)) return;
      setErrorCode((err as { code?: string }).code ?? 'decode');
    }
  };

  const handleApplyEditedMask = async (slot: ViewSlot, mask: Uint8Array, edited: boolean) => {
    const entry = viewsRef.current[slot];
    if (!entry) return;
    const { opId, signal } = beginOperation();
    setBusyTitle(lang === 'zh-TW' ? '更新剪影中…' : 'Updating mask…');
    try {
      const prof = await profileView(slot, entry.canvas, mask, (p) => {
        if (isActive(opId, signal)) setBusyProgress(p);
      });
      if (!isActive(opId, signal)) return;
      const updated: ViewPhotoEntry = { ...entry, mask, edited, profile: prof };
      await updateViewsAndCheck(
        { ...viewsRef.current, [slot]: updated },
        edited ? null : sampleKey,
        opId,
        signal,
      );
    } catch (err) {
      if (!isActive(opId, signal)) return;
      closeEngineWorkers();
      const code = (err as { code?: string }).code ?? 'runtime';
      if (code !== 'cancelled') setErrorCode(code);
    } finally {
      if (isActive(opId, signal)) {
        setBusyTitle(null);
        setBusyProgress(null);
      }
    }
  };

  const handleSwap = async () => {
    const current = viewsRef.current;
    if (!current.front || !current.side) return;
    const { opId, signal } = beginOperation();
    setBusyTitle(text('swapViews', lang));
    try {
      const [fp, sp] = await Promise.all([
        profileView('front', current.side.canvas, current.side.mask),
        profileView('side', current.front.canvas, current.front.mask),
      ]);
      if (!isActive(opId, signal)) return;
      await updateViewsAndCheck(
        { front: { ...current.side, profile: fp }, side: { ...current.front, profile: sp } },
        sampleKey,
        opId,
        signal,
      );
    } catch (err) {
      if (!isActive(opId, signal)) return;
      closeEngineWorkers();
      const code = (err as { code?: string }).code ?? 'runtime';
      if (code !== 'cancelled') setErrorCode(code);
    } finally {
      if (isActive(opId, signal)) setBusyTitle(null);
    }
  };

  const handleBuild = async () => {
    const current = viewsRef.current;
    if (!current.front || !current.side || !heightValid || !weightValid || pairError) return;
    const { opId, signal } = beginOperation();
    setErrorCode(null);
    setBusyTitle(text('buildModel', lang));
    setBusyProgress({ step: 'fitting' });
    try {
      const model = await solveBodyFit(
        { front: current.front, side: current.side },
        heightVal,
        weightVal,
        sampleKey,
        (p) => {
          if (isActive(opId, signal)) setBusyProgress(p);
        },
      );
      if (!isActive(opId, signal)) return;
      setBusyTitle(null);
      setBusyProgress(null);
      onSolved(model);
    } catch (err) {
      if (!isActive(opId, signal)) return;
      closeEngineWorkers();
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

  const handleHeaderBack = () => {
    cuePlayer.stopSpeech();
    cancelOperation();
    if (step === 'basics') onBack();
    else if (step === 'method') setStep('basics');
    else if (step === 'selfie-prep') setStep('method');
    else if (step === 'photos') setStep('method');
  };

  const stepIndex = step === 'basics' ? 1 : step === 'method' || step === 'selfie-prep' ? 2 : 3;
  const canBuild = Boolean(supported && views.front && views.side && heightValid && weightValid && !pairError && !busyTitle);

  return (
    <div className="h-full w-full flex flex-col stage-surface overflow-hidden">
      {/* Hidden file inputs available across steps */}
      <input
        ref={frontInputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp,image/avif,image/heic,image/heif"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = '';
          if (f) void handleFile('front', f);
        }}
      />
      <input
        ref={sideInputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp,image/avif,image/heic,image/heif"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = '';
          if (f) void handleFile('side', f);
        }}
      />

      {/* Minimal Header with 3-Segment Step Progress */}
      <header
        className="shrink-0 px-4 sm:px-6 border-b"
        style={{
          borderColor: 'var(--border-hairline)',
          background: 'var(--surface)',
          paddingTop: 'env(safe-area-inset-top, 0px)',
        }}
      >
        <div className="h-14 flex items-center justify-between">
          <button
            type="button"
            onClick={handleHeaderBack}
            className="h-9 px-3 rounded-full text-xs font-medium flex items-center gap-1.5 hover:opacity-75 cursor-pointer"
            style={{ color: 'var(--ink-primary)' }}
          >
            <ArrowLeft className="w-4 h-4" />
            <span>{text('back', lang)}</span>
          </button>

          {/* Quiet 3-segment progress indicator */}
          <div className="flex items-center gap-1.5" aria-label={`Step ${stepIndex} of 3`}>
            {[1, 2, 3].map((n) => (
              <span
                key={n}
                className="h-1.5 rounded-full transition-all duration-200"
                style={{
                  width: stepIndex === n ? '28px' : '12px',
                  background: n <= stepIndex ? 'var(--accent-tape)' : 'var(--border-strong)',
                  opacity: n <= stepIndex ? 1 : 0.45,
                }}
              />
            ))}
          </div>

          <button
            type="button"
            onClick={onToggleTheme}
            className="w-9 h-9 rounded-full flex items-center justify-center hover:opacity-75 cursor-pointer"
            style={{ color: 'var(--ink-secondary)' }}
            aria-label="Toggle theme"
          >
            {theme === 'light' ? <Moon className="w-4 h-4" /> : <Sun className="w-4 h-4" />}
          </button>
        </div>
      </header>

      {/* Focused Single-Screen Step Canvas */}
      <main className="flex-1 min-h-0 list-scroll flex flex-col">
        <div
          className="flex-1 flex flex-col justify-center max-w-lg w-full mx-auto px-5 py-6 space-y-5"
          style={{ paddingBottom: 'calc(env(safe-area-inset-bottom, 0px) + 24px)' }}
        >
          {!supported && (
            <div
              className="rounded-xl p-3 text-xs border"
              style={{
                background: 'var(--status-warn-bg)',
                borderColor: 'var(--status-warn-border)',
                color: 'var(--status-warn)',
              }}
            >
              {lang === 'zh-TW'
                ? '目前環境缺少 WebAssembly、Web Worker 或 HTTPS，無法執行本機建模。'
                : 'This environment lacks WebAssembly, Web Workers, or HTTPS required for local modeling.'}
            </div>
          )}

          {errorCode && (
            <div
              className="rounded-xl p-3 text-xs border flex items-center justify-between gap-2"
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

          {busyTitle && (
            <div
              className="rounded-2xl p-4 border space-y-2"
              style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}
              role="status"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-semibold" style={{ color: 'var(--ink-primary)' }}>
                  {busyTitle}
                </span>
                <button
                  type="button"
                  onClick={cancelOperation}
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

          {/* ==================== STEP 1: BASICS ==================== */}
          {step === 'basics' && (
            <div className="space-y-6">
              <div className="space-y-1.5">
                <h1 className="text-2xl font-semibold tracking-tight" style={{ color: 'var(--ink-primary)' }}>
                  {lang === 'zh-TW' ? '先輸入你的身高' : 'Start with your height'}
                </h1>
                <p className="text-sm leading-relaxed" style={{ color: 'var(--ink-secondary)' }}>
                  {lang === 'zh-TW'
                    ? '身高用來校準 3D 模型比例；體重選填，填了會更準。'
                    : 'Height scales your 3D mesh. Weight is optional and improves waist/chest accuracy.'}
                </p>
              </div>

              <div className="space-y-3.5">
                <label className="block space-y-1.5">
                  <span className="text-xs font-medium" style={{ color: 'var(--ink-secondary)' }}>
                    {text('heightLabel', lang)}
                  </span>
                  <div
                    className="flex items-center h-14 px-4 rounded-2xl border"
                    style={{
                      background: 'var(--surface)',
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
                        const next = e.target.value;
                        setHeightStr(next);
                        setSampleKey(null);
                        onManualMetricsChange?.({ heightStr: next });
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && heightValid && weightValid) setStep('method');
                      }}
                      autoFocus
                      className="w-full bg-transparent text-2xl font-semibold tnum focus:outline-none"
                      style={{ color: 'var(--ink-primary)' }}
                    />
                    <span className="text-sm font-medium ml-2" style={{ color: 'var(--ink-tertiary)' }}>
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
                    className="flex items-center h-14 px-4 rounded-2xl border"
                    style={{
                      background: 'var(--surface)',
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
                        const next = e.target.value;
                        setWeightStr(next);
                        setSampleKey(null);
                        onManualMetricsChange?.({ weightStr: next });
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && heightValid && weightValid) setStep('method');
                      }}
                      className="w-full bg-transparent text-2xl font-semibold tnum focus:outline-none"
                      style={{ color: 'var(--ink-primary)' }}
                    />
                    <span className="text-sm font-medium ml-2" style={{ color: 'var(--ink-tertiary)' }}>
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

              <div className="space-y-3 pt-1">
                <button
                  type="button"
                  disabled={!heightValid || !weightValid}
                  onClick={() => setStep('method')}
                  className="w-full h-12 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition disabled:opacity-35 cursor-pointer"
                  style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
                >
                  <span>{lang === 'zh-TW' ? '下一步：準備正側面照' : 'Next: Front & side photos'}</span>
                  <ArrowRight className="w-4 h-4" />
                </button>

                <div className="flex flex-wrap items-center justify-center gap-2 text-xs pt-1" style={{ color: 'var(--ink-tertiary)' }}>
                  <span>{lang === 'zh-TW' ? '想先試跑流程？' : 'Just testing?'}</span>
                  <button
                    type="button"
                    onClick={() => void handleLoadSample('bodym', false)}
                    className="underline underline-offset-2 hover:opacity-75 cursor-pointer"
                    style={{ color: 'var(--ink-secondary)' }}
                  >
                    {lang === 'zh-TW' ? '載入 BodyM 剪影' : 'BodyM masks'}
                  </button>
                  {simd && (
                    <>
                      <span>·</span>
                      <button
                        type="button"
                        onClick={() => void handleLoadSample('comfi', false)}
                        className="underline underline-offset-2 hover:opacity-75 cursor-pointer"
                        style={{ color: 'var(--ink-secondary)' }}
                      >
                        {lang === 'zh-TW' ? '載入 COMFI 實拍' : 'COMFI photos'}
                      </button>
                    </>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* ==================== STEP 2A: CHOOSE PHOTO METHOD ==================== */}
          {step === 'method' && (
            <div className="space-y-5">
              <div className="space-y-1.5">
                <div className="text-xs font-medium tnum" style={{ color: 'var(--ink-tertiary)' }}>
                  {heightVal} cm{weightVal != null ? ` · ${weightVal} kg` : ''}
                </div>
                <h1 className="text-2xl font-semibold tracking-tight" style={{ color: 'var(--ink-primary)' }}>
                  {lang === 'zh-TW' ? '要怎麼準備兩張全身照？' : 'How would you like to add photos?'}
                </h1>
                <p className="text-sm leading-relaxed" style={{ color: 'var(--ink-secondary)' }}>
                  {lang === 'zh-TW'
                    ? '需要一張正面照與一張 90° 側面照，穿貼身衣褲最準確。'
                    : 'We need one front view and one 90° side view in fitted clothing.'}
                </p>
              </div>

              <div className="space-y-3">
                {/* Path A: Guided Solo Selfie Pair (leads directly into inline voice + 12s prep!) */}
                <button
                  type="button"
                  onClick={() => setStep('selfie-prep')}
                  className="w-full text-left p-5 rounded-2xl border transition hover:opacity-90 flex items-center justify-between gap-4 cursor-pointer"
                  style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}
                >
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <Camera className="w-4 h-4" style={{ color: 'var(--accent-tape)' }} />
                      <span className="text-base font-semibold" style={{ color: 'var(--ink-primary)' }}>
                        {lang === 'zh-TW' ? '一個人現在拍（語音引導連拍）' : 'Take photos solo (voice guided)'}
                      </span>
                    </div>
                    <p className="text-xs leading-relaxed" style={{ color: 'var(--ink-secondary)' }}>
                      {lang === 'zh-TW'
                        ? '先聽 12 秒台灣中文語音轉身示範，接著自動倒數連拍正面與側面。'
                        : 'Preview the 12s voice & turn rhythm, then auto-capture front and side.'}
                    </p>
                  </div>
                  <ArrowRight className="w-4 h-4 shrink-0" style={{ color: 'var(--ink-tertiary)' }} />
                </button>

                {/* Path B: Album Upload or Individual Shots */}
                <button
                  type="button"
                  onClick={() => setStep('photos')}
                  className="w-full text-left p-5 rounded-2xl border transition hover:opacity-90 flex items-center justify-between gap-4 cursor-pointer"
                  style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}
                >
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <ImageIcon className="w-4 h-4" style={{ color: 'var(--accent-ruler)' }} />
                      <span className="text-base font-semibold" style={{ color: 'var(--ink-primary)' }}>
                        {lang === 'zh-TW' ? '從相簿選圖，或分開單拍' : 'Choose from album or shoot one by one'}
                      </span>
                    </div>
                    <p className="text-xs leading-relaxed" style={{ color: 'var(--ink-secondary)' }}>
                      {lang === 'zh-TW'
                        ? '已經拍好正面與側面照，或由親友協助拍攝時選這裡最快。'
                        : 'Fastest if you already have photos or someone is helping you take them.'}
                    </p>
                  </div>
                  <ArrowRight className="w-4 h-4 shrink-0" style={{ color: 'var(--ink-tertiary)' }} />
                </button>
              </div>

              <div className="flex items-center justify-center gap-1.5 text-xs pt-1" style={{ color: 'var(--ink-tertiary)' }}>
                <ShieldCheck className="w-3.5 h-3.5" style={{ color: 'var(--status-ok)' }} />
                <span>{text('privacyBadge', lang)}</span>
              </div>
            </div>
          )}

          {/* ==================== STEP 2B: INLINE SELFIE PREP & VOICE REHEARSAL ==================== */}
          {step === 'selfie-prep' && (
            <div className="space-y-5">
              <div className="space-y-1">
                <h1 className="text-xl font-semibold tracking-tight" style={{ color: 'var(--ink-primary)' }}>
                  {lang === 'zh-TW' ? '連拍前先聽一次節奏' : 'Preview the capture rhythm'}
                </h1>
                <p className="text-xs leading-relaxed" style={{ color: 'var(--ink-secondary)' }}>
                  {lang === 'zh-TW'
                    ? '穿合身衣物、長髮盤高露出後頸；手機放腰部高度並退後 3–4 公尺，全程離線語音倒數。'
                    : 'Wear fitted clothes & tie long hair up off the neck. Set phone at waist height, 3–4 m away.'}
                </p>
              </div>

              {cameraMode === null && (
                <VoiceRehearsalStage
                  demoModel={demoModel}
                  theme={theme}
                  lang={lang}
                  voiceEnabled={voiceEnabled}
                  onToggleVoice={() => setVoiceEnabled((v) => !v)}
                />
              )}

              <div className="space-y-2.5">
                {canUseCamera ? (
                  <button
                    type="button"
                    onClick={() => {
                      cuePlayer.stopSpeech();
                      if (voiceEnabled) {
                        cuePlayer.unlock(lang, CAMERA_AUDIO_CUES);
                      }
                      setCameraMode('pair');
                    }}
                    className="w-full h-12 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 cursor-pointer"
                    style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
                  >
                    <Camera className="w-4 h-4" />
                    <span>{lang === 'zh-TW' ? '準備好了，開啟相機連拍' : 'Ready — open camera'}</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => setStep('photos')}
                    className="w-full h-12 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 cursor-pointer"
                    style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
                  >
                    <ImageIcon className="w-4 h-4" />
                    <span>{lang === 'zh-TW' ? '此裝置無相機權限，改從相簿選圖' : 'No camera access — choose from album'}</span>
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => setStep('photos')}
                  className="w-full h-9 text-xs font-medium hover:opacity-75 cursor-pointer"
                  style={{ color: 'var(--ink-secondary)' }}
                >
                  {lang === 'zh-TW' ? '改為從相簿選圖' : 'Use album photos instead'}
                </button>
              </div>
            </div>
          )}

          {/* ==================== STEP 3: PHOTOS & SILHOUETTE CONFIRMATION ==================== */}
          {step === 'photos' && (
            <div className="space-y-5">
              <div className="flex items-end justify-between gap-2">
                <div className="space-y-1">
                  <button
                    type="button"
                    onClick={() => {
                      cancelOperation();
                      setStep('basics');
                    }}
                    className="text-xs font-medium tnum underline underline-offset-2 hover:opacity-75 cursor-pointer"
                    style={{ color: 'var(--ink-tertiary)' }}
                  >
                    {heightValid
                      ? `${heightVal} cm${weightVal != null ? ` · ${weightVal} kg` : ''}`
                      : lang === 'zh-TW'
                        ? '點此填寫身高'
                        : 'Tap to enter height'}
                  </button>
                  <h1 className="text-xl font-semibold tracking-tight" style={{ color: 'var(--ink-primary)' }}>
                    {views.front && views.side
                      ? lang === 'zh-TW'
                        ? '確認剪影，準備建立 3D'
                        : 'Confirm masks & build 3D'
                      : lang === 'zh-TW'
                        ? '選取正面與 90° 側面照'
                        : 'Add front & 90° side photos'}
                  </h1>
                </div>

                {views.front && views.side && (
                  <button
                    type="button"
                    disabled={Boolean(busyTitle)}
                    onClick={handleSwap}
                    className="text-xs font-medium flex items-center gap-1 hover:opacity-75 cursor-pointer disabled:opacity-40 shrink-0 pb-1"
                    style={{ color: 'var(--accent-tape)' }}
                  >
                    <ArrowLeftRight className="w-3.5 h-3.5" />
                    <span>{text('swapViews', lang)}</span>
                  </button>
                )}
              </div>

              {/* Clean 2-Card Front / Side Grid */}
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
                      className="rounded-2xl border overflow-hidden flex flex-col"
                      style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}
                    >
                      <button
                        type="button"
                        disabled={Boolean(busyTitle)}
                        onClick={() => (entry ? setEditingSlot(slot) : inputRef.current?.click())}
                        className="relative aspect-[3/4] w-full flex items-center justify-center overflow-hidden cursor-pointer"
                        style={{ background: 'var(--bg-stage)' }}
                      >
                        {entry ? (
                          <SilhouetteThumb entry={entry} dark={theme === 'dark'} />
                        ) : (
                          <div className="text-center px-3 space-y-2">
                            <div
                              className="w-10 h-10 mx-auto rounded-full flex items-center justify-center"
                              style={{ background: 'var(--surface-muted)', color: 'var(--ink-secondary)' }}
                            >
                              <ImageIcon className="w-4 h-4" />
                            </div>
                            <div className="text-xs font-semibold" style={{ color: 'var(--ink-primary)' }}>
                              {slot === 'front' ? text('front', lang) : text('side', lang)}
                            </div>
                            <p className="text-[11px] leading-snug whitespace-pre-line" style={{ color: 'var(--ink-tertiary)' }}>
                              {slot === 'front'
                                ? lang === 'zh-TW'
                                  ? '點擊選圖或拖放\n正面站直、雙臂微張離身'
                                  : 'Tap or drop\nFace front, arms slightly out'
                                : lang === 'zh-TW'
                                  ? '點擊選圖或拖放\n90° 側身、手臂放鬆'
                                  : 'Tap or drop\n90° side, arms relaxed'}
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
                      </button>

                      <div
                        className="p-2 border-t flex items-center justify-between gap-1.5"
                        style={{ borderColor: 'var(--border-hairline)' }}
                      >
                        {entry ? (
                          <>
                            <button
                              type="button"
                              disabled={Boolean(busyTitle)}
                              onClick={() => setEditingSlot(slot)}
                              className="flex-1 h-8 rounded-lg text-xs font-medium flex items-center justify-center gap-1 hover:opacity-80 cursor-pointer disabled:opacity-40"
                              style={{ background: 'var(--surface-muted)', color: 'var(--ink-primary)' }}
                            >
                              <Brush className="w-3 h-3" />
                              <span>{text('editMask', lang)}</span>
                            </button>
                            {canUseCamera && (
                              <button
                                type="button"
                                disabled={Boolean(busyTitle)}
                                onClick={() => setCameraMode(slot)}
                                className="w-8 h-8 rounded-lg flex items-center justify-center hover:opacity-70 cursor-pointer disabled:opacity-40"
                                style={{ color: 'var(--ink-secondary)' }}
                                aria-label={lang === 'zh-TW' ? `重拍${text(slot, lang)}` : `Retake ${slot}`}
                                title={lang === 'zh-TW' ? `重拍${text(slot, lang)}` : `Retake ${slot}`}
                              >
                                <Camera className="w-3.5 h-3.5" />
                              </button>
                            )}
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
                            {canUseCamera && (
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
                      {entry && (() => {
                        const issues = collectViewIssues(slot, entry, sampleKey === null)
                          .map((code) => ({ code, msg: flagMessage(code, lang) }))
                          .filter((x): x is { code: string; msg: string } => Boolean(x.msg));
                        if (!issues.length) return null;
                        return (
                          <div
                            className="px-2.5 py-2 border-t text-[11px] leading-snug space-y-1"
                            style={{
                              background: 'var(--status-warn-bg)',
                              borderColor: 'var(--status-warn-border)',
                              color: 'var(--status-warn)',
                            }}
                            role="status"
                          >
                            {issues.map(({ code, msg }) => (
                              <p key={code}>{msg}</p>
                            ))}
                          </div>
                        );
                      })()}
                    </div>
                  );
                })}
              </div>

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

              <div className="space-y-2.5">
                <button
                  type="button"
                  disabled={!canBuild}
                  onClick={() => void handleBuild()}
                  className="w-full h-12 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition disabled:opacity-35 cursor-pointer"
                  style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
                >
                  <span>
                    {!heightValid
                      ? lang === 'zh-TW'
                        ? '請先填寫身高'
                        : 'Enter height first'
                      : text('buildModel', lang)}
                  </span>
                  <ArrowRight className="w-4 h-4" />
                </button>

                {!views.front && !views.side && (
                  <div className="flex flex-wrap items-center justify-center gap-2 text-xs" style={{ color: 'var(--ink-tertiary)' }}>
                    <button
                      type="button"
                      disabled={Boolean(busyTitle)}
                      onClick={() => void handleLoadSample('bodym', false)}
                      className="underline underline-offset-2 hover:opacity-75 cursor-pointer"
                      style={{ color: 'var(--ink-secondary)' }}
                    >
                      {text('trySampleBodyM', lang)}
                    </button>
                    {simd && (
                      <>
                        <span>·</span>
                        <button
                          type="button"
                          disabled={Boolean(busyTitle)}
                          onClick={() => void handleLoadSample('comfi', false)}
                          className="underline underline-offset-2 hover:opacity-75 cursor-pointer"
                          style={{ color: 'var(--ink-secondary)' }}
                        >
                          {text('trySampleComfi', lang)}
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </main>

      <CameraModal
        open={cameraMode !== null}
        mode={cameraMode ?? 'front'}
        lang={lang}
        voiceEnabled={voiceEnabled}
        onClose={() => setCameraMode(null)}
        onCaptureSingle={(slot, canvas) => void processCanvases({ [slot]: canvas }, null)}
        onCapturePair={(front, side) => void processCanvases({ front, side }, null)}
        onFallbackAlbum={(slot) => {
          setStep('photos');
          (slot === 'front' ? frontInputRef : sideInputRef).current?.click();
        }}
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
