import { useEffect, useRef, useState } from 'react';
import { Play, RotateCcw, Volume2, VolumeX, X } from 'lucide-react';
import type { Lang } from '../data/measurements';
import { cuePlayer } from '../engine/audio';

export interface RehearsalModalProps {
  open: boolean;
  lang: Lang;
  onClose: () => void;
  onStartPairCamera?: () => void;
}

export function RehearsalModal({ open, lang, onClose, onStartPairCamera }: RehearsalModalProps) {
  const [running, setRunning] = useState(false);
  const [soundOn, setSoundOn] = useState(true);
  const [elapsed, setElapsed] = useState(0); // 0..12 seconds
  const lastCueRef = useRef<string>('');
  const soundRef = useRef(soundOn);
  soundRef.current = soundOn;

  useEffect(() => {
    if (!open) {
      setRunning(false);
      setElapsed(0);
      lastCueRef.current = '';
      cuePlayer.stopSpeech();
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (!running || !open) return;
    const start = performance.now() - elapsed * 1000;
    let raf = 0;

    const triggerOnce = (key: string, fn: () => void) => {
      if (lastCueRef.current === key) return;
      lastCueRef.current = key;
      if (soundRef.current) fn();
    };

    const tick = (now: number) => {
      const sec = Math.min(12, (now - start) / 1000);
      setElapsed(sec);

      if (sec < 0.3) {
        triggerOnce('start', () => {
          cuePlayer.playChime('tick');
          void cuePlayer.speak('face_front', lang, true);
        });
      } else if (sec >= 3.0 && sec < 4.0) {
        triggerOnce('c3', () => cuePlayer.playChime('tick'));
      } else if (sec >= 4.0 && sec < 5.0) {
        triggerOnce('c2', () => cuePlayer.playChime('tick'));
      } else if (sec >= 5.0 && sec < 6.0) {
        triggerOnce('turn', () => {
          cuePlayer.playChime('turn');
          void cuePlayer.speak('turn_side', lang, true);
        });
      } else if (sec >= 9.0 && sec < 10.0) {
        triggerOnce('s3', () => cuePlayer.playChime('tick'));
      } else if (sec >= 10.0 && sec < 11.0) {
        triggerOnce('s2', () => cuePlayer.playChime('tick'));
      } else if (sec >= 11.4) {
        triggerOnce('done', () => {
          cuePlayer.playChime('done');
          void cuePlayer.speak('all_done', lang, true);
        });
      }

      if (sec < 12) {
        raf = requestAnimationFrame(tick);
      } else {
        setRunning(false);
      }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, open, lang]);

  if (!open) return null;

  const phase: 'front' | 'turn' | 'side' | 'done' =
    elapsed < 5 ? 'front' : elapsed < 7.2 ? 'turn' : elapsed < 11.5 ? 'side' : 'done';
  const rotationDeg = elapsed < 5 ? 0 : elapsed < 7 ? ((elapsed - 5) / 2) * 90 : 90;

  const phaseCopy = {
    front: {
      'zh-TW': '面向鏡頭站穩，雙臂向外微張約 30°',
      en: 'Face the camera, arms relaxed ~30° out',
    },
    turn: {
      'zh-TW': '聽到兩聲提示音，原地轉身 90°',
      en: 'Hear two chimes — turn 90° in place',
    },
    side: {
      'zh-TW': '雙腳前後對齊、手臂自然垂放，平視前方',
      en: 'Align feet, relax arms, look straight ahead',
    },
    done: {
      'zh-TW': '完成！兩張照片都拍好了',
      en: 'Done! Both photos captured',
    },
  }[phase][lang];

  const handleRestart = () => {
    cuePlayer.stopSpeech();
    lastCueRef.current = '';
    setElapsed(0);
    setRunning(true);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ background: 'rgba(15, 16, 18, 0.56)', backdropFilter: 'blur(6px)' }}
      role="dialog"
      aria-modal="true"
    >
      <div
        className="w-full max-w-md rounded-2xl border overflow-hidden shadow-2xl"
        style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}
      >
        <div className="px-5 py-3.5 border-b flex items-center justify-between" style={{ borderColor: 'var(--border-hairline)' }}>
          <h2 className="text-sm font-semibold" style={{ color: 'var(--ink-primary)' }}>
            {lang === 'zh-TW' ? '12 秒連拍與自然語音演練' : '12-second voice rehearsal'}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="w-8 h-8 rounded-full flex items-center justify-center hover:opacity-70 cursor-pointer"
            style={{ color: 'var(--ink-secondary)' }}
            aria-label="Close"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4">
          {/* Top-down Footprint Rotation Visual */}
          <div
            className="rounded-2xl p-5 flex flex-col items-center justify-center gap-3 border"
            style={{ background: 'var(--bg-stage)', borderColor: 'var(--border-hairline)' }}
          >
            <svg viewBox="0 0 220 140" className="w-52 h-32">
              {/* Ground cross */}
              <line x1="110" y1="16" x2="110" y2="114" stroke="var(--border-strong)" strokeDasharray="4 4" />
              <line x1="40" y1="68" x2="180" y2="68" stroke="var(--border-strong)" strokeDasharray="4 4" />
              {/* Camera direction */}
              <text x="110" y="132" textAnchor="middle" fontSize="11" fill="var(--ink-tertiary)">
                {lang === 'zh-TW' ? '▲ 鏡頭方向（3–4 m）' : '▲ Camera (3–4 m)'}
              </text>
              {/* Rotating shoulders + footprints */}
              <g transform={`translate(110, 68) rotate(${rotationDeg})`}>
                <ellipse cx="0" cy="0" rx="34" ry="12" fill="var(--accent-tape-soft)" stroke="var(--accent-tape)" strokeWidth="2" />
                <circle cx="0" cy="0" r="9" fill="var(--accent-tape)" />
                {/* Nose direction indicator */}
                <polygon points="0,15 -5,8 5,8" fill="var(--accent-tape)" />
              </g>
            </svg>
            <div className="text-center space-y-1">
              <div className="text-sm font-semibold" style={{ color: 'var(--ink-primary)' }}>
                {phaseCopy}
              </div>
              <div className="text-xs tnum" style={{ color: 'var(--ink-tertiary)' }}>
                {elapsed.toFixed(1)}s / 12.0s · {Math.round(rotationDeg)}°
              </div>
            </div>
          </div>

          {/* Progress bar */}
          <div className="h-1.5 w-full rounded-full overflow-hidden" style={{ background: 'var(--surface-muted)' }}>
            <div
              className="h-full transition-[width] duration-75"
              style={{ width: `${(elapsed / 12) * 100}%`, background: 'var(--accent-tape)' }}
            />
          </div>

          {/* Controls */}
          <div className="flex items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => {
                setSoundOn((s) => {
                  if (s) cuePlayer.stopSpeech();
                  return !s;
                });
              }}
              className="h-9 px-3 rounded-xl border text-xs font-medium flex items-center gap-1.5 cursor-pointer"
              style={{ borderColor: 'var(--border-hairline)', color: 'var(--ink-primary)' }}
            >
              {soundOn ? <Volume2 className="w-3.5 h-3.5" style={{ color: 'var(--accent-tape)' }} /> : <VolumeX className="w-3.5 h-3.5" />}
              <span>{lang === 'zh-TW' ? (soundOn ? '語音開啟' : '已靜音') : soundOn ? 'Voice on' : 'Muted'}</span>
            </button>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleRestart}
                className="h-9 px-3.5 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
              >
                {running ? <RotateCcw className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                <span>
                  {running
                    ? lang === 'zh-TW'
                      ? '重播'
                      : 'Replay'
                    : lang === 'zh-TW'
                      ? '開始演練'
                      : 'Play rehearsal'}
                </span>
              </button>

              {onStartPairCamera && (
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onStartPairCamera();
                  }}
                  className="h-9 px-3.5 rounded-xl border text-xs font-medium cursor-pointer"
                  style={{ borderColor: 'var(--border-hairline)', color: 'var(--ink-primary)' }}
                >
                  {lang === 'zh-TW' ? '開始實拍 →' : 'Open camera →'}
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
