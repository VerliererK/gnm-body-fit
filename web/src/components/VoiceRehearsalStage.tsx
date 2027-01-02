import { useEffect, useRef, useState } from 'react';
import { Check, Play, RotateCcw, Volume2, VolumeX } from 'lucide-react';
import { VOICE_GUIDANCE } from '../data/i18n';
import type { Lang } from '../data/measurements';
import { cuePlayer } from '../engine/audio';
import type { AudioCueKey, BodyModelData, ThemeMode } from '../engine/types';
import { Body3DEngine } from '../engine/viewer3d';

// Optional MUSE-generated silent rehearsal clip: drop `rehearsal.mp4` (or `.webm`)
// into `web/src/assets/` and rebuild; when absent, the real-time 3D mannequin is used.
const OPTIONAL_VIDEOS = import.meta.glob<string>('../assets/rehearsal.{mp4,webm}', {
  eager: true,
  query: '?url',
  import: 'default',
});
const BUNDLED_REHEARSAL_VIDEO: string | null = Object.values(OPTIONAL_VIDEOS)[0] ?? null;

export interface VoiceRehearsalStageProps {
  demoModel: BodyModelData | null;
  theme: ThemeMode;
  lang: Lang;
  voiceEnabled: boolean;
  onToggleVoice: () => void;
  /** Optional explicit silent 12s rehearsal video URL overriding the 3D stage */
  videoUrl?: string | null;
}

type RehearsalPhase = 'front' | 'turn' | 'side' | 'done';

const TOTAL_SEC = 12.0;
// Synced with rehearsal.mp4 frames: subject stands motionless facing front until ~3.8s,
// begins turning at ~3.9s, and settles into full 90° side profile at 6.0s.
export const REHEARSAL_TIMING = {
  totalSec: TOTAL_SEC,
  frontCountdownStartSec: 0.5,
  frontShutterSec: 3.5,
  turnCueSec: 3.7,
  turnMotionStartSec: 3.9,
  turnEndSec: 6.0,
  sideCountdownStartSec: 8.4,
  sideShutterSec: 11.4,
  doneCueSec: 11.58,
} as const;

const REHEARSAL_CUES: readonly AudioCueKey[] = ['face_front', 'turn_side', 'all_done'];

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

function getPhase(sec: number): RehearsalPhase {
  if (sec < REHEARSAL_TIMING.turnCueSec) return 'front';
  if (sec < REHEARSAL_TIMING.turnEndSec) return 'turn';
  if (sec < REHEARSAL_TIMING.sideShutterSec) return 'side';
  return 'done';
}

function getRotationRad(sec: number): number {
  if (sec < REHEARSAL_TIMING.turnMotionStartSec) {
    // Subtle natural breathing sway on front view; remains front-facing through front shutter
    return Math.sin(sec * 1.1) * 0.04;
  }
  if (sec < REHEARSAL_TIMING.turnEndSec) {
    const t = easeInOutCubic(
      (sec - REHEARSAL_TIMING.turnMotionStartSec) /
        (REHEARSAL_TIMING.turnEndSec - REHEARSAL_TIMING.turnMotionStartSec),
    );
    // Rotate +90° so the mannequin smoothly turns to face RIGHT, matching rehearsal.mp4
    return t * (Math.PI / 2);
  }
  // Hold crisp 90-degree right-facing side profile
  return Math.PI / 2 + Math.sin((sec - REHEARSAL_TIMING.turnEndSec) * 0.9) * 0.025;
}

