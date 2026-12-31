import { useEffect, useRef, useState } from 'react';
import { Camera, RefreshCw, Volume2, VolumeX, X } from 'lucide-react';
import type { Lang } from '../data/measurements';
import { cuePlayer } from '../engine/audio';
import { captureToCanvas } from '../engine/client';
import type { ViewSlot } from '../engine/types';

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
  const frontShotRef = useRef<HTMLCanvasElement | null>(null);

  const [facing, setFacing] = useState<'environment' | 'user'>('user');
  const [soundOn, setSoundOn] = useState(voiceEnabled);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [countdown, setCountdown] = useState<number | null>(null);
  const [activeSlot, setActiveSlot] = useState<ViewSlot>(mode === 'side' ? 'side' : 'front');
  const [statusText, setStatusText] = useState<string>('');

  const stopAll = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    cuePlayer.stopSpeech();
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) track.stop();
      streamRef.current = null;
    }
  };

  useEffect(() => {
    if (!open) {
      stopAll();
      setCountdown(null);
      setCameraError(null);
      frontShotRef.current = null;
      return;
    }
    setActiveSlot(mode === 'side' ? 'side' : 'front');
    setSoundOn(voiceEnabled);
    let alive = true;

    const startStream = async () => {
      setCameraError(null);
      if (!navigator.mediaDevices?.getUserMedia) {
        setCameraError(lang === 'zh-TW' ? '此瀏覽器未提供相機存取。' : 'Camera API is not available in this browser.');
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
      } catch {
        if (alive) {
          setCameraError(
            lang === 'zh-TW'
              ? '無法開啟相機，請檢查權限或改從相簿選圖。'
              : 'Could not open camera. Check permission or choose from album.',
          );
        }
      }
    };

    void startStream();

    const onHide = () => {
      if (document.hidden) onClose();
    };
    document.addEventListener('visibilitychange', onHide);
    return () => {
      alive = false;
      document.removeEventListener('visibilitychange', onHide);
      stopAll();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, facing, mode]);

  if (!open) return null;

  const startTimedSequence = () => {
    if (!videoRef.current || countdown !== null) return;
    frontShotRef.current = null;
    const isPair = mode === 'pair';
    const initialSlot: ViewSlot = isPair ? 'front' : mode;
    setActiveSlot(initialSlot);

    const runStep = (slot: ViewSlot, seconds: number) => {
      let left = seconds;
      setActiveSlot(slot);
      setCountdown(left);
      setStatusText(
        slot === 'front'
          ? lang === 'zh-TW'
            ? '請面向鏡頭，雙手微張站穩'
            : 'Face camera, arms slightly out'
          : lang === 'zh-TW'
            ? '原地轉 90°，雙手放鬆看前方'
            : 'Turn 90° in place, arms relaxed',
      );
      if (soundOn) {
        cuePlayer.playChime(slot === 'side' ? 'turn' : 'tick');
        void cuePlayer.speak(slot === 'front' ? 'face_front' : 'turn_side', lang, true);
      }

      timerRef.current = window.setInterval(() => {
        left -= 1;
        if (left > 0) {
          setCountdown(left);
          if (left <= 3 && soundOn) {
            cuePlayer.playChime('tick');
            if (left === 3) void cuePlayer.speak('countdown', lang, true);
          }
          return;
        }
        if (timerRef.current !== null) {
          window.clearInterval(timerRef.current);
          timerRef.current = null;
        }
        if (!videoRef.current) return;
        const shot = captureToCanvas(videoRef.current);
        if (soundOn) cuePlayer.playChime('shutter');

        if (isPair && slot === 'front') {
          frontShotRef.current = shot;
          runStep('side', 8);
        } else if (isPair && slot === 'side' && frontShotRef.current) {
          setCountdown(null);
          if (soundOn) {
            cuePlayer.playChime('done');
            void cuePlayer.speak('all_done', lang, true);
          }
          onCapturePair(frontShotRef.current, shot);
          onClose();
        } else {
          setCountdown(null);
          onCaptureSingle(slot, shot);
          onClose();
        }
      }, 1000);
    };

    runStep(initialSlot, isPair ? 10 : 5);
  };

  const captureNow = () => {
    if (!videoRef.current) return;
    const shot = captureToCanvas(videoRef.current);
    if (soundOn) cuePlayer.playChime('shutter');
    if (mode === 'pair' && !frontShotRef.current) {
      frontShotRef.current = shot;
      setActiveSlot('side');
      if (soundOn) {
        cuePlayer.playChime('turn');
        void cuePlayer.speak('turn_side', lang, true);
      }
      setStatusText(lang === 'zh-TW' ? '正面已拍！請轉 90° 拍側面' : 'Front captured! Turn 90° for side');
    } else if (mode === 'pair' && frontShotRef.current) {
      if (soundOn) {
        cuePlayer.playChime('done');
        void cuePlayer.speak('all_done', lang, true);
      }
      onCapturePair(frontShotRef.current, shot);
      onClose();
    } else {
      onCaptureSingle(mode === 'pair' ? 'front' : mode, shot);
      onClose();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex flex-col"
      style={{ background: '#141311', color: '#F2F0EC' }}
      role="dialog"
      aria-modal="true"
    >
      {/* Top darkroom bar */}
      <div className="shrink-0 h-14 px-4 flex items-center justify-between border-b border-white/10">
        <div className="text-xs font-semibold">
          {mode === 'pair'
            ? lang === 'zh-TW'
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
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setSoundOn((s) => !s)}
            className="w-9 h-9 rounded-full bg-white/10 flex items-center justify-center cursor-pointer"
            aria-label="Toggle voice"
          >
            {soundOn ? <Volume2 className="w-4 h-4 text-[#E5A035]" /> : <VolumeX className="w-4 h-4 text-white/60" />}
          </button>
          <button
            type="button"
            onClick={() => setFacing((f) => (f === 'user' ? 'environment' : 'user'))}
            className="w-9 h-9 rounded-full bg-white/10 flex items-center justify-center cursor-pointer"
            aria-label="Switch camera"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="w-9 h-9 rounded-full bg-white/10 flex items-center justify-center cursor-pointer"
            aria-label="Close camera"
          >
            <X className="w-4 h-4" />
          </button>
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
                onClose();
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
              ref={videoRef}
              playsInline
              muted
              className="w-full h-full object-contain"
              style={{ transform: facing === 'user' ? 'scaleX(-1)' : undefined }}
            />
            {/* Clean framing brackets */}
            <div className="pointer-events-none absolute inset-6 sm:inset-10 border border-white/20 rounded-2xl">
              <div className="absolute left-1/2 top-4 bottom-4 border-l border-dashed border-white/25" />
            </div>

            {countdown !== null && (
              <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center bg-black/25">
                <div className="text-7xl font-semibold tnum text-white drop-shadow-lg">{countdown}</div>
                {statusText && (
                  <div className="mt-3 px-4 py-1.5 rounded-full bg-black/65 text-xs font-medium text-white">
                    {statusText}
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>

      {/* Bottom Shutter Bar */}
      {!cameraError && (
        <div className="shrink-0 p-4 pb-6 border-t border-white/10 flex items-center justify-center gap-3">
          {countdown !== null ? (
            <button
              type="button"
              onClick={() => {
                if (timerRef.current !== null) {
                  window.clearInterval(timerRef.current);
                  timerRef.current = null;
                }
                cuePlayer.stopSpeech();
                setCountdown(null);
              }}
              className="h-11 px-6 rounded-full bg-white/15 text-xs font-semibold text-white cursor-pointer"
            >
              {lang === 'zh-TW' ? '取消倒數' : 'Cancel countdown'}
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={startTimedSequence}
                className="h-11 px-5 rounded-full text-xs font-semibold flex items-center gap-2 cursor-pointer"
                style={{ background: '#E5A035', color: '#141311' }}
              >
                <Camera className="w-4 h-4" />
                <span>
                  {mode === 'pair'
                    ? lang === 'zh-TW'
                      ? '開始倒數連拍（10s + 8s）'
                      : 'Start timed pair (10s + 8s)'
                    : lang === 'zh-TW'
                      ? '5 秒倒數拍攝'
                      : '5s self-timer'}
                </span>
              </button>
              <button
                type="button"
                onClick={captureNow}
                className="h-11 px-4 rounded-full bg-white/12 text-xs font-medium text-white cursor-pointer"
              >
                {lang === 'zh-TW' ? '立即快門' : 'Instant shot'}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
