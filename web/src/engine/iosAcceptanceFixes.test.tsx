import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { VOICE_GUIDANCE } from '../data/i18n';
import { buildExportArtifact, buildGlb } from './export';
import type { BodyModelData, ViewPhotoEntry } from './types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const mockedClient = vi.hoisted(() => ({
  captureToCanvas: vi.fn(),
  closeEngineWorkers: vi.fn(),
  computeCombinedTiltWarning: vi.fn(async () => null),
  decodeImageFile: vi.fn(),
  inspectPhotoCanvas: vi.fn(),
  isEnvironmentSupported: vi.fn(() => true),
  isSimdSupported: vi.fn(() => true),
  loadPrebakedDemo: vi.fn(async () => null),
  loadSampleViewCanvases: vi.fn(),
  observePhotoPair: vi.fn(async () => ({ flags: [] })),
  profileView: vi.fn(),
  solveBodyFit: vi.fn(),
}));

const mockedOffline = vi.hoisted(() => ({
  downloadOfflineAssets: vi.fn(async () => {}),
  formatBytes: vi.fn((b: number) => `${b} B`),
  inspectOfflineAssets: vi.fn(async () => ({
    available: true,
    ready: false,
    shellReady: false,
    missingShellCount: 0,
    remainingBytes: 0,
    totalBytes: 0,
    missingKeys: [],
    simd: true,
  })),
  registerPwaServiceWorker: vi.fn(async () => {}),
}));

const mockedShareCard = vi.hoisted(() => ({
  renderShareCardCanvas: vi.fn(() => {
    const c = document.createElement('canvas');
    c.toDataURL = () => 'data:image/png;base64,iVBORw0KGgo=';
    return c;
  }),
}));

vi.mock('./client', () => mockedClient);
vi.mock('./offline', () => mockedOffline);
vi.mock('./shareCard', () => mockedShareCard);
vi.mock('../components/BodyStage3D', () => ({
  BodyStage3D: () => <div data-testid="mock-body-stage-3d" />,
}));

import { App } from '../App';
import { CameraModal } from '../components/CameraModal';
import { extractForegroundMaskFromRgba } from '../components/OverlayCanvas';
import { ShareExportModal } from '../components/ShareExportModal';
import { REHEARSAL_TIMING, VoiceRehearsalStage } from '../components/VoiceRehearsalStage';
import { CaptureScreen } from '../screens/CaptureScreen';
import { ExplorerScreen } from '../screens/ExplorerScreen';
import { cuePlayer, VoiceAndCuePlayer } from './audio';

function setInputValue(input: HTMLInputElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  setter?.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

function makeDummyEntry(slot: 'front' | 'side'): ViewPhotoEntry {
  const canvas = document.createElement('canvas');
  canvas.width = 4;
  canvas.height = 4;
  return {
    canvas,
    mask: new Uint8Array(16).fill(1),
    original: new Uint8Array(16).fill(1),
    source: 'mask',
    edited: false,
    profile: {
      mask: new Uint8Array(16).fill(1),
      direction: slot,
      height_px: 4,
      top: 0,
      left: 0,
      facing: 0,
      flags: [],
      review: { coverage: [], tilt: 0 },
    },
  };
}

function makeDummyModel(): BodyModelData {
  const vertices = new Float32Array([
    -0.15, 0.8, -0.1, 0.15, 0.8, -0.1, 0.15, 0.8, 0.1, -0.15, 0.8, 0.1,
    -0.2, 1.3, -0.14, 0.2, 1.3, -0.14, 0.2, 1.3, 0.14, -0.2, 1.3, 0.14,
  ]);
  const faces = new Uint16Array([0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7]);
  return {
    id: 'ios-qa-model',
    sample: null,
    inputs: { height_cm: 172, weight_kg: 64, front: 'mask', side: 'mask' },
    glbBuffer: buildGlb(vertices, faces),
    values_cm: { chest: 94.2, waist: 78.5, natural_waist: 74.1, hip: 96.0, height: 172.0 },
    section_heights_cm: { waist: 100 },
    paths: {},
    lengths: {},
    torso: [],
    torsoEdgesBase64: '',
    bounds_cm: [90, 110],
    projection: null,
    diagnostics: { flags: [] },
  };
}

function makeFakeStream(): MediaStream {
  const track = { stop: vi.fn() } as unknown as MediaStreamTrack;
  return { getTracks: () => [track] } as unknown as MediaStream;
}

describe('iOS QA #12: VoiceAndCuePlayer gesture unlock, Web Audio buffer playback, and failure handling', () => {
  const origAudioContext = window.AudioContext;
  const origAudio = globalThis.Audio;
  const origFetch = globalThis.fetch;

  afterEach(() => {
    window.AudioContext = origAudioContext;
    globalThis.Audio = origAudio;
    globalThis.fetch = origFetch;
    vi.restoreAllMocks();
  });

  it('unlocks once and plays cached Web Audio buffers across multiple cues without creating new Audio elements in timers', async () => {
    const startCalls: number[] = [];
    const resumeSpy = vi.fn(async () => {});
    const decodeSpy = vi.fn(async () => ({ duration: 1.5 }) as AudioBuffer);
    const audioCtorSpy = vi.fn();

    class MockAudioContext {
      state: AudioContextState = 'suspended';
      sampleRate = 24000;
      currentTime = 0;
      destination = {} as AudioDestinationNode;
      resume = async () => {
        this.state = 'running';
        await resumeSpy();
      };
      createBuffer = () => ({}) as AudioBuffer;
      createBufferSource = () => ({
        buffer: null as AudioBuffer | null,
        onended: null as (() => void) | null,
        connect: () => ({}),
        disconnect: vi.fn(),
        start: (when = 0) => startCalls.push(when),
        stop: vi.fn(),
      });
      decodeAudioData = decodeSpy;
      close = vi.fn(async () => {});
    }

    window.AudioContext = MockAudioContext as unknown as typeof AudioContext;
    globalThis.Audio = class {
      preload = '';
      src = '';
      currentTime = 0;
      pause = vi.fn();
      play = vi.fn(async () => {});
      constructor() {
        audioCtorSpy();
      }
    } as unknown as typeof Audio;
    globalThis.fetch = vi.fn(async () => ({
      ok: true,
      arrayBuffer: async () => new Uint8Array([1, 2, 3, 4]).buffer,
    })) as unknown as typeof fetch;

    const player = new VoiceAndCuePlayer();
    player.unlock('zh-TW', ['face_front', 'turn_side', 'count_3']);
    // 1 silent unlock buffer started synchronously on gesture
    expect(startCalls.length).toBe(1);
    expect(resumeSpy).toHaveBeenCalled();

    const ok1 = await player.speak('turn_side', 'zh-TW', true);
    const ok2 = await player.speak('count_3', 'zh-TW', true);
    expect(ok1).toBe(true);
    expect(ok2).toBe(true);
    // 1 silent unlock + 2 voice cue buffers started via AudioContext
    expect(startCalls.length).toBe(3);
    // Only the single fallback element from unlock(), never repeated `new Audio()` per speak()
    expect(audioCtorSpy).toHaveBeenCalledTimes(1);

    player.dispose();
  });

  it('handles offline/missing clip errors gracefully without throwing and cancels in-flight speech on stopSpeech', async () => {
    let resolveFetch!: (v: Response) => void;
    class MockAudioContext {
      state: AudioContextState = 'running';
      sampleRate = 24000;
      currentTime = 0;
      destination = {} as AudioDestinationNode;
      resume = vi.fn(async () => {});
      createBuffer = () => ({}) as AudioBuffer;
      createBufferSource = () => ({
        buffer: null as AudioBuffer | null,
        onended: null as (() => void) | null,
        connect: () => ({}),
        disconnect: vi.fn(),
        start: vi.fn(),
        stop: vi.fn(),
      });
      decodeAudioData = vi.fn(async () => ({ duration: 1 }) as AudioBuffer);
      close = vi.fn(async () => {});
    }

    window.AudioContext = MockAudioContext as unknown as typeof AudioContext;
    globalThis.Audio = class {
      preload = '';
      src = '';
      currentTime = 0;
      pause = vi.fn();
      play = vi.fn(async () => {
        throw new Error('NotAllowedError');
      });
    } as unknown as typeof Audio;
    globalThis.fetch = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveFetch = resolve;
        }),
    ) as unknown as typeof fetch;

    const player = new VoiceAndCuePlayer();
    const pendingSpeak = player.speak('turn_side', 'zh-TW', true);
    player.stopSpeech();
    resolveFetch({
      ok: true,
      arrayBuffer: async () => new Uint8Array([9, 9]).buffer,
    } as unknown as Response);
    expect(await pendingSpeak).toBe(false);

    // Fetch failure + fallback rejection resolves cleanly to false instead of throwing
    globalThis.fetch = vi.fn(async () => {
      throw new Error('offline');
    }) as unknown as typeof fetch;
    expect(await player.speak('face_front', 'zh-TW', true)).toBe(false);

    player.dispose();
  });
});