export function VoiceRehearsalStage({
  demoModel,
  theme,
  lang,
  voiceEnabled,
  onToggleVoice,
  videoUrl,
}: VoiceRehearsalStageProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const engineRef = useRef<Body3DEngine | null>(null);
  const flashTimerRef = useRef<number | null>(null);
  const [running, setRunning] = useState(false);
  const [playSession, setPlaySession] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [shutterFlash, setShutterFlash] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [videoFailed, setVideoFailed] = useState(false);

  const activeVideoUrl = !videoFailed ? (videoUrl ?? BUNDLED_REHEARSAL_VIDEO) : null;

  const firedRef = useRef<Set<string>>(new Set());
  const voiceRef = useRef(voiceEnabled);
  voiceRef.current = voiceEnabled;

  // Initialize real 3D mannequin engine when no custom video is active
  useEffect(() => {
    if (activeVideoUrl) return;
    const canvas = canvasRef.current;
    if (!canvas || !demoModel) return;
    const engine = new Body3DEngine(canvas, { theme, autoSpin: false });
    engine.load(demoModel);
    engine.setActive('none', false);
    engine.setCameraImmediate(0, 0.06, 0.96, 0.5);
    engineRef.current = engine;
    return () => {
      engine.dispose();
      engineRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [demoModel, activeVideoUrl]);

  useEffect(() => {
    engineRef.current?.setTheme(theme);
  }, [theme]);

  // Keep 3D mannequin rotation or paused silent video synced with scrubbed elapsed timeline
  useEffect(() => {
    if (activeVideoUrl) {
      const video = videoRef.current;
      if (video && video.readyState >= 1 && !running) {
        const dur = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : TOTAL_SEC;
        const targetTime = Math.min(dur - 0.05, Math.max(0.05, (elapsed / TOTAL_SEC) * dur));
        video.currentTime = targetTime;
      }
      return;
    }
    engineRef.current?.setCameraImmediate(getRotationRad(elapsed), 0.06, 0.96, 0.5);
  }, [elapsed, activeVideoUrl, running]);

  // Play / pause silent video in lockstep with timeline state & replay sessions
  useEffect(() => {
    const video = videoRef.current;
    if (!video || !activeVideoUrl) return;
    if (running) {
      try {
        video.currentTime = 0;
      } catch {
        // ignore if not seekable yet
      }
      void video.play().catch(() => {});
    } else {
      video.pause();
    }
  }, [running, playSession, activeVideoUrl]);

  useEffect(() => {
    return () => {
      if (flashTimerRef.current !== null) {
        window.clearTimeout(flashTimerRef.current);
        flashTimerRef.current = null;
      }
      cuePlayer.stopSpeech();
      cuePlayer.setMuted(false);
    };
  }, []);

  const flashShutter = () => {
    if (flashTimerRef.current !== null) {
      window.clearTimeout(flashTimerRef.current);
    }
    setShutterFlash(true);
    // Instant peak at 3.50s -> 70ms hold -> 110ms fade-out completes by 3.68s (before 3.70s turn cue)
    flashTimerRef.current = window.setTimeout(() => {
      flashTimerRef.current = null;
      setShutterFlash(false);
    }, 70);
  };

  useEffect(() => {
    if (!running) {
      setSpeaking(false);
      return;
    }
    let start = performance.now();
    let raf = 0;
    let lastVideoTime = -1;

    const triggerOnce = (key: string, fn: () => void) => {
      if (firedRef.current.has(key)) return;
      firedRef.current.add(key);
      fn();
    };

    const tick = (now: number) => {
      let sec = Math.min(TOTAL_SEC, Math.max(0, (now - start) / 1000));
      const video = videoRef.current;
      if (activeVideoUrl && video && !video.paused && video.readyState >= 2) {
        const dur = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : TOTAL_SEC;
        const vt = video.currentTime;
        // Lock timeline directly to advancing video frames so shutter flash never lags behind video
        if (vt > 0.01 && (vt !== lastVideoTime || vt >= dur - 0.05)) {
          lastVideoTime = vt;
          sec = Math.min(TOTAL_SEC, (vt / dur) * TOTAL_SEC);
          start = now - sec * 1000;
        }
      }

      setElapsed(sec);

      // Update live speaking pulse indicator matching active voice windows
      const isVoiceActive =
        voiceRef.current &&
        ((sec >= 0.02 && sec <= 2.9) ||
          (sec >= REHEARSAL_TIMING.turnCueSec && sec <= 8.1) ||
          (sec >= REHEARSAL_TIMING.doneCueSec && sec <= TOTAL_SEC));
      setSpeaking(isVoiceActive);

      if (sec >= 0) {
        triggerOnce('start', () => {
          if (voiceRef.current) {
            void cuePlayer.speak('face_front', lang, true);
          }
        });
      }
      if (sec >= REHEARSAL_TIMING.frontCountdownStartSec) {
        triggerOnce('f3', () => {
          if (voiceRef.current) cuePlayer.playChime('tick');
        });
      }
      if (sec >= REHEARSAL_TIMING.frontCountdownStartSec + 1.0) {
        triggerOnce('f2', () => {
          if (voiceRef.current) cuePlayer.playChime('tick');
        });
      }
      if (sec >= REHEARSAL_TIMING.frontCountdownStartSec + 2.0) {
        triggerOnce('f1', () => {
          if (voiceRef.current) cuePlayer.playChime('tick');
        });
      }
      if (sec >= REHEARSAL_TIMING.frontShutterSec) {
        triggerOnce('front_shutter', () => {
          flashShutter();
          if (voiceRef.current) cuePlayer.playChime('shutter');
        });
      }
      if (sec >= REHEARSAL_TIMING.turnCueSec) {
        triggerOnce('turn', () => {
          if (voiceRef.current) {
            cuePlayer.playChime('turn');
            void cuePlayer.speak('turn_side', lang, true);
          }
        });
      }
      if (sec >= REHEARSAL_TIMING.sideCountdownStartSec) {
        triggerOnce('s3', () => {
          if (voiceRef.current) cuePlayer.playChime('tick');
        });
      }
      if (sec >= REHEARSAL_TIMING.sideCountdownStartSec + 1.0) {
        triggerOnce('s2', () => {
          if (voiceRef.current) cuePlayer.playChime('tick');
        });
      }
      if (sec >= REHEARSAL_TIMING.sideCountdownStartSec + 2.0) {
        triggerOnce('s1', () => {
          if (voiceRef.current) cuePlayer.playChime('tick');
        });
      }
      if (sec >= REHEARSAL_TIMING.sideShutterSec) {
        triggerOnce('side_shutter', () => {
          flashShutter();
          if (voiceRef.current) cuePlayer.playChime('shutter');
        });
      }
      if (sec >= REHEARSAL_TIMING.doneCueSec) {
        triggerOnce('done', () => {
          if (voiceRef.current) {
            cuePlayer.playChime('done');
            void cuePlayer.speak('all_done', lang, true);
          }
        });
      }

      if (sec < TOTAL_SEC) raf = requestAnimationFrame(tick);
      else setRunning(false);
    };

    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, playSession, lang, activeVideoUrl]);

  const phase = getPhase(elapsed);
  const turnDeg = Math.round(Math.min(90, Math.max(0, (Math.abs(getRotationRad(elapsed)) * 180) / Math.PI)));

  const countdownNum =
    running &&
    elapsed >= REHEARSAL_TIMING.frontCountdownStartSec &&
    elapsed < REHEARSAL_TIMING.frontShutterSec
      ? Math.ceil(REHEARSAL_TIMING.frontShutterSec - elapsed)
      : running &&
          elapsed >= REHEARSAL_TIMING.sideCountdownStartSec &&
          elapsed < REHEARSAL_TIMING.sideShutterSec
        ? Math.ceil(REHEARSAL_TIMING.sideShutterSec - elapsed)
        : null;

  const phaseBadge: Record<RehearsalPhase, { 'zh-TW': string; en: string }> = {
    front: { 'zh-TW': '1 / 3 · 正面站姿', en: '1 / 3 · Front pose' },
    turn: { 'zh-TW': '2 / 3 · 原地轉 90°', en: '2 / 3 · Turn 90°' },
    side: { 'zh-TW': '3 / 3 · 側面站姿', en: '3 / 3 · Side pose' },
    done: { 'zh-TW': '演練完成', en: 'Rehearsal complete' },
  };

  const quote = (s: string) => (lang === 'zh-TW' ? `「${s}」` : `“${s}”`);
  const subtitle: Record<RehearsalPhase, string> = {
    front: quote(VOICE_GUIDANCE.face_front[lang]),
    turn: quote(VOICE_GUIDANCE.turn_side[lang]),
    side: quote(VOICE_GUIDANCE.side_pose[lang]),
    done: quote(VOICE_GUIDANCE.all_done[lang]),
  };

  const handlePlay = () => {
    cuePlayer.setMuted(!voiceRef.current);
    if (voiceRef.current) {
      cuePlayer.unlock(lang, REHEARSAL_CUES);
    }
    cuePlayer.stopSpeech();
    if (flashTimerRef.current !== null) {
      window.clearTimeout(flashTimerRef.current);
      flashTimerRef.current = null;
    }
    setShutterFlash(false);
    firedRef.current.clear();
    if (videoRef.current) {
      try {
        videoRef.current.currentTime = 0;
      } catch {
        // ignore
      }
    }
    setElapsed(0);
    setRunning(true);
    setPlaySession((n) => n + 1);
  };

  const jumpToPhase = (targetSec: number, cue: 'face_front' | 'turn_side' | 'side_pose') => {
    setRunning(false);
    cuePlayer.stopSpeech();
    firedRef.current.clear();
    setShutterFlash(false);
    setElapsed(targetSec);
    cuePlayer.setMuted(!voiceEnabled);
    if (voiceEnabled) {
      cuePlayer.unlock(lang, [cue]);
      cuePlayer.playChime(cue === 'turn_side' ? 'turn' : 'tick');
      void cuePlayer.speak(cue, lang, true);
    }
  };

  const showReplayLabel = running || elapsed >= TOTAL_SEC - 0.05;

  return (
    <div
      className="rounded-2xl border overflow-hidden"
      style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}
    >
      {/* 3D Studio Rehearsal Stage (or optional silent MUSE video drop-in) */}
      <div className="relative h-64 sm:h-72 stage-surface overflow-hidden select-none">
        {/* Background Layer (z-0): Framing brackets + floor turntable ring behind mannequin */}
        {!activeVideoUrl && (
          <svg
            viewBox="0 0 360 280"
            className="absolute inset-0 z-0 w-full h-full pointer-events-none"
            aria-hidden="true"
          >
            {/* Subtle framing corner brackets */}
            <g stroke="var(--border-strong)" strokeWidth="1.5" fill="none" strokeLinecap="round" opacity="0.65">
              <path d="M26 44V26H44" />
              <path d="M316 26H334V44" />
              <path d="M26 220V238H44" />
              <path d="M334 220V238H316" />
            </g>

            {/* Perspective turntable ring around mannequin's feet */}
            <g transform="translate(180, 232)">
              <ellipse
                cx="0"
                cy="0"
                rx="82"
                ry="19"
                fill="none"
                stroke="var(--border-strong)"
                strokeWidth="1.2"
                strokeDasharray="4 4"
                opacity="0.7"
              />
              {/* Highlighted 90-degree turn arc (front to right profile) */}
              <path
                d="M 0 19 A 82 19 0 0 0 82 0"
                fill="none"
                stroke="var(--accent-tape)"
                strokeWidth={phase === 'turn' ? '2.8' : '1.6'}
                opacity={phase === 'turn' ? '0.95' : '0.45'}
                strokeLinecap="round"
              />
              <circle cx="0" cy="19" r="3" fill="var(--accent-tape)" opacity="0.8" />
              <circle
                cx="82"
                cy="0"
                r="3"
                fill="var(--accent-tape)"
                opacity={phase === 'side' || phase === 'done' ? '1' : '0.45'}
              />
            </g>

            {/* Subtle vertical plumb alignment line behind mannequin in side view */}
            {phase === 'side' && (
              <line
                x1="180"
                y1="38"
                x2="180"
                y2="232"
                stroke="var(--accent-ruler)"
                strokeWidth="1.2"
                strokeDasharray="4 5"
                opacity="0.5"
              />
            )}
          </svg>
        )}

        {/* Middle Layer (z-10): Optional silent video OR real-time 3D mannequin */}
        {activeVideoUrl ? (
          <video
            ref={videoRef}
            src={activeVideoUrl}
            muted
            playsInline
            preload="auto"
            onLoadedMetadata={(e) => {
              const v = e.currentTarget;
              if (!running && v.currentTime < 0.05) v.currentTime = 0.05;
            }}
            onError={() => setVideoFailed(true)}
            className="relative z-10 w-full h-full object-cover object-center pointer-events-none"
            style={theme === 'dark' ? { filter: 'brightness(0.92) contrast(1.03)' } : undefined}
          />
        ) : (
          demoModel && (
            <canvas
              ref={canvasRef}
              className="relative z-10 w-full h-full block pointer-events-none"
              aria-hidden="true"
            />
          )
        )}

        {/* Foreground Layer (z-20): Crisp posture guides, 90° turn arrow & gaze cue above mannequin */}
        {!activeVideoUrl && (
          <svg
            viewBox="0 0 360 280"
            className="absolute inset-0 z-20 w-full h-full pointer-events-none"
            aria-hidden="true"
          >
            {phase === 'front' && (
              <g stroke="var(--accent-tape)" fill="none" strokeWidth="1.6" strokeLinecap="round" opacity="0.9">
                {/* Left & right arm-clearance gaps (arms separated from torso, not a body angle) */}
                <path d="M148 156 L128 150" strokeDasharray="3 3" />
                <polygon points="122,148 131,146 129,154" fill="var(--accent-tape)" stroke="none" />
                <path d="M212 156 L232 150" strokeDasharray="3 3" />
                <polygon points="238,148 229,146 231,154" fill="var(--accent-tape)" stroke="none" />
                <text
                  x="244"
                  y="152"
                  textAnchor="start"
                  fontSize="11"
                  fontWeight="600"
                  fill="var(--accent-tape)"
                  stroke="none"
                >
                  {lang === 'zh-TW' ? '手臂微張離身' : 'Arms slightly out'}
                </text>
              </g>
            )}

            {phase === 'turn' && (
              <g>
                <path
                  d="M126 138 C144 154, 214 154, 236 134"
                  fill="none"
                  stroke="var(--accent-tape)"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                />
                <polygon points="242,129 229,131 236,141" fill="var(--accent-tape)" />
                <rect
                  x="156"
                  y="151"
                  width="48"
                  height="21"
                  rx="10.5"
                  fill="var(--pill-bg)"
                  stroke="var(--border-hairline)"
                />
                <text
                  x="180"
                  y="165.5"
                  textAnchor="middle"
                  fontSize="11"
                  fontWeight="700"
                  fill="var(--accent-tape)"
                  className="tnum"
                >
                  {turnDeg}°
                </text>
              </g>
            )}

            {phase === 'side' && (
              <g stroke="var(--accent-ruler)" fill="none" strokeLinecap="round">
                <path d="M198 58 H240" strokeWidth="2" />
                <polygon points="246,58 237,53 237,63" fill="var(--accent-ruler)" stroke="none" />
                <text x="251" y="62" fontSize="11" fontWeight="600" fill="var(--accent-ruler)" stroke="none">
                  {lang === 'zh-TW' ? '平視前方' : 'Look ahead'}
                </text>
              </g>
            )}
          </svg>
        )}

        {/* Top-left Phase Pill */}
        <div className="absolute top-3 left-3 z-20 glass-surface rounded-full px-2.5 py-1 text-[11px] font-semibold flex items-center gap-1.5">
          {phase === 'done' ? (
            <Check className="w-3.5 h-3.5" style={{ color: 'var(--status-ok)' }} />
          ) : (
            <span className="w-2 h-2 rounded-full" style={{ background: 'var(--accent-tape)' }} />
          )}
          <span style={{ color: 'var(--ink-primary)' }}>{phaseBadge[phase][lang]}</span>
        </div>

        {/* Top-right Live Countdown Ring or Distance Chip */}
        <div className="absolute top-3 right-3 z-20">
          {countdownNum !== null ? (
            <div
              className="w-10 h-10 rounded-full flex items-center justify-center text-base font-bold tnum shadow-md"
              style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
            >
              {countdownNum}
            </div>
          ) : (
            <div
              className="glass-surface rounded-full px-2.5 py-1 text-[11px] font-medium tnum"
              style={{ color: 'var(--ink-secondary)' }}
            >
              3–4 m · {turnDeg}°
            </div>
          )}
        </div>

        {/* Shutter Flash Effect: instant peak on capture, short fade-out before turn begins */}
        <div
          data-testid="rehearsal-shutter-flash"
          data-active={shutterFlash ? 'true' : 'false'}
          className="pointer-events-none absolute inset-0 z-30"
          style={{
            background: theme === 'dark' ? 'rgba(255,255,255,0.55)' : 'rgba(255,255,255,0.85)',
            opacity: shutterFlash ? 1 : 0,
            transition: shutterFlash ? 'none' : 'opacity 110ms ease-out',
          }}
        />
      </div>

      {/* Dedicated Live Voice Subtitle Strip below stage (never overlaps feet or truncates at 390pt) */}
      <div
        className="px-3.5 py-2 border-t flex items-center gap-2.5 min-h-[44px]"
        style={{ background: 'var(--bg-stage)', borderColor: 'var(--border-hairline)' }}
      >
        {/* 5-bar subtle voice equalizer */}
        <div className="flex items-center gap-[2px] h-3.5 shrink-0" aria-hidden="true">
          {[0.45, 0.9, 0.65, 1.0, 0.55].map((scale, i) => (
            <span
              key={i}
              className="w-[2.5px] rounded-full transition-all duration-150"
              style={{
                height: speaking ? `${Math.round(scale * 13)}px` : '4px',
                background: speaking ? 'var(--accent-tape)' : 'var(--ink-tertiary)',
                opacity: speaking ? 0.95 : 0.45,
                animation: speaking ? `pulse ${0.55 + i * 0.11}s ease-in-out infinite alternate` : 'none',
              }}
            />
          ))}
        </div>
        <span className="text-xs font-medium leading-snug" style={{ color: 'var(--ink-primary)' }}>
          {running || elapsed > 0
            ? subtitle[phase]
            : lang === 'zh-TW'
              ? '按下方播放轉身示範與台灣腔自然語音'
              : 'Play the turn demo with natural offline voice'}
        </span>
      </div>

      {/* Interactive 3-Phase Progress Track + Clean Controls */}
      <div className="p-3.5 space-y-3 border-t" style={{ borderColor: 'var(--border-hairline)' }}>
        {/* Clickable 3-step phase pills */}
        <div className="grid grid-cols-3 gap-1.5 text-[11px]">
          {(
            [
              {
                key: 'front',
                sec: 0.5,
                cue: 'face_front',
                label: lang === 'zh-TW' ? '1. 正面・手微張' : '1. Front · Arms out',
              },
              {
                key: 'turn',
                sec: 4.8,
                cue: 'turn_side',
                label: lang === 'zh-TW' ? '2. 原地轉 90°' : '2. Turn 90°',
              },
              {
                key: 'side',
                sec: 8.0,
                cue: 'side_pose',
                label: lang === 'zh-TW' ? '3. 側面・雙腳對齊' : '3. Side · Feet aligned',
              },
            ] as const
          ).map((item) => {
            const active = phase === item.key || (item.key === 'side' && phase === 'done');
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => jumpToPhase(item.sec, item.cue)}
                className="py-1.5 px-2 rounded-lg font-medium text-center transition cursor-pointer"
                style={{
                  background: active ? 'var(--accent-tape-soft)' : 'var(--bg-stage)',
                  color: active ? 'var(--accent-tape)' : 'var(--ink-secondary)',
                }}
              >
                {item.label}
              </button>
            );
          })}
        </div>

        {/* Continuous progress hairline */}
        <div className="h-1 w-full rounded-full overflow-hidden" style={{ background: 'var(--surface-muted)' }}>
          <div
            className="h-full transition-[width] duration-75"
            style={{ width: `${(elapsed / TOTAL_SEC) * 100}%`, background: 'var(--accent-tape)' }}
          />
        </div>

        {/* Play / Replay + Voice toggle */}
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={handlePlay}
            className="h-9 px-3.5 rounded-xl border text-xs font-semibold flex items-center gap-1.5 transition hover:opacity-80 cursor-pointer"
            style={{
              background: 'var(--bg-stage)',
              borderColor: 'var(--border-hairline)',
              color: 'var(--ink-primary)',
            }}
          >
            {showReplayLabel ? (
              <RotateCcw className="w-3.5 h-3.5" style={{ color: 'var(--accent-tape)' }} />
            ) : (
              <Play className="w-3.5 h-3.5" style={{ color: 'var(--accent-tape)' }} />
            )}
            <span>
              {showReplayLabel
                ? lang === 'zh-TW'
                  ? '重播 12 秒示範'
                  : 'Replay 12s demo'
                : lang === 'zh-TW'
                  ? '播放語音與示範'
                  : 'Play voice demo'}
            </span>
          </button>

          <button
            type="button"
            onClick={() => {
              const next = !voiceEnabled;
              cuePlayer.setMuted(!next);
              if (next) cuePlayer.unlock(lang, REHEARSAL_CUES);
              onToggleVoice();
            }}
            className="h-9 px-3 rounded-xl border text-xs font-medium flex items-center gap-1.5 transition cursor-pointer"
            style={{
              borderColor: voiceEnabled ? 'transparent' : 'var(--border-hairline)',
              background: voiceEnabled ? 'var(--accent-tape-soft)' : 'transparent',
              color: voiceEnabled ? 'var(--accent-tape)' : 'var(--ink-secondary)',
            }}
          >
            {voiceEnabled ? <Volume2 className="w-3.5 h-3.5" /> : <VolumeX className="w-3.5 h-3.5" />}
            <span>{lang === 'zh-TW' ? (voiceEnabled ? '語音開啟' : '已靜音') : voiceEnabled ? 'Voice on' : 'Muted'}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
