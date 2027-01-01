import { act } from 'react';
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
    const vertices = new Float32Array([
      -0.15, 0.8, -0.1, 0.15, 0.8, -0.1, 0.15, 0.8, 0.1, -0.15, 0.8, 0.1,
      -0.2, 1.3, -0.14, 0.2, 1.3, -0.14, 0.2, 1.3, 0.14, -0.2, 1.3, 0.14,
    ]);
    const faces = new Uint16Array([0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7]);
    const glbBuffer = buildGlb(vertices, faces);
    const model: BodyModelData = {
      id: 'test-model',
      sample: null,
      inputs: { height_cm: 175, weight_kg: 65, front: 'mask', side: 'mask' },
      glbBuffer,
      values_cm: { chest: 96, waist: 78, hip: 95 },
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

    const rowA = resolveTorsoSlice(model, 90.0);
    const rowB = resolveTorsoSlice(model, 91.0);
    expect(rowA?.height_cm).toBe(90.0);
    expect(rowA?.girth_cm).toBe(92.0);
    expect(rowB?.height_cm).toBe(91.0);
    expect(rowB?.girth_cm).toBe(88.0);
    expect(rowB?.girth_cm).not.toBe(rowA?.girth_cm);
  });
});

describe('P2-5: CaptureScreen cancels in-flight sample loading cleanly', () => {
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

    // Busy indicator should be visible with Cancel button while COMFI fetch is pending
    const cancelBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === '取消',
    );
    expect(cancelBtn).toBeTruthy();

    // User cancels while sample fetch is still pending
    await act(async () => {
      cancelBtn!.click();
    });

    expect(capturedSignal?.aborted).toBe(true);
    expect(mockedClient.closeEngineWorkers).toHaveBeenCalled();

    // Now simulate delayed stale promise resolving anyway after cancellation
    const dummyCanvas = document.createElement('canvas');
    await act(async () => {
      resolveDelayed({ front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 });
      await Promise.resolve();
      await Promise.resolve();
    });

    // Stale continuation must NEVER start inspection, fitting, or navigation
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

    // Cancel first COMFI load
    const cancelBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === '取消',
    );
    await act(async () => {
      cancelBtn!.click();
    });

    // Start a second sample load (BodyM)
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

    // Resolve stale first request -> must NOT clear the active BodyM busy status!
    const dummyCanvas = document.createElement('canvas');
    await act(async () => {
      resolvers[0]!({ front: dummyCanvas, side: dummyCanvas, height_cm: 177, weight_kg: 62 });
      await Promise.resolve();
      await Promise.resolve();
    });

    const busyBanner = container.querySelector('[role="status"]');
    expect(busyBanner?.textContent).toContain('BodyM');
    expect(mockedClient.inspectPhotoCanvas).not.toHaveBeenCalled();

    // Ensure ViewPhotoEntry type remains usable without unused import warnings
    const _unusedTypeCheck: ViewPhotoEntry | null = null;
    expect(_unusedTypeCheck).toBeNull();

    await act(async () => {
      root.unmount();
    });
  });
});