describe('iOS QA #10, #11, #12: CameraModal 10+8 sequence, manual-to-timer handoff, cancel & flip safety', () => {
  const origMediaDevices = navigator.mediaDevices;
  const origPlay = HTMLMediaElement.prototype.play;
  const origPause = HTMLMediaElement.prototype.pause;

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.clearAllMocks();
    Object.defineProperty(navigator, 'mediaDevices', {
      value: origMediaDevices,
      configurable: true,
    });
    HTMLMediaElement.prototype.play = origPlay;
    HTMLMediaElement.prototype.pause = origPause;
    document.body.innerHTML = '';
  });

  function setupCameraEnv(getUserMediaMock?: ReturnType<typeof vi.fn>) {
    HTMLMediaElement.prototype.play = vi.fn(async () => {});
    HTMLMediaElement.prototype.pause = vi.fn();
    const gum = getUserMediaMock ?? vi.fn(async () => makeFakeStream());
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: gum },
      configurable: true,
    });
    return gum;
  }

  it('completes actual 10s + 8s auto countdown with full audio cues and preserves all_done on completion', async () => {
    vi.useFakeTimers();
    setupCameraEnv();

    const frontCanvas = document.createElement('canvas');
    const sideCanvas = document.createElement('canvas');
    mockedClient.captureToCanvas.mockReturnValueOnce(frontCanvas).mockReturnValueOnce(sideCanvas);

    const unlockSpy = vi.spyOn(cuePlayer, 'unlock').mockImplementation(() => {});
    const speakSpy = vi.spyOn(cuePlayer, 'speak').mockResolvedValue(true);
    const chimeSpy = vi.spyOn(cuePlayer, 'playChime').mockImplementation(() => {});
    const stopSpy = vi.spyOn(cuePlayer, 'stopSpeech').mockImplementation(() => {});

    const onCapturePair = vi.fn();
    const onClose = vi.fn();
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CameraModal
          open
          mode="pair"
          lang="zh-TW"
          voiceEnabled
          onClose={onClose}
          onCaptureSingle={vi.fn()}
          onCapturePair={onCapturePair}
          onFallbackAlbum={vi.fn()}
        />,
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    const startBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('開始倒數連拍（10s + 8s）'),
    );
    expect(startBtn).toBeTruthy();

    await act(async () => {
      startBtn!.click();
    });

    expect(unlockSpy).toHaveBeenCalledTimes(1);
    expect(speakSpy).toHaveBeenCalledWith('face_front', 'zh-TW', true);

    // Camera flip button must be disabled while countdown is active
    const flipBtn = container.querySelector('button[aria-label="Switch camera"]') as HTMLButtonElement;
    expect(flipBtn.disabled).toBe(true);

    // Advance 7s -> left === 3 on front
    await act(async () => {
      vi.advanceTimersByTime(7000);
    });
    expect(speakSpy).toHaveBeenCalledWith('count_3', 'zh-TW', true);

    // Advance 1s -> left === 2, 1s -> left === 1, then remaining 1.2s -> front shot + turn_side
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    expect(speakSpy).toHaveBeenCalledWith('count_2', 'zh-TW', true);
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    expect(speakSpy).toHaveBeenCalledWith('count_1', 'zh-TW', true);

    await act(async () => {
      vi.advanceTimersByTime(1200);
    });
    expect(mockedClient.captureToCanvas).toHaveBeenCalledTimes(1);
    expect(speakSpy).toHaveBeenCalledWith('turn_side', 'zh-TW', true);
    expect(container.textContent).toContain('正面已拍');

    // Advance to side left === 3 (4.8s more -> total 5s into side step)
    await act(async () => {
      vi.advanceTimersByTime(4800);
    });
    expect(speakSpy.mock.calls.filter((c) => c[0] === 'count_3')).toHaveLength(2);

    // Advance final 3s -> side count_2, count_1, and shot captured at 18s
    await act(async () => {
      vi.advanceTimersByTime(3000);
    });
    expect(speakSpy.mock.calls.filter((c) => c[0] === 'count_2')).toHaveLength(2);
    expect(speakSpy.mock.calls.filter((c) => c[0] === 'count_1')).toHaveLength(2);
    expect(onCapturePair).toHaveBeenCalledWith(frontCanvas, sideCanvas);
    expect(speakSpy).toHaveBeenCalledWith('all_done', 'zh-TW', true);
    expect(chimeSpy).toHaveBeenCalledWith('done');
    expect(onClose).toHaveBeenCalledTimes(1);

    // Closing due to pair completion must NOT immediately silence all_done
    stopSpy.mockClear();
    await act(async () => {
      root.render(
        <CameraModal
          open={false}
          mode="pair"
          lang="zh-TW"
          voiceEnabled
          onClose={onClose}
          onCaptureSingle={vi.fn()}
          onCapturePair={onCapturePair}
          onFallbackAlbum={vi.fn()}
        />,
      );
    });
    expect(stopSpy).not.toHaveBeenCalled();

    await act(async () => {
      root.unmount();
    });
  });

  it('keeps manually captured front photo across side countdown, cancel, and camera flip without accidental capture', async () => {
    vi.useFakeTimers();
    let resolveFlipStream!: (s: MediaStream) => void;
    const gum = vi
      .fn()
      .mockResolvedValueOnce(makeFakeStream())
      .mockImplementationOnce(
        () =>
          new Promise<MediaStream>((resolve) => {
            resolveFlipStream = resolve;
          }),
      );
    setupCameraEnv(gum);

    const manualFront = document.createElement('canvas');
    const timedSide = document.createElement('canvas');
    mockedClient.captureToCanvas.mockReturnValueOnce(manualFront).mockReturnValueOnce(timedSide);

    vi.spyOn(cuePlayer, 'unlock').mockImplementation(() => {});
    const speakSpy = vi.spyOn(cuePlayer, 'speak').mockResolvedValue(true);
    vi.spyOn(cuePlayer, 'playChime').mockImplementation(() => {});
    const stopSpy = vi.spyOn(cuePlayer, 'stopSpeech').mockImplementation(() => {});

    const onCapturePair = vi.fn();
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CameraModal
          open
          mode="pair"
          lang="zh-TW"
          voiceEnabled
          onClose={vi.fn()}
          onCaptureSingle={vi.fn()}
          onCapturePair={onCapturePair}
          onFallbackAlbum={vi.fn()}
        />,
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    // 1. Button renamed to 立即拍照; capture front manually
    const manualBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === '立即拍照',
    );
    expect(manualBtn).toBeTruthy();

    await act(async () => {
      manualBtn!.click();
      vi.advanceTimersByTime(200);
    });
    expect(mockedClient.captureToCanvas).toHaveBeenCalledTimes(1);
    expect(speakSpy).toHaveBeenCalledWith('turn_side', 'zh-TW', true);
    expect(container.textContent).toContain('2/2 側面（正面已拍）');

    // 2. Primary timed button now switches to side-only 8s countdown without interrupting turn_side
    speakSpy.mockClear();
    stopSpy.mockClear();
    const sideTimerBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('開始側面倒數（8s）'),
    );
    expect(sideTimerBtn).toBeTruthy();

    await act(async () => {
      sideTimerBtn!.click();
    });
    expect(speakSpy).not.toHaveBeenCalled();
    expect(stopSpy).not.toHaveBeenCalled();

    const flipBtn = container.querySelector('button[aria-label="Switch camera"]') as HTMLButtonElement;
    expect(flipBtn.disabled).toBe(true);

    // 3. Cancel countdown mid-way -> stops speech, keeps front photo, re-enables flip
    const cancelBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('取消倒數'),
    );
    await act(async () => {
      vi.advanceTimersByTime(2000);
      cancelBtn!.click();
    });
    expect(stopSpy).toHaveBeenCalled();
    expect(flipBtn.disabled).toBe(false);
    expect(container.textContent).toContain('2/2 側面（正面已拍）');

    // 4. Flip camera -> remounts <video> with fixed composited sizing and disables shutter while switching
    const videoBeforeFlip = container.querySelector('video');
    expect(videoBeforeFlip?.className).toContain('absolute inset-0 w-full h-full object-contain');
    expect(videoBeforeFlip?.style.transform).toContain('translateZ(0)');
    await act(async () => {
      flipBtn.click();
    });
    const videoAfterFlip = container.querySelector('video');
    expect(videoAfterFlip).not.toBe(videoBeforeFlip);
    expect(videoAfterFlip?.style.transform).toBe('translateZ(0)');
    expect(gum).toHaveBeenCalledTimes(2);
    expect(gum).toHaveBeenLastCalledWith(
      expect.objectContaining({
        video: expect.objectContaining({ facingMode: { ideal: 'environment' } }),
      }),
    );
    const manualWhileSwitching = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === '立即拍照',
    ) as HTMLButtonElement;
    expect(manualWhileSwitching.disabled).toBe(true);
    await act(async () => {
      manualWhileSwitching.click();
    });
    expect(mockedClient.captureToCanvas).toHaveBeenCalledTimes(1);

    // Resolve flipped stream -> front photo & side stage STILL preserved
    await act(async () => {
      resolveFlipStream(makeFakeStream());
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(container.textContent).toContain('2/2 側面（正面已拍）');

    // 5. Restart countdown -> runs ONLY 8s side countdown, speaks count_3/count_2/count_1, emits (manualFront, timedSide)
    speakSpy.mockClear();
    const sideTimerAgain = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('開始側面倒數（8s）'),
    );
    expect(sideTimerAgain).toBeTruthy();
    await act(async () => {
      sideTimerAgain!.click();
      vi.advanceTimersByTime(8000);
    });

    expect(speakSpy).not.toHaveBeenCalledWith('turn_side', 'zh-TW', true);
    expect(speakSpy).toHaveBeenCalledWith('count_3', 'zh-TW', true);
    expect(speakSpy).toHaveBeenCalledWith('count_2', 'zh-TW', true);
    expect(speakSpy).toHaveBeenCalledWith('count_1', 'zh-TW', true);
    expect(onCapturePair).toHaveBeenCalledTimes(1);
    expect(onCapturePair).toHaveBeenCalledWith(manualFront, timedSide);

    await act(async () => {
      root.unmount();
    });
  });
});

