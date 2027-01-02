import { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, ChevronDown, ChevronUp, Moon, Ruler, Share2, Sun, X } from 'lucide-react';
import { BodyStage3D } from '../components/BodyStage3D';
import { OverlayCanvas } from '../components/OverlayCanvas';
import { flagMessage, text } from '../data/i18n';
import {
  filterMeasurementsByTab,
  formatLength,
  MEASUREMENT_BY_ID,
  type CameraPresetId,
  type Lang,
  type Phase1Tab,
  type Unit,
} from '../data/measurements';
import type { BodyModelData, ThemeMode } from '../engine/types';
import { resolveTorsoSlice } from '../engine/viewer3d';

export interface ExplorerScreenProps {
  model: BodyModelData;
  theme: ThemeMode;
  lang: Lang;
  unit: Unit;
  onToggleTheme: () => void;
  onToggleUnit: () => void;
  onBack: () => void;
  onOpenShare: () => void;
  onBuildOwn?: () => void;
}

const TABS: Array<{ id: Phase1Tab; copyKey: 'tabCore' | 'tabUpper' | 'tabLower' | 'tabAll' }> = [
  { id: 'core', copyKey: 'tabCore' },
  { id: 'upper', copyKey: 'tabUpper' },
  { id: 'lower', copyKey: 'tabLower' },
  { id: 'all', copyKey: 'tabAll' },
];

