import { useEffect, useRef, useState } from 'react';
import { Camera, RefreshCw, Volume2, VolumeX, X } from 'lucide-react';
import { VOICE_GUIDANCE } from '../data/i18n';
import type { Lang } from '../data/measurements';
import { CAMERA_AUDIO_CUES, cuePlayer } from '../engine/audio';
import { captureToCanvas } from '../engine/client';
import type { AudioCueKey, ViewSlot } from '../engine/types';

export interface CameraModalProps {
  open: boolean;
  mode: ViewSlot | 'pair';
  lang: Lang;
  voiceEnabled: boolean;
  onClose: () => void;
  onCaptureSingle: (view: ViewSlot, canvas: HTMLCanvasElement) => void;
  onCapturePair: (front: HTMLCanvasElement, side: HTMLCanvasElement) => void;
  onFallbackAlbum: (view: ViewSlot) => void;
}

export function CameraModal({
  open,
  mode,
  lang,
  voiceEnabled,
  onClose,
  onCaptureSingle,
  onCapturePair,
  onFallbackAlbum,
}: CameraModalProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<number | null>(null);
  const turnTimeoutRef = useRef<number | null>(null);
  const frontShotRef = useRef<HTMLCanvasElement | null>(null);
  const sequenceIdRef = useRef(0);
  const soundOnRef = useRef(voiceEnabled);
  const completedWithVoiceRef = useRef(false);
  const sideTurnPromptedRef = useRef(false);

  const [facing, setFacing] = useState<'environment' | 'user'>('user');
  const [soundOn, setSoundOn] = useState(voiceEnabled);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [switchingCamera, setSwitchingCamera] = useState(false);
  const [cameraReady, setCameraReady] = useState(false);
  const [countdown, setCountdown] = useState<number | null>(null);
  const [activeSlot, setActiveSlot] = useState<ViewSlot>(mode === 'side' ? 'side' : 'front');
  const [hasFrontShot, setHasFrontShot] = useState(false);
  const [statusText, setStatusText] = useState<string>('');

  const clearTimers = () => {
    sequenceIdRef.current += 1;
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (turnTimeoutRef.current !== null) {
      window.clearTimeout(turnTimeoutRef.current);
      turnTimeoutRef.current = null;
    }
  };

  const stopStream = () => {
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) track.stop();
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setCameraReady(false);
  };

  const handleClose = () => {
    completedWithVoiceRef.current = false;
    clearTimers();
    cuePlayer.stopSpeech();
    onClose();
  };

  // Effect 1: Session lifecycle (open / close / mode change).
  // Intentionally independent of `facing` so flipping cameras never resets captured stage/photos.
  // Speech cleanup happens ONLY in the open=true effect cleanup (preserving `all_done` on pair completion)
  // and explicit cancel/close handlers, never in the `if (!open)` reset pass.
  useEffect(() => {
    if (!open) {
      clearTimers();
      stopStream();
      frontShotRef.current = null;
      sideTurnPromptedRef.current = false;
      setHasFrontShot(false);
      setCountdown(null);
      setStatusText('');
      setCameraError(null);
      setSwitchingCamera(false);
      return;
    }

    const initialSlot: ViewSlot = mode === 'side' ? 'side' : 'front';
    completedWithVoiceRef.current = false;
    sideTurnPromptedRef.current = false;
    frontShotRef.current = null;
    setHasFrontShot(false);
    setActiveSlot(initialSlot);
    setSoundOn(voiceEnabled);
    soundOnRef.current = voiceEnabled;
    cuePlayer.setMuted(!voiceEnabled);
    setCountdown(null);
    setStatusText('');
    setCameraError(null);

    const onHide = () => {
      if (document.hidden) {
        completedWithVoiceRef.current = false;
        clearTimers();
        cuePlayer.stopSpeech();
        onClose();
      }
    };
    document.addEventListener('visibilitychange', onHide);
    return () => {
      document.removeEventListener('visibilitychange', onHide);
      clearTimers();
      if (!completedWithVoiceRef.current) {
        cuePlayer.stopSpeech();
      }
      cuePlayer.setMuted(false);
      completedWithVoiceRef.current = false;
      sideTurnPromptedRef.current = false;
      stopStream();
      frontShotRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, mode]);

  // Effect 2: Camera stream lifecycle (open / facing change only).
  useEffect(() => {
    if (!open) return;
    let alive = true;

    const startStream = async () => {
      setSwitchingCamera(true);
      setCameraReady(false);
      setCameraError(null);
      stopStream();

      if (!navigator.mediaDevices?.getUserMedia) {
        if (alive) {
          setCameraError(
            lang === 'zh-TW' ? '此瀏覽器未提供相機存取。' : 'Camera API is not available in this browser.',
          );
          setSwitchingCamera(false);
        }
        return;
      }

      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: facing }, width: { ideal: 1920 }, height: { ideal: 1080 } },
          audio: false,
        });
        if (!alive) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play().catch(() => {});
        }
        if (!alive) {
          stream.getTracks().forEach((t) => t.stop());
          if (streamRef.current === stream) streamRef.current = null;
          return;
        }
        setCameraReady(true);
        setSwitchingCamera(false);
      } catch {
        if (alive) {
          setCameraError(
            lang === 'zh-TW'
              ? '無法開啟相機，請檢查權限或改從相簿選圖。'
              : 'Could not open camera. Check permission or choose from album.',
          );
          setCameraReady(false);
          setSwitchingCamera(false);
        }
      }
    };

    void startStream();

    return () => {
      alive = false;
      stopStream();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, facing]);

  if (!open) return null;

  const canShoot = Boolean(cameraReady && !switchingCamera && !cameraError && streamRef.current);

  const cancelCountdown = () => {
    clearTimers();
    cuePlayer.stopSpeech();
    setCountdown(null);
    if (mode === 'pair' && frontShotRef.current) {
      setActiveSlot('side');
      setStatusText(
        lang === 'zh-TW' ? '已取消倒數，正面照已保留' : 'Countdown cancelled — front photo kept',
      );
    } else {
      setStatusText('');
    }
  };

  const toggleSound = () => {
    const next = !soundOnRef.current;
    soundOnRef.current = next;
    setSoundOn(next);
    cuePlayer.setMuted(!next);
    if (next) {
      cuePlayer.unlock(lang, CAMERA_AUDIO_CUES);
      if (countdown !== null && !cuePlayer.isSpeaking()) {
        cuePlayer.playChime('tick');
      }
    }
  };

  const switchFacing = () => {
    if (countdown !== null || switchingCamera) return;
    setFacing((f) => (f === 'user' ? 'environment' : 'user'));
  };

  const startTimedSequence = () => {
    if (!videoRef.current || !canShoot || countdown !== null) return;

    if (soundOnRef.current) {
      cuePlayer.unlock(lang, CAMERA_AUDIO_CUES);
    }

    const isPair = mode === 'pair';
    const hasFront = Boolean(isPair && frontShotRef.current);
    const initialSlot: ViewSlot = isPair ? (hasFront ? 'side' : 'front') : mode;
    const initialSeconds = isPair ? (initialSlot === 'front' ? 10 : 8) : 5;

    clearTimers();
    const seqId = sequenceIdRef.current;

    const runStep = (slot: ViewSlot, seconds: number, delayTurnCueMs = 0) => {
      if (sequenceIdRef.current !== seqId) return;
      let left = seconds;
      setActiveSlot(slot);
      setCountdown(left);

      // Avoid repeating "turn 90°" for single-shot side captures or after turn_side already played.
      const shouldPromptTurn = slot === 'side' && isPair && !sideTurnPromptedRef.current;
      setStatusText(
        slot === 'front'
          ? VOICE_GUIDANCE.face_front[lang]
          : shouldPromptTurn
            ? VOICE_GUIDANCE.turn_side[lang]
            : VOICE_GUIDANCE.side_pose[lang],
      );

      if (soundOnRef.current) {
        if (shouldPromptTurn && delayTurnCueMs > 0) {
          turnTimeoutRef.current = window.setTimeout(() => {
            turnTimeoutRef.current = null;
            if (sequenceIdRef.current !== seqId || !soundOnRef.current) return;
            sideTurnPromptedRef.current = true;
            cuePlayer.playChime('turn');
            void cuePlayer.speak('turn_side', lang, true);
          }, delayTurnCueMs);
        } else if (slot === 'front') {
          cuePlayer.playChime('tick');
          void cuePlayer.speak('face_front', lang, true);
        } else if (shouldPromptTurn) {
          sideTurnPromptedRef.current = true;
          cuePlayer.playChime('turn');
          void cuePlayer.speak('turn_side', lang, true);
        } else {
          // Turn prompt already started (or single-shot side): do not call speak/stopSpeech so any
          // in-progress turn_side finishes cleanly; soft tick + posture caption + 3-2-1 remain.
          cuePlayer.playChime('tick');
        }
      }

      timerRef.current = window.setInterval(() => {
        if (sequenceIdRef.current !== seqId) return;
        left -= 1;
        if (left > 0) {
          setCountdown(left);
          if (left <= 3 && soundOnRef.current) {
            cuePlayer.playChime('tick');
            const countCue: AudioCueKey =
              left === 3 ? 'count_3' : left === 2 ? 'count_2' : 'count_1';
            if (left < 3 || seconds >= 8 || !cuePlayer.isSpeaking()) {
              void cuePlayer.speak(countCue, lang, true);
            }
          }
          return;
        }

        if (timerRef.current !== null) {
          window.clearInterval(timerRef.current);
          timerRef.current = null;
        }
        if (sequenceIdRef.current !== seqId || !videoRef.current || !streamRef.current) return;

        let shot: HTMLCanvasElement;
        try {
          shot = captureToCanvas(videoRef.current);
        } catch {
          setCountdown(null);
          return;
        }

        if (soundOnRef.current) cuePlayer.playChime('shutter');

        if (isPair && slot === 'front') {
          frontShotRef.current = shot;
          setHasFrontShot(true);
          runStep('side', 8, 180);
        } else if (isPair && slot === 'side' && frontShotRef.current) {
          const front = frontShotRef.current;
          setCountdown(null);
          if (soundOnRef.current) {
            completedWithVoiceRef.current = true;
            cuePlayer.playChime('done');
            void cuePlayer.speak('all_done', lang, true);
          }
          onCapturePair(front, shot);
          onClose();
        } else {
          setCountdown(null);
          onCaptureSingle(slot, shot);
          onClose();
        }
      }, 1000);
    };

    runStep(initialSlot, initialSeconds);
  };

  const captureNow = () => {
    if (!videoRef.current || !canShoot || countdown !== null) return;

    if (soundOnRef.current) {
      cuePlayer.unlock(lang, CAMERA_AUDIO_CUES);
    }

    let shot: HTMLCanvasElement;
    try {
      shot = captureToCanvas(videoRef.current);
    } catch {
      return;
    }

    if (soundOnRef.current) cuePlayer.playChime('shutter');

    if (mode === 'pair' && !frontShotRef.current) {
      frontShotRef.current = shot;
      setHasFrontShot(true);
      setActiveSlot('side');
      setStatusText(VOICE_GUIDANCE.turn_side[lang]);

      clearTimers();
      const seqId = sequenceIdRef.current;
      if (soundOnRef.current) {
        turnTimeoutRef.current = window.setTimeout(() => {
          turnTimeoutRef.current = null;
          if (sequenceIdRef.current !== seqId || !soundOnRef.current) return;
          sideTurnPromptedRef.current = true;
          cuePlayer.playChime('turn');
          void cuePlayer.speak('turn_side', lang, true);
        }, 180);
      }
    } else if (mode === 'pair' && frontShotRef.current) {
      const front = frontShotRef.current;
      clearTimers();
      if (soundOnRef.current) {
        completedWithVoiceRef.current = true;
        cuePlayer.playChime('done');
        void cuePlayer.speak('all_done', lang, true);
      }
      onCapturePair(front, shot);
      onClose();
    } else {
      onCaptureSingle(mode === 'pair' ? 'front' : mode, shot);
      onClose();
    }
  };

  const timedButtonLabel =
    mode === 'pair'
      ? hasFrontShot
        ? lang === 'zh-TW'
          ? '開始側面倒數（8s）'
          : 'Start side timer (8s)'
        : lang === 'zh-TW'
          ? '開始倒數連拍（10s + 8s）'
          : 'Start timed pair (10s + 8s)'
      : lang === 'zh-TW'
        ? '5 秒倒數拍攝'
        : '5s self-timer';

  return (
    <div
      className="fixed inset-0 z-50 flex flex-col"
      style={{ background: '#141311', color: '#F2F0EC' }}
      role="dialog"
      aria-modal="true"
    >
      {/* Top darkroom bar */}
      <div
        className="shrink-0 px-4 border-b border-white/10"
        style={{ paddingTop: 'env(safe-area-inset-top, 0px)' }}
      >
        <div className="h-14 flex items-center justify-between gap-2">
          <div className="text-xs font-semibold truncate">
            {mode === 'pair'
              ? hasFrontShot
                ? lang === 'zh-TW'
                  ? '正側面連拍 · 2/2 側面（正面已拍）'
                  : 'Dual Capture · 2/2 Side (Front saved)'
                : lang === 'zh-TW'
                  ? `正側面連拍 · ${activeSlot === 'front' ? '1/2 正面' : '2/2 側面'}`
                  : `Dual Capture · ${activeSlot === 'front' ? '1/2 Front' : '2/2 Side'}`
              : activeSlot === 'front'
                ? lang === 'zh-TW'
                  ? '拍攝正面照'
                  : 'Front photo'
                : lang === 'zh-TW'
                  ? '拍攝側面照'
                  : 'Side photo'}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={toggleSound}
              className="w-9 h-9 rounded-full bg-white/10 flex items-center justify-center cursor-pointer"
              aria-label="Toggle voice"
            >
              {soundOn ? (
                <Volume2 className="w-4 h-4 text-[#E5A035]" />
              ) : (
                <VolumeX className="w-4 h-4 text-white/60" />
              )}
            </button>
            <button
              type="button"
              disabled={countdown !== null || switchingCamera}
              onClick={switchFacing}
              className="w-9 h-9 rounded-full bg-white/10 flex items-center justify-center cursor-pointer disabled:opacity-35 disabled:cursor-not-allowed"
              aria-label="Switch camera"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={handleClose}
              className="w-9 h-9 rounded-full bg-white/10 flex items-center justify-center cursor-pointer"
              aria-label="Close camera"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>

      {/* Viewfinder */}
      <div className="relative flex-1 min-h-0 flex items-center justify-center overflow-hidden">
        {cameraError ? (
          <div className="max-w-xs text-center space-y-4 px-6">
            <p className="text-sm text-white/80 leading-relaxed">{cameraError}</p>
            <button
              type="button"
              onClick={() => {
                const slot = mode === 'side' ? 'side' : 'front';
                handleClose();
                onFallbackAlbum(slot);
              }}
              className="h-10 px-4 rounded-xl text-xs font-semibold cursor-pointer"
              style={{ background: '#E5A035', color: '#141311' }}
            >
              {lang === 'zh-TW' ? '改從相簿選圖' : 'Choose from album'}
            </button>
          </div>
        ) : (
          <>
            <video
              key={facing}
              ref={videoRef}
              autoPlay
              playsInline
              muted
              className="absolute inset-0 w-full h-full object-contain"
              style={{ transform: facing === 'user' ? 'scaleX(-1) translateZ(0)' : 'translateZ(0)' }}
            />
            {/* Clean framing brackets */}
            <div className="pointer-events-none absolute inset-6 sm:inset-10 border border-white/20 rounded-2xl">
              <div className="absolute left-1/2 top-4 bottom-4 border-l border-dashed border-white/25" />
            </div>

            {countdown !== null && (
              <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center bg-black/25 px-4">
                <div className="text-7xl font-semibold tnum text-white drop-shadow-lg">{countdown}</div>
                {statusText && (
                  <div className="mt-3 px-4 py-1.5 rounded-full bg-black/65 text-xs font-medium text-white text-center">
                    {statusText}
                  </div>
                )}
              </div>
            )}

            {countdown === null && statusText && (
              <div className="pointer-events-none absolute bottom-4 left-4 right-4 flex justify-center">
                <div className="px-4 py-1.5 rounded-full bg-black/70 text-xs font-medium text-white text-center">
                  {statusText}
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* Bottom Shutter Bar */}
      {!cameraError && (
        <div
          className="shrink-0 p-4 border-t border-white/10 flex items-center justify-center gap-3"
          style={{ paddingBottom: 'calc(env(safe-area-inset-bottom, 0px) + 24px)' }}
        >
          {countdown !== null ? (
            <button
              type="button"
              onClick={cancelCountdown}
              className="h-11 px-6 rounded-full bg-white/15 text-xs font-semibold text-white cursor-pointer"
            >
              {lang === 'zh-TW' ? '取消倒數' : 'Cancel countdown'}
            </button>
          ) : (
            <>
              <button
                type="button"
                disabled={!canShoot}
                onClick={startTimedSequence}
                className="h-11 px-5 rounded-full text-xs font-semibold flex items-center gap-2 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                style={{ background: '#E5A035', color: '#141311' }}
              >
                <Camera className="w-4 h-4" />
                <span>{timedButtonLabel}</span>
              </button>
              <button
                type="button"
                disabled={!canShoot}
                onClick={captureNow}
                className="h-11 px-4 rounded-full bg-white/12 text-xs font-medium text-white cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {lang === 'zh-TW' ? '立即拍照' : 'Take photo now'}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