describe('iOS QA #04 & #05: Rehearsal sync, unified subtitles, and replay', () => {
  const origPlay = HTMLMediaElement.prototype.play;
  const origPause = HTMLMediaElement.prototype.pause;
  const origRaf = window.requestAnimationFrame;
  const origCancelRaf = window.cancelAnimationFrame;

  afterEach(() => {
    vi.restoreAllMocks();
    HTMLMediaElement.prototype.play = origPlay;
    HTMLMediaElement.prototype.pause = origPause;
    window.requestAnimationFrame = origRaf;
    window.cancelAnimationFrame = origCancelRaf;
    document.body.innerHTML = '';
  });

  it('flashes front shutter before turn cue & turn motion, shows unified feet-alignment subtitle, and supports replay', async () => {
    expect(REHEARSAL_TIMING.frontShutterSec).toBeLessThan(REHEARSAL_TIMING.turnCueSec);
    expect(REHEARSAL_TIMING.turnCueSec).toBeLessThan(REHEARSAL_TIMING.turnMotionStartSec);
    expect(VOICE_GUIDANCE.turn_side['zh-TW']).toContain('雙腳前後對齊');

    HTMLMediaElement.prototype.play = vi.fn(async () => {});
    HTMLMediaElement.prototype.pause = vi.fn();

    let rafCb: FrameRequestCallback | null = null;
    window.requestAnimationFrame = vi.fn((cb: FrameRequestCallback) => {
      rafCb = cb;
      return 1;
    });
    window.cancelAnimationFrame = vi.fn();

    let nowMs = 1000;
    vi.spyOn(performance, 'now').mockImplementation(() => nowMs);
    vi.spyOn(cuePlayer, 'unlock').mockImplementation(() => {});
    const speakSpy = vi.spyOn(cuePlayer, 'speak').mockResolvedValue(true);
    const chimeSpy = vi.spyOn(cuePlayer, 'playChime').mockImplementation(() => {});
    vi.spyOn(cuePlayer, 'stopSpeech').mockImplementation(() => {});

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <VoiceRehearsalStage
          demoModel={null}
          theme="light"
          lang="zh-TW"
          voiceEnabled
          onToggleVoice={vi.fn()}
          videoUrl="/mock-rehearsal.mp4"
        />,
      );
    });

    const playBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('播放語音與示範'),
    );
    expect(playBtn).toBeTruthy();

    await act(async () => {
      playBtn!.click();
    });

    // At 3.5s: front shutter flashes + shutter chime BEFORE turn_side voice
    nowMs = 1000 + 3500;
    await act(async () => {
      rafCb?.(nowMs);
    });
    const flashEl = container.querySelector('[data-testid="rehearsal-shutter-flash"]');
    expect(flashEl?.getAttribute('data-active')).toBe('true');
    expect(chimeSpy).toHaveBeenCalledWith('shutter');
    expect(speakSpy).not.toHaveBeenCalledWith('turn_side', 'zh-TW', true);

    // At 3.75s: turn_side voice + unified subtitle containing 雙腳前後對齊
    nowMs = 1000 + 3750;
    await act(async () => {
      rafCb?.(nowMs);
    });
    expect(speakSpy).toHaveBeenCalledWith('turn_side', 'zh-TW', true);
    expect(container.textContent).toContain('雙腳前後對齊');

    // Clicking Replay while running restarts from 0 and replays face_front cleanly
    speakSpy.mockClear();
    const replayBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('重播 12 秒示範'),
    );
    expect(replayBtn).toBeTruthy();
    await act(async () => {
      replayBtn!.click();
    });
    await act(async () => {
      rafCb?.(nowMs);
    });
    expect(speakSpy).toHaveBeenCalledWith('face_front', 'zh-TW', true);

    await act(async () => {
      root.unmount();
    });
  });
});

