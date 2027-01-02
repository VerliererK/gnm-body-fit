import { useEffect, useState } from 'react';
import { OfflineModal } from './components/OfflineModal';
import { ShareExportModal } from './components/ShareExportModal';
import type { Lang, Unit } from './data/measurements';
import { cuePlayer } from './engine/audio';
import { closeEngineWorkers, loadPrebakedDemo } from './engine/client';
import { inspectOfflineAssets, registerPwaServiceWorker } from './engine/offline';
import type { BodyModelData, ScreenId, ThemeMode } from './engine/types';
import { CaptureScreen } from './screens/CaptureScreen';
import { ExplorerScreen } from './screens/ExplorerScreen';
import { LandingScreen } from './screens/LandingScreen';

function initialTheme(): ThemeMode {
  try {
    const saved = localStorage.getItem('gnm-theme');
    if (saved === 'light' || saved === 'dark') return saved;
  } catch {
    // ignore storage errors
  }
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function initialLang(): Lang {
  const param = new URLSearchParams(window.location.search).get('lang');
  if (param === 'en') return 'en';
  if (param === 'zh-TW') return 'zh-TW';
  return navigator.language.toLowerCase().startsWith('zh') ? 'zh-TW' : 'en';
}

export interface ManualMetricsDraft {
  heightStr: string;
  weightStr: string;
}

const EMPTY_MANUAL_DRAFT: ManualMetricsDraft = { heightStr: '', weightStr: '' };

export function App() {
  const [theme, setTheme] = useState<ThemeMode>(initialTheme);
  const [lang, setLang] = useState<Lang>(initialLang);
  const [unit, setUnit] = useState<Unit>('cm');
  const [screen, setScreen] = useState<ScreenId>('landing');
  const [captureInitialSample, setCaptureInitialSample] = useState<'bodym' | 'comfi' | null>(null);
  const [manualDraft, setManualDraft] = useState<ManualMetricsDraft>(EMPTY_MANUAL_DRAFT);

  const [demoModel, setDemoModel] = useState<BodyModelData | null>(null);
  const [demoLoading, setDemoLoading] = useState(true);
  const [activeModel, setActiveModel] = useState<BodyModelData | null>(null);

  const [shareOpen, setShareOpen] = useState(false);
  const [offlineOpen, setOfflineOpen] = useState(false);
  const [offlineReady, setOfflineReady] = useState(false);

  // Sync theme token attribute & status bar theme-color
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    const color = theme === 'dark' ? '#131416' : '#F2EFE9';
    const meta = document.getElementById('gnm-theme-color');
    if (meta) meta.setAttribute('content', color);
    try {
      localStorage.setItem('gnm-theme', theme);
    } catch {
      // ignore
    }
  }, [theme]);

  useEffect(() => {
    document.documentElement.lang = lang === 'zh-TW' ? 'zh-Hant' : 'en';
  }, [lang]);

  // Boot: 0-second pre-baked BodyM demo + SW registration + quiet offline check
  useEffect(() => {
    let alive = true;
    void registerPwaServiceWorker();
    loadPrebakedDemo()
      .then((model) => {
        if (alive) {
          setDemoModel(model);
          setDemoLoading(false);
        }
      })
      .catch(() => {
        if (alive) setDemoLoading(false);
      });

    void inspectOfflineAssets().then((info) => {
      if (alive) setOfflineReady(info.ready);
    });

    const onHide = () => {
      closeEngineWorkers();
      cuePlayer.stopSpeech();
    };
    window.addEventListener('pagehide', onHide);
    return () => {
      alive = false;
      window.removeEventListener('pagehide', onHide);
    };
  }, []);

  const toggleTheme = () => setTheme((t) => (t === 'light' ? 'dark' : 'light'));
  const toggleLang = () => setLang((l) => (l === 'zh-TW' ? 'en' : 'zh-TW'));
  const toggleUnit = () => setUnit((u) => (u === 'cm' ? 'in' : 'cm'));

  const handleClearSession = () => {
    closeEngineWorkers();
    cuePlayer.stopSpeech();
    setActiveModel(null);
    setCaptureInitialSample(null);
    setManualDraft(EMPTY_MANUAL_DRAFT);
    setScreen('landing');
  };

  return (
    <div className="h-full w-full overflow-hidden">
      {screen === 'landing' && (
        <LandingScreen
          demoModel={demoModel}
          demoLoading={demoLoading}
          theme={theme}
          lang={lang}
          unit={unit}
          offlineReady={offlineReady}
          onToggleTheme={toggleTheme}
          onToggleLang={toggleLang}
          onOpenOffline={() => setOfflineOpen(true)}
          onStartOwn={() => {
            setCaptureInitialSample(null);
            setScreen('capture');
          }}
          onExploreDemo={() => {
            if (!demoModel) return;
            setActiveModel(demoModel);
            setScreen('explorer');
          }}
          onTryComfi={() => {
            setCaptureInitialSample('comfi');
            setScreen('capture');
          }}
        />
      )}

      {screen === 'capture' && (
        <CaptureScreen
          demoModel={demoModel}
          theme={theme}
          lang={lang}
          initialSample={captureInitialSample}
          initialMetrics={manualDraft}
          onManualMetricsChange={(patch) =>
            setManualDraft((prev) => ({ ...prev, ...patch }))
          }
          onToggleTheme={toggleTheme}
          onBack={() => {
            setCaptureInitialSample(null);
            setScreen('landing');
          }}
          onSolved={(model) => {
            setCaptureInitialSample(null);
            setActiveModel(model);
            setScreen('explorer');
          }}
        />
      )}

      {screen === 'explorer' && activeModel && (
        <ExplorerScreen
          model={activeModel}
          theme={theme}
          lang={lang}
          unit={unit}
          onToggleTheme={toggleTheme}
          onToggleUnit={toggleUnit}
          onBack={() => setScreen(activeModel.id === 'demo-bodym' ? 'landing' : 'capture')}
          onOpenShare={() => setShareOpen(true)}
          onBuildOwn={() => {
            setCaptureInitialSample(null);
            setScreen('capture');
          }}
        />
      )}

      <ShareExportModal
        open={shareOpen}
        model={activeModel}
        theme={theme}
        lang={lang}
        unit={unit}
        onClose={() => setShareOpen(false)}
      />

      <OfflineModal
        open={offlineOpen}
        lang={lang}
        onClose={() => setOfflineOpen(false)}
        onStatusChange={setOfflineReady}
        onClearSession={handleClearSession}
      />
    </div>
  );
}
