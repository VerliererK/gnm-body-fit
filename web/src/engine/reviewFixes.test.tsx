import { StrictMode, act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ALL_SOLVER_WARNING_FLAGS, flagMessage } from '../data/i18n';
import { buildGlb } from './export';
import type { BodyModelData, ViewPhotoEntry } from './types';
import { resolveTorsoSlice } from './viewer3d';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const mockedClient = vi.hoisted(() => ({
  closeEngineWorkers: vi.fn(),
  computeCombinedTiltWarning: vi.fn(async () => null),
  decodeImageFile: vi.fn(),
  inspectPhotoCanvas: vi.fn(),
  isEnvironmentSupported: vi.fn(() => true),
  isSimdSupported: vi.fn(() => true),
  loadSampleViewCanvases: vi.fn(),
  observePhotoPair: vi.fn(async () => ({ flags: [], score: 1 })),
  profileView: vi.fn(),
  solveBodyFit: vi.fn(),
}));

vi.mock('./client', () => mockedClient);

import { CaptureScreen } from '../screens/CaptureScreen';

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
    id: 'test-model',
    sample: 'comfi',
    inputs: { height_cm: 177, weight_kg: 62, front: 'mask', side: 'mask' },
    glbBuffer: buildGlb(vertices, faces),
    values_cm: { chest: 97.77, waist: 78.27, hip: 96.96 },
    section_heights_cm: { waist: 100 },
    paths: {},
    lengths: {},
    torso: [
      { height_cm: 90.0, girth_cm: 92.0, width_cm: 32, depth_cm: 22, path_xz_m: [[-0.16, -0.11], [0.16, -0.11], [0.16, 0.11], [-0.16, 0.11]] },
      { height_cm: 90.5, girth_cm: 90.5, width_cm: 31.5, depth_cm: 21.5, path_xz_m: [[-0.15, -0.11], [0.15, -0.11], [0.15, 0.11], [-0.15, 0.11]] },
      { height_cm: 91.0, girth_cm: 88.0, width_cm: 30, depth_cm: 20, path_xz_m: [[-0.15, -0.1], [0.15, -0.1], [0.15, 0.1], [-0.15, 0.1]] },
    ],
    torsoEdgesBase64: '',
    bounds_cm: [90, 91],
    projection: null,
    diagnostics: { flags: [] },
  };
}

describe('P2-3: all 18 WASM solver warning flags and capture advice', () => {
  it('covers every warning flag listed in wasm/mesh.mjs in both zh-TW and en', () => {
    const wasmWarnings = [
      'small', 'cropped', 'edges', 'multiple', 'arms', 'raised', 'stance',
      'side_pose', 'side_gap', 'order', 'alignment', 'shape', 'unstable',
      'residual', 'limit', 'height', 'weight', 'conflict',
    ];
    expect(wasmWarnings).toHaveLength(18);
    expect([...ALL_SOLVER_WARNING_FLAGS]).toEqual(wasmWarnings);

    for (const code of wasmWarnings) {
      const zh = flagMessage(code, 'zh-TW');
      const en = flagMessage(code, 'en');
      expect(zh, `missing zh-TW message for ${code}`).toBeTruthy();
      expect(en, `missing en message for ${code}`).toBeTruthy();
    }

    // Verify actionable review suggestions exist for shape, unstable, conflict
    expect(flagMessage('shape', 'zh-TW')).toMatch(/複核|檢查/);
    expect(flagMessage('unstable', 'zh-TW')).toMatch(/複核|檢查|重拍|重新拍攝/);
    expect(flagMessage('conflict', 'zh-TW')).toMatch(/複核|檢查|重新拍攝/);

    // Verify capture quality prefixes & tilt warnings
    for (const code of ['front_head', 'side_feet', 'front_dark', 'tilt_high', 'tilt_low']) {
      expect(flagMessage(code, 'zh-TW')).toBeTruthy();
      expect(flagMessage(code, 'en')).toBeTruthy();
    }
  });
});

describe('P2-4: shared resolveTorsoSlice independent of 3D stage mount', () => {
  it('returns distinct updated heights and girths when slider moves', () => {
    const model = makeDummyModel();
    const rowA = resolveTorsoSlice(model, 90.0);
    const rowB = resolveTorsoSlice(model, 91.0);
    expect(rowA?.height_cm).toBe(90.0);
    expect(rowA?.girth_cm).toBe(92.0);
    expect(rowB?.height_cm).toBe(91.0);
    expect(rowB?.girth_cm).toBe(88.0);
    expect(rowB?.girth_cm).not.toBe(rowA?.girth_cm);
  });
});