describe('iOS QA #03: Demo silhouette black-backdrop removal', () => {
  it('strips opaque black background pixels while preserving white silhouette foreground pixels', () => {
    // 2x2 RGBA image: (0,0) black opaque, (1,0) white opaque, (0,1) dark gray, (1,1) white transparent
    const rgba = new Uint8ClampedArray([
      0, 0, 0, 255,
      255, 255, 255, 255,
      20, 20, 20, 255,
      255, 255, 255, 0,
    ]);
    const mask = extractForegroundMaskFromRgba(rgba, 2, 2);
    expect(Array.from(mask)).toEqual([0, 1, 0, 0]);
  });
});

describe('iOS QA #06: In-memory manual height/weight draft without sample pollution or persistent storage', () => {
  afterEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState({}, '', '/');
    document.body.innerHTML = '';
  });

  it('preserves manual height/weight in session memory, allows clearing weight, ignores samples, and clears on session reset', async () => {
    window.history.replaceState({}, '', '/?lang=zh-TW');
    const dummyCanvas = document.createElement('canvas');
    mockedClient.loadSampleViewCanvases.mockResolvedValue({
      front: dummyCanvas,
      side: dummyCanvas,
      height_cm: 174,
      weight_kg: 56.7,
    });
    mockedClient.inspectPhotoCanvas.mockImplementation(async (slot: 'front' | 'side') =>
      makeDummyEntry(slot),
    );

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(<App />);
      await Promise.resolve();
    });

    // Enter CaptureScreen
    const startBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('建立我的 3D 身形'),
    );
    await act(async () => {
      startBtn!.click();
    });

    const inputs = container.querySelectorAll('input[type="number"]');
    const heightInput = inputs[0] as HTMLInputElement;
    const weightInput = inputs[1] as HTMLInputElement;

    await act(async () => {
      setInputValue(heightInput, '172');
      setInputValue(weightInput, '64');
    });

    // Must NOT persist height/weight to localStorage or sessionStorage
    expect(JSON.stringify(localStorage)).not.toContain('172');
    expect(JSON.stringify(localStorage)).not.toContain('64');
    expect(sessionStorage.length).toBe(0);

    // Go back to Landing, then re-enter CaptureScreen -> 172 and 64 preserved
    const backBtn1 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('返回'),
    );
    await act(async () => {
      backBtn1!.click();
    });
    const startBtn2 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('建立我的 3D 身形'),
    );
    await act(async () => {
      startBtn2!.click();
    });

    const inputs2 = container.querySelectorAll('input[type="number"]');
    expect((inputs2[0] as HTMLInputElement).value).toBe('172');
    expect((inputs2[1] as HTMLInputElement).value).toBe('64');

    // Clear weight to blank and verify it stays blank
    await act(async () => {
      setInputValue(inputs2[1] as HTMLInputElement, '');
    });

    // Load BodyM sample (174 / 56.7) -> must NOT pollute manual draft (172 / '')
    const bodymBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('載入 BodyM 剪影'),
    );
    await act(async () => {
      bodymBtn!.click();
      await new Promise((r) => setTimeout(r, 15));
    });
    expect(container.textContent).toContain('174 cm');

    // Navigate back to Landing -> re-enter CaptureScreen -> manual draft is STILL 172 and ''
    const summaryBack = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('174 cm'),
    );
    await act(async () => {
      summaryBack!.click();
    });
    const backToLanding = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('返回'),
    );
    await act(async () => {
      backToLanding!.click();
    });
    const startBtn3 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('建立我的 3D 身形'),
    );
    await act(async () => {
      startBtn3!.click();
    });

    const inputs3 = container.querySelectorAll('input[type="number"]');
    expect((inputs3[0] as HTMLInputElement).value).toBe('172');
    expect((inputs3[1] as HTMLInputElement).value).toBe('');

    // Return to Landing -> OfflineModal -> 清除資料 -> manual draft must be cleared
    const backToLanding2 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('返回'),
    );
    await act(async () => {
      backToLanding2!.click();
    });
    const offlineBtn = container.querySelector('button[aria-label="離線資產"]') as HTMLButtonElement;
    await act(async () => {
      offlineBtn.click();
      await Promise.resolve();
    });
    const clearBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('清除資料'),
    );
    await act(async () => {
      clearBtn!.click();
    });
    const startBtn4 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('建立我的 3D 身形'),
    );
    await act(async () => {
      startBtn4!.click();
    });

    const inputs4 = container.querySelectorAll('input[type="number"]');
    expect((inputs4[0] as HTMLInputElement).value).toBe('');
    expect((inputs4[1] as HTMLInputElement).value).toBe('');

    // Regression: after clear, loading BodyM and editing ONLY height must NOT copy BodyM's 56.7 kg into manual draft
    const bodymBtn2 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('載入 BodyM 剪影'),
    );
    await act(async () => {
      bodymBtn2!.click();
      await new Promise((r) => setTimeout(r, 15));
    });
    const summaryBack2 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('174 cm'),
    );
    await act(async () => {
      summaryBack2!.click();
    });
    const inputsAfterSample = container.querySelectorAll('input[type="number"]');
    await act(async () => {
      setInputValue(inputsAfterSample[0] as HTMLInputElement, '180');
    });
    const backToLanding3 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('返回'),
    );
    await act(async () => {
      backToLanding3!.click();
    });
    const startBtn5 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('建立我的 3D 身形'),
    );
    await act(async () => {
      startBtn5!.click();
    });
    const inputs5 = container.querySelectorAll('input[type="number"]');
    expect((inputs5[0] as HTMLInputElement).value).toBe('180');
    expect((inputs5[1] as HTMLInputElement).value).toBe('');

    await act(async () => {
      root.unmount();
    });
  });
});