export function ExplorerScreen({
  model,
  theme,
  lang,
  unit,
  onToggleTheme,
  onToggleUnit,
  onBack,
  onOpenShare,
  onBuildOwn,
}: ExplorerScreenProps) {
  const [viewMode, setViewMode] = useState<'3d' | 'overlay'>('3d');
  const [tab, setTab] = useState<Phase1Tab>('core');
  const [activeKey, setActiveKey] = useState<string>('waist');
  const [sheetExpanded, setSheetExpanded] = useState(false);

  // Free horizontal torso tape (cleanly hidden until toggled on)
  const [rulerOpen, setRulerOpen] = useState(false);
  const defaultSliceCm = useMemo(() => {
    const w = model.section_heights_cm.waist ?? (model.bounds_cm[0] + model.bounds_cm[1]) / 2;
    return Math.round(Math.max(model.bounds_cm[0], Math.min(model.bounds_cm[1], w)) * 10) / 10;
  }, [model]);
  const [sliceHeightCm, setSliceHeightCm] = useState<number>(defaultSliceCm);

  useEffect(() => {
    setSliceHeightCm(defaultSliceCm);
  }, [defaultSliceCm]);

  const sliceRow = useMemo(
    () => (rulerOpen ? resolveTorsoSlice(model, sliceHeightCm) : null),
    [model, rulerOpen, sliceHeightCm],
  );

  const [camCmd, setCamCmd] = useState<{
    id: number;
    angle?: 'front' | 'angle' | 'side' | 'back';
    preset?: CameraPresetId;
  } | null>(null);

  const visibleItems = useMemo(() => filterMeasurementsByTab(tab), [tab]);
  const activeDef = MEASUREMENT_BY_ID[activeKey] ?? MEASUREMENT_BY_ID.waist!;
  const activeCm =
    activeKey === 'slice' && sliceRow
      ? sliceRow.girth_cm
      : model.values_cm[activeKey] ?? model.values_cm.waist ?? 0;

  const hasOverlay = Boolean(model.projection);
  const hasTorsoRuler = model.torso.length > 0;

  const warnings = useMemo(() => {
    const all = [...(model.diagnostics.flags ?? []), ...(model.diagnostics.capture_advice ?? [])];
    const msgs: string[] = [];
    for (const code of all) {
      const m = flagMessage(code, lang);
      if (m && !msgs.includes(m)) msgs.push(m);
    }
    return msgs;
  }, [model, lang]);

  const handleSelectMeasurement = (id: string) => {
    setRulerOpen(false);
    setActiveKey(id);
    const def = MEASUREMENT_BY_ID[id];
    if (viewMode === 'overlay' && !def?.overlaySupported) {
      setViewMode('3d');
    }
    if (sheetExpanded) setSheetExpanded(false);
  };

  const handleToggleRuler = () => {
    if (rulerOpen) {
      setRulerOpen(false);
      setActiveKey('waist');
    } else {
      setRulerOpen(true);
      setActiveKey('slice');
      setCamCmd({ id: Date.now(), preset: 'torso_3q' });
    }
  };

  const crossSectionPoints = useMemo(() => {
    if (!sliceRow || !model.torso.length) return '';
    const pts = sliceRow.path_xz_m;
    const xs = pts.map((p) => p[0]);
    const zs = pts.map((p) => p[1]);
    const midX = (Math.min(...xs) + Math.max(...xs)) / 2;
    const midZ = (Math.min(...zs) + Math.max(...zs)) / 2;
    const maxW = Math.max(1, ...model.torso.map((r) => r.width_cm));
    const maxD = Math.max(1, ...model.torso.map((r) => r.depth_cm));
    const scale = Math.min(8200 / maxW, 5600 / maxD);
    return pts.map(([x, z]) => `${(50 + (x - midX) * scale).toFixed(1)},${(34 - (z - midZ) * scale).toFixed(1)}`).join(' ');
  }, [sliceRow, model.torso]);

  return (
    <div className="h-full w-full flex flex-col lg:flex-row stage-surface overflow-hidden">
      {/* LEFT / TOP: Persistent 3D or Overlay Stage */}
      <section className="relative flex-1 min-w-0 min-h-0 stage-surface overflow-hidden">
        {/* Clean Minimal Floating Top Bar (4 focused items only) */}
        <div
          className="absolute left-3 right-3 z-20 flex items-center justify-between gap-2 pointer-events-none"
          style={{ top: 'calc(env(safe-area-inset-top, 0px) + 12px)' }}
        >
          <button
            type="button"
            onClick={onBack}
            className="pointer-events-auto glass-surface h-9 px-3 rounded-full text-xs font-medium flex items-center gap-1.5 transition hover:opacity-80 cursor-pointer"
            style={{ color: 'var(--ink-primary)' }}
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>{text('back', lang)}</span>
          </button>

          {hasOverlay && (
            <div className="pointer-events-auto glass-surface rounded-full p-0.5 flex items-center text-xs">
              <button
                type="button"
                onClick={() => setViewMode('3d')}
                className="px-3 py-1 rounded-full font-medium transition cursor-pointer"
                style={{
                  background: viewMode === '3d' ? 'var(--accent-tape)' : 'transparent',
                  color: viewMode === '3d' ? 'var(--accent-tape-fg)' : 'var(--ink-secondary)',
                }}
              >
                {text('mode3d', lang)}
              </button>
              <button
                type="button"
                onClick={() => setViewMode('overlay')}
                className="px-3 py-1 rounded-full font-medium transition cursor-pointer"
                style={{
                  background: viewMode === 'overlay' ? 'var(--accent-tape)' : 'transparent',
                  color: viewMode === 'overlay' ? 'var(--accent-tape-fg)' : 'var(--ink-secondary)',
                }}
              >
                {text('modeOverlay', lang)}
              </button>
            </div>
          )}

          <div className="pointer-events-auto flex items-center gap-1.5">
            <button
              type="button"
              onClick={onToggleTheme}
              className="glass-surface h-9 w-9 rounded-full flex items-center justify-center transition hover:opacity-80 cursor-pointer"
              style={{ color: 'var(--ink-secondary)' }}
              aria-label="Toggle theme"
            >
              {theme === 'light' ? <Moon className="w-4 h-4" /> : <Sun className="w-4 h-4" />}
            </button>
            <button
              type="button"
              onClick={onOpenShare}
              className="glass-surface h-9 px-3 rounded-full text-xs font-medium flex items-center gap-1.5 transition hover:opacity-80 cursor-pointer"
              style={{ color: 'var(--ink-primary)' }}
            >
              <Share2 className="w-3.5 h-3.5" style={{ color: 'var(--accent-tape)' }} />
              <span className="hidden sm:inline">{text('share', lang)}</span>
            </button>
          </div>
        </div>

        {/* Stage Content */}
        {viewMode === '3d' ? (
          <BodyStage3D
            model={model}
            theme={theme}
            lang={lang}
            unit={unit}
            activeKey={activeKey}
            sliceHeightCm={rulerOpen ? sliceHeightCm : null}
            sliceRow={sliceRow}
            cameraCommand={camCmd}
          />
        ) : (
          <OverlayCanvas
            model={model}
            theme={theme}
            lang={lang}
            unit={unit}
            activeKey={activeKey}
            sliceRow={sliceRow}
          />
        )}

        {/* Free Horizontal Tape Floating Card (only shown when user opens it) */}
        {rulerOpen && hasTorsoRuler && (
          <div
            className="absolute left-3 right-3 sm:left-4 sm:right-auto sm:w-72 bottom-14 z-20 glass-surface rounded-2xl p-3 space-y-2.5 shadow-lg"
            role="region"
            aria-label={text('freeRuler', lang)}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold flex items-center gap-1.5" style={{ color: 'var(--accent-ruler)' }}>
                <Ruler className="w-3.5 h-3.5" />
                {text('freeRuler', lang)}
              </span>
              <button
                type="button"
                onClick={handleToggleRuler}
                className="w-6 h-6 rounded-full flex items-center justify-center hover:opacity-70 cursor-pointer"
                style={{ color: 'var(--ink-secondary)' }}
                aria-label="Close free tape"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>

            {sliceRow && (
              <div className="flex items-center gap-3">
                <svg viewBox="0 0 100 68" className="w-20 h-14 shrink-0">
                  <polygon
                    points={crossSectionPoints}
                    fill="var(--accent-ruler-soft)"
                    stroke="var(--accent-ruler)"
                    strokeWidth="2"
                  />
                </svg>
                <div className="text-xs tnum space-y-0.5 min-w-0">
                  <div className="text-base font-semibold" style={{ color: 'var(--ink-primary)' }}>
                    {formatLength(sliceRow.girth_cm, unit)} {unit}
                  </div>
                  <div style={{ color: 'var(--ink-secondary)' }}>
                    {lang === 'zh-TW' ? '離地' : 'Floor'} {formatLength(sliceRow.height_cm, unit)} {unit}
                  </div>
                  <div style={{ color: 'var(--ink-tertiary)' }}>
                    {lang === 'zh-TW' ? '寬' : 'W'} {formatLength(sliceRow.width_cm, unit)} ·{' '}
                    {lang === 'zh-TW' ? '厚' : 'D'} {formatLength(sliceRow.depth_cm, unit)}
                  </div>
                </div>
              </div>
            )}

            <input
              type="range"
              min={model.bounds_cm[0]}
              max={model.bounds_cm[1]}
              step={0.1}
              value={sliceHeightCm}
              onChange={(e) => setSliceHeightCm(Number(e.target.value))}
              className="w-full cursor-pointer"
              style={{ accentColor: 'var(--accent-ruler)' }}
              aria-label={lang === 'zh-TW' ? '水平皮尺離地高度' : 'Horizontal tape elevation'}
            />
          </div>
        )}

        {/* Minimal Bottom Stage Controls (Only in 3D mode) */}
        {viewMode === '3d' && (
          <div className="absolute bottom-3 left-3 right-3 z-20 flex items-center justify-between gap-2 pointer-events-none">
            {hasTorsoRuler ? (
              <button
                type="button"
                onClick={handleToggleRuler}
                className="pointer-events-auto glass-surface h-8 px-3 rounded-full text-xs font-medium flex items-center gap-1.5 transition hover:opacity-85 cursor-pointer"
                style={{
                  background: rulerOpen ? 'var(--accent-ruler)' : undefined,
                  color: rulerOpen ? '#FFFFFF' : 'var(--ink-primary)',
                  borderColor: rulerOpen ? 'transparent' : undefined,
                }}
              >
                <Ruler className="w-3.5 h-3.5" />
                <span>{text('freeRuler', lang)}</span>
              </button>
            ) : (
              <div />
            )}

            <div className="pointer-events-auto glass-surface rounded-full p-0.5 flex items-center gap-0.5 text-xs">
              {(
                [
                  ['front', 'front'],
                  ['angle', 'angle'],
                  ['side', 'side'],
                  ['back', 'rear'],
                ] as const
              ).map(([angle, copyKey]) => (
                <button
                  key={angle}
                  type="button"
                  onClick={() => setCamCmd({ id: Date.now(), angle })}
                  className="px-2.5 py-1 rounded-full font-medium transition hover:opacity-80 cursor-pointer"
                  style={{ color: 'var(--ink-secondary)' }}
                >
                  {text(copyKey, lang)}
                </button>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* RIGHT (Desktop) / BOTTOM (Mobile): Clean Minimal Measurement Panel */}
      <aside
        className={`shrink-0 flex flex-col min-h-0 border-t lg:border-t-0 lg:border-l transition-[height] duration-250 z-20 rounded-t-3xl lg:rounded-none lg:w-[376px] lg:h-full ${
          sheetExpanded ? 'h-[78%]' : 'h-[47%]'
        }`}
        style={{
          background: 'var(--surface)',
          borderColor: 'var(--border-hairline)',
          boxShadow: 'var(--sheet-shadow)',
        }}
      >
        {/* Mobile clean expand toggle bar */}
        <button
          type="button"
          onClick={() => setSheetExpanded((v) => !v)}
          className="lg:hidden shrink-0 pt-2 pb-1 px-4 flex items-center justify-center gap-1.5 text-[11px] cursor-pointer"
          style={{ color: 'var(--ink-tertiary)' }}
          aria-label={sheetExpanded ? 'Collapse measurements' : 'Expand measurements'}
        >
          <span className="w-9 h-1 rounded-full" style={{ background: 'var(--border-strong)' }} />
          {sheetExpanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
        </button>

        {/* Compact Focal Readout Header (~72px) */}
        <div className="shrink-0 px-4 pt-1.5 lg:pt-5 pb-3 border-b" style={{ borderColor: 'var(--border-hairline)' }}>
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="text-xs font-medium" style={{ color: 'var(--ink-secondary)' }}>
                {activeKey === 'slice' ? text('freeRuler', lang) : activeDef.label[lang]}
                {model.sample ? (
                  <span className="ml-1.5 opacity-75">
                    · {model.sample === 'bodym' ? 'BodyM Demo' : 'COMFI Demo'}
                  </span>
                ) : (
                  <span className="ml-1.5 opacity-75 tnum">
                    · {model.inputs.height_cm} cm
                    {model.inputs.weight_kg != null ? ` / ${model.inputs.weight_kg} kg` : ''}
                  </span>
                )}
              </div>
              <div className="flex items-baseline gap-1.5 mt-0.5">
                <span
                  className="text-3xl font-semibold tracking-tight tnum leading-none"
                  style={{ color: 'var(--ink-primary)' }}
                >
                  {formatLength(activeCm, unit)}
                </span>
                <span className="text-sm font-medium" style={{ color: 'var(--ink-secondary)' }}>
                  {unit}
                </span>
              </div>
            </div>

            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={onToggleUnit}
                className="h-8 px-2.5 rounded-full border text-xs font-medium tnum transition hover:opacity-80 cursor-pointer"
                style={{
                  borderColor: 'var(--border-hairline)',
                  color: 'var(--ink-secondary)',
                }}
              >
                {unit}
              </button>
              {model.sample && onBuildOwn && (
                <button
                  type="button"
                  onClick={onBuildOwn}
                  className="h-8 px-3 rounded-full text-xs font-semibold transition hover:opacity-90 cursor-pointer"
                  style={{
                    background: 'var(--accent-tape)',
                    color: 'var(--accent-tape-fg)',
                  }}
                >
                  {lang === 'zh-TW' ? '測自己的' : 'Scan mine'}
                </button>
              )}
            </div>
          </div>

          <div className="mt-1.5 text-xs truncate" style={{ color: 'var(--ink-tertiary)' }}>
            {activeKey === 'slice' && sliceRow
              ? `${lang === 'zh-TW' ? '離地' : 'Floor'} ${formatLength(sliceRow.height_cm, unit)} ${unit}`
              : activeDef.description[lang]}
          </div>
        </div>

        {/* Single Clean Zone Tab Row (Phase 1 Minimalist) */}
        <div className="shrink-0 px-3 py-2 border-b flex items-center gap-1" style={{ borderColor: 'var(--border-hairline)' }}>
          {TABS.map((t) => {
            const on = tab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className="flex-1 py-1.5 rounded-lg text-xs font-medium transition cursor-pointer"
                style={{
                  background: on ? 'var(--accent-tape-soft)' : 'transparent',
                  color: on ? 'var(--accent-tape)' : 'var(--ink-secondary)',
                }}
              >
                {text(t.copyKey, lang)}
              </button>
            );
          })}
        </div>

        {/* Generous Scrollable Measurement List */}
        <div
          className="flex-1 min-h-0 list-scroll"
          style={{
            scrollPaddingBottom: 'calc(env(safe-area-inset-bottom, 0px) + 24px)',
          }}
        >
          <div className="divide-y" style={{ borderColor: 'var(--border-hairline)' }}>
            {visibleItems.map((item) => {
              const active = activeKey === item.id;
              const cm = model.values_cm[item.id] ?? 0;
              const elev = model.section_heights_cm[item.id];
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => handleSelectMeasurement(item.id)}
                  className="w-full px-4 py-3 flex items-center justify-between gap-3 text-left transition cursor-pointer"
                  style={{
                    background: active ? 'var(--accent-tape-soft)' : 'transparent',
                    borderColor: 'var(--border-hairline)',
                  }}
                >
                  <div className="min-w-0">
                    <div
                      className="text-sm leading-snug truncate"
                      style={{
                        color: active ? 'var(--accent-tape)' : 'var(--ink-primary)',
                        fontWeight: active ? 600 : 500,
                      }}
                    >
                      {item.label[lang]}
                    </div>
                    <div className="text-xs truncate mt-0.5" style={{ color: 'var(--ink-tertiary)' }}>
                      {elev != null
                        ? `${lang === 'zh-TW' ? '離地' : 'Floor'} ${formatLength(elev, unit)} ${unit}`
                        : item.shortContext[lang]}
                    </div>
                  </div>

                  <div
                    className="text-sm font-semibold tnum shrink-0"
                    style={{ color: active ? 'var(--accent-tape)' : 'var(--ink-primary)' }}
                  >
                    {formatLength(cm, unit)}{' '}
                    <span className="text-xs font-normal" style={{ color: 'var(--ink-tertiary)' }}>
                      {unit}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>

          {/* Diagnostics warnings only if present, placed calmly at the bottom of the list */}
          {warnings.length > 0 && (
            <div className="p-3.5">
              <div
                className="rounded-xl p-3 text-xs space-y-1 border"
                style={{
                  background: 'var(--status-warn-bg)',
                  borderColor: 'var(--status-warn-border)',
                  color: 'var(--status-warn)',
                }}
              >
                {warnings.map((msg, i) => (
                  <p key={i} className="leading-relaxed">
                    {msg}
                  </p>
                ))}
              </div>
            </div>
          )}

          {/* Guaranteed safe-area scroll tail so the last row clears the iOS home indicator after bounce settles */}
          <div
            aria-hidden="true"
            data-testid="measurement-list-safe-spacer"
            className="shrink-0"
            style={{ height: 'calc(env(safe-area-inset-bottom, 0px) + 24px)' }}
          />
        </div>
      </aside>
    </div>
  );
}
