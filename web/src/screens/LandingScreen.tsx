import { useState } from 'react';
import { ArrowRight, Download, Moon, ShieldCheck, Sparkles, Sun } from 'lucide-react';
import { BodyStage3D } from '../components/BodyStage3D';
import { text } from '../data/i18n';
import { formatLength, MEASUREMENT_BY_ID, type Lang, type Unit } from '../data/measurements';
import type { BodyModelData, ThemeMode } from '../engine/types';

export interface LandingScreenProps {
  demoModel: BodyModelData | null;
  demoLoading: boolean;
  theme: ThemeMode;
  lang: Lang;
  unit: Unit;
  offlineReady: boolean;
  onToggleTheme: () => void;
  onToggleLang: () => void;
  onOpenOffline: () => void;
  onStartOwn: () => void;
  onExploreDemo: () => void;
  onTryComfi: () => void;
}

const HERO_TAPES = ['chest', 'waist', 'hip'] as const;

export function LandingScreen({
  demoModel,
  demoLoading,
  theme,
  lang,
  unit,
  offlineReady,
  onToggleTheme,
  onToggleLang,
  onOpenOffline,
  onStartOwn,
  onExploreDemo,
  onTryComfi,
}: LandingScreenProps) {
  const [heroKey, setHeroKey] = useState<string>('waist');

  return (
    <div className="h-full w-full flex flex-col stage-surface overflow-hidden">
      {/* Minimal Top Bar */}
      <header
        className="shrink-0 px-4 sm:px-6 z-20"
        style={{ paddingTop: 'env(safe-area-inset-top, 0px)' }}
      >
        <div className="h-14 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <img src="./mark.svg" alt="" className="w-7 h-7 rounded-lg" />
            <span className="text-sm font-semibold tracking-tight" style={{ color: 'var(--ink-primary)' }}>
              {text('brand', lang)}
            </span>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onOpenOffline}
              className="glass-surface h-9 px-3 rounded-full text-xs font-medium flex items-center gap-1.5 transition hover:opacity-80"
              style={{ color: offlineReady ? 'var(--status-ok)' : 'var(--ink-secondary)' }}
              aria-label={text('offline', lang)}
            >
              <Download className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">
                {offlineReady ? (lang === 'zh-TW' ? '離線就緒' : 'Offline ready') : text('offline', lang)}
              </span>
            </button>

            <button
              type="button"
              onClick={onToggleLang}
              className="glass-surface h-9 px-3 rounded-full text-xs font-medium transition hover:opacity-80"
              style={{ color: 'var(--ink-secondary)' }}
            >
              {lang === 'zh-TW' ? 'EN' : '繁中'}
            </button>

            <button
              type="button"
              onClick={onToggleTheme}
              className="glass-surface h-9 w-9 rounded-full flex items-center justify-center transition hover:opacity-80"
              style={{ color: 'var(--ink-secondary)' }}
              aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
            >
              {theme === 'light' ? <Moon className="w-4 h-4" /> : <Sun className="w-4 h-4" />}
            </button>
          </div>
        </div>
      </header>

      {/* Main Content: Mobile vertical (3D top + anchored CTA bottom), Desktop balanced 2-column */}
      <main className="flex-1 min-h-0 flex flex-col lg:flex-row items-stretch">
        {/* Interactive 0-Second 3D Stage */}
        <section className="relative flex-1 min-h-[290px] lg:min-h-0 lg:w-[56%] flex flex-col">
          <div className="flex-1 min-h-0 relative">
            {demoModel ? (
              <BodyStage3D
                model={demoModel}
                theme={theme}
                lang={lang}
                unit={unit}
                activeKey={heroKey}
                autoSpin
              />
            ) : (
              <div className="h-full w-full flex items-center justify-center">
                <div className="text-xs tnum" style={{ color: 'var(--ink-tertiary)' }}>
                  {demoLoading
                    ? lang === 'zh-TW'
                      ? '載入互動 3D 範例中…'
                      : 'Loading 3D preview…'
                    : lang === 'zh-TW'
                      ? '3D 範例暫無法載入'
                      : 'Preview unavailable'}
                </div>
              </div>
            )}
          </div>

          {/* Dedicated non-overlapping 3-tape switcher strip beneath the 3D mannequin */}
          {demoModel && (
            <div className="shrink-0 py-2.5 flex flex-col items-center gap-1.5 px-4">
              <div className="glass-surface rounded-full p-1 flex items-center gap-1 shadow-sm">
                {HERO_TAPES.map((k) => {
                  const active = heroKey === k;
                  const val = demoModel.values_cm[k] ?? 0;
                  return (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setHeroKey(k)}
                      className="px-3 py-1 rounded-full text-xs font-medium tnum transition flex items-center gap-1.5 cursor-pointer"
                      style={{
                        background: active ? 'var(--accent-tape)' : 'transparent',
                        color: active ? 'var(--accent-tape-fg)' : 'var(--ink-secondary)',
                      }}
                    >
                      <span>{MEASUREMENT_BY_ID[k]?.label[lang]}</span>
                      <span className="font-semibold">{formatLength(val, unit)}</span>
                    </button>
                  );
                })}
              </div>
              <span className="text-[11px]" style={{ color: 'var(--ink-tertiary)' }}>
                {text('demoChip', lang)}
              </span>
            </div>
          )}
        </section>

        {/* Clean Editorial Copy & Actions */}
        <section
          className="shrink-0 lg:w-[44%] flex flex-col justify-center px-6 pt-3 lg:px-12 lg:py-10"
          style={{ paddingBottom: 'calc(env(safe-area-inset-bottom, 0px) + 24px)' }}
        >
          <div className="max-w-md mx-auto lg:mx-0 w-full space-y-4 lg:space-y-6">
            <div className="space-y-2.5">
              <h1
                className="text-2xl sm:text-3xl lg:text-4xl font-semibold tracking-tight leading-tight"
                style={{ color: 'var(--ink-primary)' }}
              >
                {text('heroTitle', lang)}
              </h1>
              <p className="text-sm sm:text-base leading-relaxed" style={{ color: 'var(--ink-secondary)' }}>
                {text('heroSubtitle', lang)}
              </p>
            </div>

            <div className="space-y-2.5">
              <button
                type="button"
                onClick={onStartOwn}
                className="w-full h-12 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition active:scale-[0.99] cursor-pointer"
                style={{
                  background: 'var(--accent-tape)',
                  color: 'var(--accent-tape-fg)',
                }}
              >
                <span>{text('ctaStart', lang)}</span>
                <ArrowRight className="w-4 h-4" />
              </button>

              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={onExploreDemo}
                  disabled={!demoModel}
                  className="h-10 px-3 rounded-xl text-xs font-medium border transition hover:opacity-80 disabled:opacity-40 cursor-pointer"
                  style={{
                    background: 'var(--surface)',
                    borderColor: 'var(--border-hairline)',
                    color: 'var(--ink-primary)',
                  }}
                >
                  {text('ctaExploreDemo', lang)}
                </button>
                <button
                  type="button"
                  onClick={onTryComfi}
                  className="h-10 px-3 rounded-xl text-xs font-medium border flex items-center justify-center gap-1.5 transition hover:opacity-80 cursor-pointer"
                  style={{
                    background: 'var(--surface)',
                    borderColor: 'var(--border-hairline)',
                    color: 'var(--ink-primary)',
                  }}
                >
                  <Sparkles className="w-3.5 h-3.5" style={{ color: 'var(--accent-tape)' }} />
                  <span className="truncate">{text('ctaTryComfi', lang)}</span>
                </button>
              </div>
            </div>

            <div
              className="flex items-center gap-2 text-xs pt-1"
              style={{ color: 'var(--ink-tertiary)' }}
            >
              <ShieldCheck className="w-4 h-4 shrink-0" style={{ color: 'var(--status-ok)' }} />
              <span>{text('privacyBadge', lang)}</span>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