describe('iOS QA #07 & #08: OBJ model/obj MIME and split native share vs download', () => {
  const origShare = navigator.share;
  const origCanShare = navigator.canShare;
  const origCreateObjectURL = URL.createObjectURL;
  const origRevokeObjectURL = URL.revokeObjectURL;

  afterEach(() => {
    vi.restoreAllMocks();
    vi.clearAllMocks();
    Object.defineProperty(navigator, 'share', { value: origShare, configurable: true });
    Object.defineProperty(navigator, 'canShare', { value: origCanShare, configurable: true });
    URL.createObjectURL = origCreateObjectURL;
    URL.revokeObjectURL = origRevokeObjectURL;
    document.body.innerHTML = '';
  });

  it('exports OBJ with model/obj MIME type and .obj filename', () => {
    const artifact = buildExportArtifact('obj', makeDummyModel(), 'zh-TW');
    expect(artifact.filename).toBe('gnm-body-fit.obj');
    expect(artifact.mimeType).toBe('model/obj');
  });

  it('splits native share & download, shares current aspect/hideNumbers, and never downloads on AbortError cancel', async () => {
    const shareMock = vi
      .fn()
      .mockRejectedValueOnce(Object.assign(new Error('cancelled'), { name: 'AbortError' }))
      .mockResolvedValueOnce(undefined);
    const canShareMock = vi.fn((data?: ShareData) => Boolean(data?.files && data.files.length > 0));
    Object.defineProperty(navigator, 'share', { value: shareMock, configurable: true });
    Object.defineProperty(navigator, 'canShare', { value: canShareMock, configurable: true });

    const createUrlSpy = vi.fn(() => 'blob:mock-url');
    URL.createObjectURL = createUrlSpy;
    URL.revokeObjectURL = vi.fn();
    const anchorClickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <ShareExportModal
          open
          model={makeDummyModel()}
          theme="light"
          lang="zh-TW"
          unit="cm"
          onClose={vi.fn()}
        />,
      );
    });

    // Switch aspect to 16:9 and toggle hideNumbers ON
    const ratio16x9 = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === '16:9',
    );
    const hideCheckbox = container.querySelector('input[type="checkbox"]') as HTMLInputElement;
    await act(async () => {
      ratio16x9!.click();
      hideCheckbox.click();
    });

    // Separate Share and Download buttons exist
    const shareBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('分享圖卡'),
    );
    const downloadBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('下載 PNG'),
    );
    expect(shareBtn).toBeTruthy();
    expect(downloadBtn).toBeTruthy();

    // 1. Share cancelled (AbortError) -> must NOT trigger download
    await act(async () => {
      shareBtn!.click();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(shareMock).toHaveBeenCalledTimes(1);
    const sharedFiles = (shareMock.mock.calls[0]![0] as ShareData).files!;
    expect(sharedFiles[0]!.name).toBe('gnm-body-fit-card-landscape.png');
    expect(sharedFiles[0]!.type).toBe('image/png');
    expect(mockedShareCard.renderShareCardCanvas).toHaveBeenLastCalledWith(
      expect.anything(),
      expect.objectContaining({ aspect: '16:9', hideNumbers: true }),
    );
    expect(anchorClickSpy).not.toHaveBeenCalled();

    // 2. Share succeeds on second try; OBJ companion share button uses model/obj
    const shareObjBtn = container.querySelector('button[aria-label="分享 OBJ"]') as HTMLButtonElement;
    expect(shareObjBtn).toBeTruthy();
    await act(async () => {
      shareObjBtn.click();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(shareMock).toHaveBeenCalledTimes(2);
    const objFile = (shareMock.mock.calls[1]![0] as ShareData).files![0]!;
    expect(objFile.name).toBe('gnm-body-fit.obj');
    expect(objFile.type).toBe('model/obj');

    // 3. Explicit Download still works independently
    await act(async () => {
      downloadBtn!.click();
    });
    expect(createUrlSpy).toHaveBeenCalledTimes(1);
    expect(anchorClickSpy).toHaveBeenCalledTimes(1);

    await act(async () => {
      root.unmount();
    });
  });
});