describe('P2-5 & Round 2: CaptureScreen cancellation, StrictMode, and busy-state safety', () => {
  afterEach(() => {
    vi.clearAllMocks();
    document.body.innerHTML = '';
  });

  it('prevents delayed resolved sample fetch from triggering inspect, solve, or onSolved after Cancel', async () => {
    let resolveDelayed!: (v: { front: HTMLCanvasElement; side: HTMLCanvasElement; height_cm: number; weight_kg: number }) => void;
    let capturedSignal: AbortSignal | undefined;

    mockedClient.loadSampleViewCanvases.mockImplementation((_key: string, signal?: AbortSignal) => {
      capturedSignal = signal;
      return new Promise((resolve) => {
        resolveDelayed = resolve;
      });
    });

    const onSolved = vi.fn();
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CaptureScreen
          demoModel={null}
          theme="light"
          lang="zh-TW"
          initialSample="comfi"
          onToggleTheme={() => {}}
          onBack={() => {}}
          onSolved={onSolved}
        />,
      );
    });

    const cancelBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === '取消',
    );
    expect(cancelBtn).toBeTruthy();

    await act(async () => {
      cancelBtn!.click();
    });

    expect(capturedSignal?.aborted).toBe(true);
    expect(mockedClient.closeEngineWorkers).toHaveBeenCalled();

    const dummyCanvas = document.createElement('canvas');
    await act(async () => {
      resolveDelayed({ front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 });
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(mockedClient.inspectPhotoCanvas).not.toHaveBeenCalled();
    expect(mockedClient.solveBodyFit).not.toHaveBeenCalled();
    expect(onSolved).not.toHaveBeenCalled();

    await act(async () => {
      root.unmount();
    });
  });

  it('prevents a stale cancelled fetch from clearing progress of a newer sample load', async () => {
    const resolvers: Array<
      (v: { front: HTMLCanvasElement; side: HTMLCanvasElement; height_cm: number; weight_kg: number }) => void
    > = [];
    const signals: Array<AbortSignal | undefined> = [];

    mockedClient.loadSampleViewCanvases.mockImplementation((_key: string, signal?: AbortSignal) => {
      signals.push(signal);
      return new Promise((resolve) => {
        resolvers.push(resolve);
      });
    });

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CaptureScreen
          demoModel={null}
          theme="light"
          lang="zh-TW"
          initialSample="comfi"
          onToggleTheme={() => {}}
          onBack={() => {}}
          onSolved={vi.fn()}
        />,
      );
    });

    const cancelBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === '取消',
    );
    await act(async () => {
      cancelBtn!.click();
    });

    const bodymBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('BodyM'),
    );
    expect(bodymBtn).toBeTruthy();
    await act(async () => {
      bodymBtn!.click();
    });

    expect(signals).toHaveLength(2);
    expect(signals[0]?.aborted).toBe(true);
    expect(signals[1]?.aborted).toBe(false);

    const dummyCanvas = document.createElement('canvas');
    await act(async () => {
      resolvers[0]!({ front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 });
      await Promise.resolve();
      await Promise.resolve();
    });

    const busyBanner = container.querySelector('[role="status"]');
    expect(busyBanner?.textContent).toContain('BodyM');
    expect(mockedClient.inspectPhotoCanvas).not.toHaveBeenCalled();

    await act(async () => {
      root.unmount();
    });
  });

  it('runs COMFI auto-load cleanly once under <StrictMode> and still honors Cancel', async () => {
    const signals: Array<AbortSignal | undefined> = [];
    const resolvers: Array<
      (v: { front: HTMLCanvasElement; side: HTMLCanvasElement; height_cm: number; weight_kg: number }) => void
    > = [];
    mockedClient.loadSampleViewCanvases.mockImplementation((_key: string, signal?: AbortSignal) => {
      signals.push(signal);
      return new Promise((resolve) => {
        resolvers.push(resolve);
      });
    });
    mockedClient.inspectPhotoCanvas.mockImplementation(async (slot: 'front' | 'side') => makeDummyEntry(slot));
    const solvedModel = makeDummyModel();
    mockedClient.solveBodyFit.mockResolvedValue(solvedModel);

    const onSolved = vi.fn();
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <StrictMode>
          <CaptureScreen
            demoModel={null}
            theme="light"
            lang="zh-TW"
            initialSample="comfi"
            onToggleTheme={() => {}}
            onBack={() => {}}
            onSolved={onSolved}
          />
        </StrictMode>,
      );
    });

    // StrictMode ran mount -> cleanup (abort #1) -> remount (#2 active)
    expect(signals.length).toBe(2);
    expect(signals[0]?.aborted).toBe(true);
    expect(signals[1]?.aborted).toBe(false);

    const dummyCanvas = document.createElement('canvas');
    await act(async () => {
      // Resolve both: stale #1 must be ignored, only active #2 should complete once
      resolvers[0]!({ front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 });
      resolvers[1]!({ front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 });
      await new Promise((r) => setTimeout(r, 10));
    });

    expect(mockedClient.solveBodyFit).toHaveBeenCalledTimes(1);
    expect(onSolved).toHaveBeenCalledTimes(1);
    expect(onSolved).toHaveBeenCalledWith(solvedModel);

    await act(async () => {
      root.unmount();
    });
  });

  it('aborts cleanly when user clicks Cancel during <StrictMode> COMFI auto-load', async () => {
    const signals: Array<AbortSignal | undefined> = [];
    const resolvers: Array<
      (v: { front: HTMLCanvasElement; side: HTMLCanvasElement; height_cm: number; weight_kg: number }) => void
    > = [];
    mockedClient.loadSampleViewCanvases.mockImplementation((_key: string, signal?: AbortSignal) => {
      signals.push(signal);
      return new Promise((resolve) => {
        resolvers.push(resolve);
      });
    });

    const onSolved = vi.fn();
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <StrictMode>
          <CaptureScreen
            demoModel={null}
            theme="light"
            lang="zh-TW"
            initialSample="comfi"
            onToggleTheme={() => {}}
            onBack={() => {}}
            onSolved={onSolved}
          />
        </StrictMode>,
      );
    });

    expect(signals.length).toBe(2);
    expect(signals[1]?.aborted).toBe(false);

    const cancelBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === '取消',
    );
    expect(cancelBtn).toBeTruthy();

    await act(async () => {
      cancelBtn!.click();
    });

    expect(signals[1]?.aborted).toBe(true);
    const dummyCanvas = document.createElement('canvas');
    await act(async () => {
      resolvers[0]!({ front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 });
      resolvers[1]!({ front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 });
      await new Promise((r) => setTimeout(r, 10));
    });

    expect(mockedClient.inspectPhotoCanvas).not.toHaveBeenCalled();
    expect(mockedClient.solveBodyFit).not.toHaveBeenCalled();
    expect(onSolved).not.toHaveBeenCalled();

    await act(async () => {
      root.unmount();
    });
  });

  it('cancels an in-flight solve when user taps height/weight summary to edit inputs', async () => {
    const dummyCanvas = document.createElement('canvas');
    mockedClient.loadSampleViewCanvases.mockResolvedValue({
      front: dummyCanvas,
      side: dummyCanvas,
      height_cm: 177,
      weight_kg: 62,
    });
    mockedClient.inspectPhotoCanvas.mockImplementation(async (slot: 'front' | 'side') => makeDummyEntry(slot));

    let resolveSolve!: (m: BodyModelData) => void;
    mockedClient.solveBodyFit.mockImplementation(
      () =>
        new Promise<BodyModelData>((resolve) => {
          resolveSolve = resolve;
        }),
    );

    const onSolved = vi.fn();
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CaptureScreen
          demoModel={null}
          theme="light"
          lang="zh-TW"
          initialSample="comfi"
          onToggleTheme={() => {}}
          onBack={() => {}}
          onSolved={onSolved}
        />,
      );
      await new Promise((r) => setTimeout(r, 10));
    });

    // Solve is now pending; user clicks the height/weight summary button ("177 cm · 62 kg")
    const summaryBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('177 cm'),
    );
    expect(summaryBtn).toBeTruthy();

    await act(async () => {
      summaryBtn!.click();
    });

    // Busy banner must be cleared immediately and delayed solve must NOT trigger onSolved
    expect(container.querySelector('[role="status"]')).toBeNull();

    await act(async () => {
      resolveSolve(makeDummyModel());
      await new Promise((r) => setTimeout(r, 10));
    });

    expect(onSolved).not.toHaveBeenCalled();

    await act(async () => {
      root.unmount();
    });
  });

  it('clears busy state when removing photo 1 while photo 2 is being inspected', async () => {
    const dummyCanvas = document.createElement('canvas');
    mockedClient.decodeImageFile.mockResolvedValue(dummyCanvas);

    let resolveSide!: (e: ViewPhotoEntry) => void;
    mockedClient.inspectPhotoCanvas.mockImplementation((slot: 'front' | 'side') => {
      if (slot === 'front') return Promise.resolve(makeDummyEntry('front'));
      return new Promise<ViewPhotoEntry>((resolve) => {
        resolveSide = resolve;
      });
    });

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CaptureScreen
          demoModel={null}
          theme="light"
          lang="zh-TW"
          onToggleTheme={() => {}}
          onBack={() => {}}
          onSolved={vi.fn()}
        />,
      );
    });

    // Upload front photo first (completes immediately)
    const fileInputs = container.querySelectorAll('input[type="file"]');
    const frontFile = new File(['x'], 'front.png', { type: 'image/png' });
    const sideFile = new File(['y'], 'side.png', { type: 'image/png' });

    await act(async () => {
      Object.defineProperty(fileInputs[0]!, 'files', { value: [frontFile], configurable: true });
      fileInputs[0]!.dispatchEvent(new Event('change', { bubbles: true }));
      await new Promise((r) => setTimeout(r, 10));
    });

    // Start uploading side photo (stays pending & busy)
    await act(async () => {
      Object.defineProperty(fileInputs[1]!, 'files', { value: [sideFile], configurable: true });
      fileInputs[1]!.dispatchEvent(new Event('change', { bubbles: true }));
      await new Promise((r) => setTimeout(r, 10));
    });

    expect(container.querySelector('[role="status"]')?.textContent).toContain('側面');

    // User removes front photo while side photo is still processing
    const removeBtn = container.querySelector('button[aria-label="Remove photo"]') as HTMLButtonElement | null;
    expect(removeBtn).toBeTruthy();

    await act(async () => {
      removeBtn!.click();
      await new Promise((r) => setTimeout(r, 10));
    });

    // Busy indicator must be cleared (no stuck spinner!)
    expect(container.querySelector('[role="status"]')).toBeNull();

    // Delayed side photo resolution must be ignored
    await act(async () => {
      resolveSide(makeDummyEntry('side'));
      await new Promise((r) => setTimeout(r, 10));
    });

    expect(container.querySelector('button[aria-label="Remove photo"]')).toBeNull();
    expect(container.querySelector('[role="status"]')).toBeNull();

    await act(async () => {
      root.unmount();
    });
  });

  it('keeps BodyM photos and 174/56.7 solver inputs intact when cancelling a switch to COMFI mid-matting', async () => {
    const bodymFront = makeDummyEntry('front');
    const bodymSide = makeDummyEntry('side');
    const dummyCanvas = document.createElement('canvas');

    mockedClient.loadSampleViewCanvases.mockImplementation(async (key: 'bodym' | 'comfi') =>
      key === 'bodym'
        ? { front: dummyCanvas, side: dummyCanvas, height_cm: 174, weight_kg: 56.7 }
        : { front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 },
    );

    let callCount = 0;
    let resolveComfiSide!: (e: ViewPhotoEntry) => void;
    mockedClient.inspectPhotoCanvas.mockImplementation((slot: 'front' | 'side') => {
      callCount += 1;
      if (callCount === 1) return Promise.resolve(bodymFront);
      if (callCount === 2) return Promise.resolve(bodymSide);
      if (callCount === 3) return Promise.resolve(makeDummyEntry(slot));
      return new Promise<ViewPhotoEntry>((resolve) => {
        resolveComfiSide = resolve;
      });
    });
    mockedClient.solveBodyFit.mockResolvedValue(makeDummyModel());

    const onSolved = vi.fn();
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CaptureScreen
          demoModel={null}
          theme="light"
          lang="zh-TW"
          onToggleTheme={() => {}}
          onBack={() => {}}
          onSolved={onSolved}
        />,
      );
    });

    // 1. Load BodyM manually
    const bodymBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('BodyM'),
    );
    await act(async () => {
      bodymBtn!.click();
      await new Promise((r) => setTimeout(r, 15));
    });
    expect(container.textContent).toContain('174 cm');
    expect(container.textContent).toContain('56.7 kg');

    // 2. Tap height/weight summary -> return to basics -> choose COMFI
    const summaryBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('174 cm'),
    );
    await act(async () => {
      summaryBtn!.click();
    });

    const comfiBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('COMFI'),
    );
    await act(async () => {
      comfiBtn!.click();
      await new Promise((r) => setTimeout(r, 15));
    });

    // 3. Cancel while COMFI side view is still matting
    const cancelBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === '取消',
    );
    expect(cancelBtn).toBeTruthy();
    await act(async () => {
      cancelBtn!.click();
      resolveComfiSide(makeDummyEntry('side'));
      await new Promise((r) => setTimeout(r, 15));
    });

    // Summary must still show BodyM's 174 cm / 56.7 kg (NOT 177 / 62!)
    expect(container.textContent).toContain('174 cm');
    expect(container.textContent).toContain('56.7 kg');
    expect(container.textContent).not.toContain('177 cm');

    // 4. Build model -> solver must receive BodyM photos + 174 / 56.7 / 'bodym'
    const buildBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('建立 3D 身形'),
    );
    expect(buildBtn).toBeTruthy();
    await act(async () => {
      buildBtn!.click();
      await new Promise((r) => setTimeout(r, 15));
    });

    expect(mockedClient.solveBodyFit).toHaveBeenCalledTimes(1);
    const [viewsArg, hArg, wArg, sampleArg] = mockedClient.solveBodyFit.mock.calls[0]!;
    expect(viewsArg.front).toBe(bodymFront);
    expect(viewsArg.side).toBe(bodymSide);
    expect(hArg).toBe(174);
    expect(wArg).toBe(56.7);
    expect(sampleArg).toBe('bodym');

    await act(async () => {
      root.unmount();
    });
  });

  it('keeps BodyM intact if COMFI side inspect fails, then swaps atomically to COMFI on successful retry', async () => {
    const bodymFront = makeDummyEntry('front');
    const bodymSide = makeDummyEntry('side');
    const comfiFront = makeDummyEntry('front');
    const comfiSide = makeDummyEntry('side');
    const dummyCanvas = document.createElement('canvas');

    mockedClient.loadSampleViewCanvases.mockImplementation(async (key: 'bodym' | 'comfi') =>
      key === 'bodym'
        ? { front: dummyCanvas, side: dummyCanvas, height_cm: 174, weight_kg: 56.7 }
        : { front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 },
    );

    let callCount = 0;
    mockedClient.inspectPhotoCanvas.mockImplementation((slot: 'front' | 'side') => {
      callCount += 1;
      if (callCount === 1) return Promise.resolve(bodymFront);
      if (callCount === 2) return Promise.resolve(bodymSide);
      if (callCount === 3) return Promise.resolve(makeDummyEntry(slot)); // COMFI front ok
      if (callCount === 4) return Promise.reject(Object.assign(new Error('boom'), { code: 'runtime' })); // COMFI side fails!
      if (callCount === 5) return Promise.resolve(comfiFront);
      return Promise.resolve(comfiSide);
    });
    mockedClient.solveBodyFit.mockResolvedValue(makeDummyModel());

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CaptureScreen
          demoModel={null}
          theme="light"
          lang="zh-TW"
          onToggleTheme={() => {}}
          onBack={() => {}}
          onSolved={vi.fn()}
        />,
      );
    });

    // 1. Load BodyM
    const bodymBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('BodyM'),
    );
    await act(async () => {
      bodymBtn!.click();
      await new Promise((r) => setTimeout(r, 15));
    });

    // 2. Return to basics and attempt COMFI switch (2nd photo fails)
    const summary1 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('174 cm'),
    );
    await act(async () => {
      summary1!.click();
    });
    const comfiBtn1 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('COMFI'),
    );
    await act(async () => {
      comfiBtn1!.click();
      await new Promise((r) => setTimeout(r, 15));
    });

    // BodyM photos & 174 / 56.7 must still be intact
    expect(container.textContent).toContain('174 cm');
    expect(container.textContent).toContain('56.7 kg');
    expect(container.textContent).not.toContain('177 cm');

    const buildAfterFail = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('建立 3D 身形'),
    );
    await act(async () => {
      buildAfterFail!.click();
      await new Promise((r) => setTimeout(r, 15));
    });
    expect(mockedClient.solveBodyFit).toHaveBeenCalledTimes(1);
    expect(mockedClient.solveBodyFit.mock.calls[0]!.slice(0, 4)).toEqual([
      { front: bodymFront, side: bodymSide },
      174,
      56.7,
      'bodym',
    ]);

    // 3. Retry COMFI switch -> succeeds atomically
    const summary2 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('174 cm'),
    );
    await act(async () => {
      summary2!.click();
    });
    const comfiBtn2 = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('COMFI'),
    );
    await act(async () => {
      comfiBtn2!.click();
      await new Promise((r) => setTimeout(r, 15));
    });

    expect(container.textContent).toContain('177 cm');
    expect(container.textContent).toContain('62 kg');

    const buildAfterSuccess = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('建立 3D 身形'),
    );
    await act(async () => {
      buildAfterSuccess!.click();
      await new Promise((r) => setTimeout(r, 15));
    });
    expect(mockedClient.solveBodyFit).toHaveBeenCalledTimes(2);
    expect(mockedClient.solveBodyFit.mock.calls[1]!.slice(0, 4)).toEqual([
      { front: comfiFront, side: comfiSide },
      177,
      62,
      'comfi',
    ]);

    await act(async () => {
      root.unmount();
    });
  });
});