describe('iOS QA round 2 fixes: audioSession, GainNode mute/unmute, divide-y scope, and sample tilt suppression', () => {
  const origAudioContext = window.AudioContext;
  const origAudio = globalThis.Audio;
  const origFetch = globalThis.fetch;
  const origAudioSession = Object.getOwnPropertyDescriptor(navigator, 'audioSession');
  const origMediaDevices = navigator.mediaDevices;
  const origPlay = HTMLMediaElement.prototype.play;
  const origPause = HTMLMediaElement.prototype.pause;

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    window.AudioContext = origAudioContext;
    globalThis.Audio = origAudio;
    globalThis.fetch = origFetch;
    if (origAudioSession) {
      Object.defineProperty(navigator, 'audioSession', origAudioSession);
    } else {
      delete (navigator as { audioSession?: unknown }).audioSession;
    }
    Object.defineProperty(navigator, 'mediaDevices', {
      value: origMediaDevices,
      configurable: true,
    });
    HTMLMediaElement.prototype.play = origPlay;
    HTMLMediaElement.prototype.pause = origPause;
    document.body.innerHTML = '';
    cuePlayer.setMuted(false);
  });

  it('sets navigator.audioSession.type to playback and toggles master GainNode without stopping speech', async () => {
    const audioSession = { type: 'ambient' };
    Object.defineProperty(navigator, 'audioSession', {
      value: audioSession,
      configurable: true,
    });

    const masterGainNode = {
      gain: {
        value: 1,
        setValueAtTime: vi.fn((val: number) => {
          masterGainNode.gain.value = val;
        }),
      },
      connect: vi.fn(),
      disconnect: vi.fn(),
    };
    const connectedTargets: unknown[] = [];
    const sourceStopSpy = vi.fn();

    class MockAudioContext {
      state: AudioContextState = 'running';
      sampleRate = 24000;
      currentTime = 1.25;
      destination = { kind: 'destination' } as unknown as AudioDestinationNode;
      resume = vi.fn(async () => {});
      createGain = vi.fn(() => masterGainNode);
      createBuffer = () => ({}) as AudioBuffer;
      createBufferSource = () => ({
        buffer: null as AudioBuffer | null,
        onended: null as (() => void) | null,
        connect: (target: unknown) => {
          connectedTargets.push(target);
          return target;
        },
        disconnect: vi.fn(),
        start: vi.fn(),
        stop: sourceStopSpy,
      });
      decodeAudioData = vi.fn(async () => ({ duration: 1.5 }) as AudioBuffer);
      close = vi.fn(async () => {});
    }

    window.AudioContext = MockAudioContext as unknown as typeof AudioContext;
    globalThis.Audio = class {
      preload = '';
      src = '';
      muted = false;
      currentTime = 0;
      pause = vi.fn();
      play = vi.fn(async () => {});
    } as unknown as typeof Audio;
    globalThis.fetch = vi.fn(async () => ({
      ok: true,
      arrayBuffer: async () => new Uint8Array([1, 2, 3, 4]).buffer,
    })) as unknown as typeof fetch;

    const player = new VoiceAndCuePlayer();
    player.unlock('zh-TW', ['face_front']);
    expect(audioSession.type).toBe('playback');

    expect(await player.speak('face_front', 'zh-TW', true)).toBe(true);
    expect(connectedTargets).toContain(masterGainNode);

    player.setMuted(true);
    expect(masterGainNode.gain.value).toBe(0);
    expect(sourceStopSpy).not.toHaveBeenCalled();

    player.setMuted(false);
    expect(masterGainNode.gain.value).toBe(1);
    expect(sourceStopSpy).not.toHaveBeenCalled();

    player.dispose();
  });

  it('mute then unmute mid-countdown uses setMuted and resumes audio synchronously without restarting timer', async () => {
    vi.useFakeTimers();
    HTMLMediaElement.prototype.play = vi.fn(async () => {});
    HTMLMediaElement.prototype.pause = vi.fn();
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: vi.fn(async () => makeFakeStream()) },
      configurable: true,
    });
    mockedClient.captureToCanvas
      .mockReturnValueOnce(document.createElement('canvas'))
      .mockReturnValueOnce(document.createElement('canvas'));

    const setMutedSpy = vi.spyOn(cuePlayer, 'setMuted').mockImplementation(() => {});
    const unlockSpy = vi.spyOn(cuePlayer, 'unlock').mockImplementation(() => {});
    const speakSpy = vi.spyOn(cuePlayer, 'speak').mockResolvedValue(true);
    const stopSpy = vi.spyOn(cuePlayer, 'stopSpeech').mockImplementation(() => {});
    vi.spyOn(cuePlayer, 'playChime').mockImplementation(() => {});
    vi.spyOn(cuePlayer, 'isSpeaking').mockReturnValue(false);

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CameraModal
          open
          mode="pair"
          lang="zh-TW"
          voiceEnabled
          onClose={vi.fn()}
          onCaptureSingle={vi.fn()}
          onCapturePair={vi.fn()}
          onFallbackAlbum={vi.fn()}
        />,
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    const startBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('開始倒數連拍（10s + 8s）'),
    );
    await act(async () => {
      startBtn!.click();
    });

    const muteBtn = container.querySelector('button[aria-label="Toggle voice"]') as HTMLButtonElement;
    const playChimeSpy = vi.spyOn(cuePlayer, 'playChime').mockImplementation(() => {});
    stopSpy.mockClear();
    setMutedSpy.mockClear();
    unlockSpy.mockClear();
    speakSpy.mockClear();
    playChimeSpy.mockClear();

    await act(async () => {
      vi.advanceTimersByTime(4000); // left === 6, face_front already played
      muteBtn.click();
    });
    expect(setMutedSpy).toHaveBeenCalledWith(true);
    expect(stopSpy).not.toHaveBeenCalled();

    await act(async () => {
      vi.advanceTimersByTime(2000); // left === 4, right before 3-2-1
      muteBtn.click();
    });
    expect(setMutedSpy).toHaveBeenCalledWith(false);
    expect(unlockSpy).toHaveBeenCalledTimes(1);
    expect(playChimeSpy).toHaveBeenCalledWith('tick');
    expect(speakSpy).not.toHaveBeenCalledWith('face_front', 'zh-TW', true);

    await act(async () => {
      vi.advanceTimersByTime(12200);
    });
    expect(speakSpy).toHaveBeenCalledWith('count_3', 'zh-TW', true);
    expect(speakSpy).toHaveBeenCalledWith('count_2', 'zh-TW', true);
    expect(speakSpy).toHaveBeenCalledWith('count_1', 'zh-TW', true);
    expect(speakSpy).toHaveBeenCalledWith('all_done', 'zh-TW', true);

    await act(async () => {
      root.unmount();
    });
  });

  it('recreates interrupted AudioContext after app switch, re-asserts audioSession, and reuses rawCache offline', async () => {
    const origHidden = Object.getOwnPropertyDescriptor(document, 'hidden');
    let hidden = false;
    Object.defineProperty(document, 'hidden', {
      configurable: true,
      get: () => hidden,
    });

    const sessionHistory: string[] = [];
    const audioSession = {
      _type: 'ambient',
      get type() {
        return this._type;
      },
      set type(val: string) {
        this._type = val;
        sessionHistory.push(val);
      },
    };
    Object.defineProperty(navigator, 'audioSession', {
      value: audioSession,
      configurable: true,
    });

    const instances: MockAudioContext[] = [];
    const closeSpies: ReturnType<typeof vi.fn>[] = [];
    const startCounts: number[] = [];

    class MockAudioContext {
      state: AudioContextState = 'running';
      sampleRate = 24000;
      currentTime = 0;
      destination = {} as AudioDestinationNode;
      onstatechange: (() => void) | null = null;
      idx: number;
      resume = vi.fn(async () => {});
      createGain = () => ({
        gain: { value: 1, setValueAtTime: vi.fn() },
        connect: vi.fn(),
        disconnect: vi.fn(),
      });
      createBuffer = () => ({}) as AudioBuffer;
      createBufferSource = () => ({
        buffer: null as AudioBuffer | null,
        onended: null as (() => void) | null,
        connect: () => ({}),
        disconnect: vi.fn(),
        start: () => {
          startCounts[this.idx] = (startCounts[this.idx] ?? 0) + 1;
        },
        stop: vi.fn(),
      });
      decodeAudioData = vi.fn(async () => ({ duration: 1.0 }) as AudioBuffer);
      close = vi.fn(async () => {
        this.state = 'closed';
      });
      constructor() {
        this.idx = instances.length;
        instances.push(this);
        closeSpies.push(this.close);
      }
    }

    const fetchSpy = vi.fn(async () => ({
      ok: true,
      arrayBuffer: async () => new Uint8Array([1, 2, 3, 4]).buffer,
    }));
    window.AudioContext = MockAudioContext as unknown as typeof AudioContext;
    globalThis.Audio = class {
      preload = '';
      src = '';
      muted = false;
      currentTime = 0;
      pause = vi.fn();
      play = vi.fn(async () => {});
    } as unknown as typeof Audio;
    globalThis.fetch = fetchSpy as unknown as typeof fetch;

    const player = new VoiceAndCuePlayer();
    try {
      player.unlock('zh-TW', ['face_front']);
      expect(instances).toHaveLength(1);
      expect(await player.speak('face_front', 'zh-TW', true)).toBe(true);
      expect(fetchSpy).toHaveBeenCalledTimes(1);

      // Simulate switching away from PWA -> iOS marks AudioContext interrupted
      hidden = true;
      document.dispatchEvent(new Event('visibilitychange'));
      (instances[0] as unknown as { state: string }).state = 'interrupted';
      instances[0]!.onstatechange?.();

      // Switch back to PWA
      sessionHistory.length = 0;
      hidden = false;
      document.dispatchEvent(new Event('visibilitychange'));
      expect(sessionHistory).toEqual(['auto', 'playback']);

      // Next user tap unlocks a brand-new AudioContext and replays from rawCache with 0 extra fetches
      player.unlock('zh-TW', ['face_front']);
      expect(closeSpies[0]).toHaveBeenCalledTimes(1);
      expect(instances).toHaveLength(2);
      expect(await player.speak('face_front', 'zh-TW', true)).toBe(true);
      expect(fetchSpy).toHaveBeenCalledTimes(1);
      expect(startCounts[1]).toBe(2); // silent unlock buffer + face_front
    } finally {
      player.dispose();
      if (origHidden) {
        Object.defineProperty(document, 'hidden', origHidden);
      } else {
        delete (document as { hidden?: unknown }).hidden;
      }
    }
  });

  it('scopes divide-y only to measurement buttons and excludes the warning box and safe spacer', async () => {
    const model = makeDummyModel();
    model.diagnostics.capture_advice = ['tilt_low'];

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <ExplorerScreen
          model={model}
          theme="dark"
          lang="zh-TW"
          unit="cm"
          onToggleTheme={() => {}}
          onToggleUnit={() => {}}
          onBack={() => {}}
          onOpenShare={() => {}}
          onBuildOwn={() => {}}
        />,
      );
    });

    const spacer = container.querySelector('[data-testid="measurement-list-safe-spacer"]')!;
    const warningEl = Array.from(container.querySelectorAll('p')).find((p) =>
      p.textContent?.includes('輪廓可能受仰拍影響'),
    )!;
    const warningWrapper = warningEl.parentElement!.parentElement!;
    expect(spacer.parentElement).not.toBeNull();
    expect(spacer.parentElement!.classList.contains('divide-y')).toBe(false);
    expect(warningWrapper.parentElement!.classList.contains('divide-y')).toBe(false);

    const measurementBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('臀圍'),
    )!;
    expect(measurementBtn.parentElement!.classList.contains('divide-y')).toBe(true);

    await act(async () => {
      root.unmount();
    });
  });

  it('suppresses tilt_low warning for built-in bodym sample while keeping it for user photos', async () => {
    mockedClient.loadSampleViewCanvases.mockResolvedValue({
      front: document.createElement('canvas'),
      side: document.createElement('canvas'),
      height_cm: 174,
      weight_kg: 56.7,
    });
    mockedClient.inspectPhotoCanvas
      .mockResolvedValueOnce(makeDummyEntry('front'))
      .mockResolvedValueOnce(makeDummyEntry('side'));
    mockedClient.computeCombinedTiltWarning.mockClear();
    mockedClient.computeCombinedTiltWarning.mockResolvedValue('tilt_low' as never);

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CaptureScreen
          demoModel={null}
          theme="dark"
          lang="zh-TW"
          initialSample="bodym"
          onToggleTheme={() => {}}
          onBack={() => {}}
          onSolved={vi.fn()}
        />,
      );
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(mockedClient.computeCombinedTiltWarning).not.toHaveBeenCalled();
    expect(container.textContent).not.toContain('輪廓可能受仰拍影響');

    // Removing & replacing side with a user photo clears sampleKey -> tilt check runs again
    mockedClient.inspectPhotoCanvas.mockResolvedValueOnce(makeDummyEntry('side'));
    mockedClient.decodeImageFile.mockResolvedValueOnce(document.createElement('canvas'));
    const fileInput = container.querySelectorAll('input[type="file"]')[1] as HTMLInputElement;
    const file = new File([new Uint8Array([1, 2, 3])], 'side.png', { type: 'image/png' });
    Object.defineProperty(fileInput, 'files', { value: [file], configurable: true });
    await act(async () => {
      fileInput.dispatchEvent(new Event('change', { bubbles: true }));
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(mockedClient.computeCombinedTiltWarning).toHaveBeenCalledTimes(1);
    expect(container.textContent).toContain('輪廓可能受仰拍影響');

    await act(async () => {
      root.unmount();
    });
  });
});
