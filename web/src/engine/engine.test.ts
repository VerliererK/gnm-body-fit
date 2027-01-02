import { describe, expect, it } from 'vitest';
import { buildGlb, parseGlbGeometry } from './export';
import { identicalMasks, MaskHistory } from './maskHistory';
import { computeTorsoSlice } from './viewer3d';

describe('MaskHistory', () => {
  it('supports drawing, 12-step undo cap, redo, and replace', () => {
    const init = new Uint8Array(20 * 20);
    const hist = new MaskHistory(init, 20, 20);
    expect(hist.canUndo).toBe(false);
    expect(hist.canRedo).toBe(false);

    for (let i = 0; i < 15; i++) {
      hist.draw({ x: 2 + i, y: 10 }, { x: 2 + i, y: 10 }, 2, true);
      hist.finish(true);
    }
    expect(hist.canUndo).toBe(true);
    let undoCount = 0;
    while (hist.canUndo) {
      hist.undo();
      undoCount++;
    }
    expect(undoCount).toBe(12);
    expect(hist.canRedo).toBe(true);
    hist.redo();
    expect(hist.canUndo).toBe(true);

    hist.replace(init);
    expect(identicalMasks(hist.pixels(), init)).toBe(true);
  });
});

describe('GLB build/parse roundtrip', () => {
  it('encodes and decodes triangle mesh bounds accurately', () => {
    const verts = new Float32Array([0, 0, 0, 1, 0, 0, 0, 2, 0]);
    const faces = new Uint16Array([0, 1, 2]);
    const buf = buildGlb(verts, faces);
    const parsed = parseGlbGeometry(buf);
    expect(parsed.positions.length).toBe(9);
    expect(parsed.indices.length).toBe(3);
    expect(parsed.width).toBeCloseTo(1, 5);
    expect(parsed.height).toBeCloseTo(2, 5);
  });
});

describe('computeTorsoSlice', () => {
  it('computes exact perimeter, width, and depth for a unit box prism', () => {
    // 0.30m x 0.20m rectangular prism spanning y=0..1m
    const positions = new Float32Array([
      -0.15, 0, -0.1,  0.15, 0, -0.1,  0.15, 0, 0.1,  -0.15, 0, 0.1,
      -0.15, 1, -0.1,  0.15, 1, -0.1,  0.15, 1, 0.1,  -0.15, 1, 0.1,
    ]);
    const edges = new Uint16Array([0, 4, 1, 5, 2, 6, 3, 7]);
    const row = computeTorsoSlice(positions, edges, 50);
    expect(row).not.toBeNull();
    expect(row!.girth_cm).toBeCloseTo(100, 3); // 2 * (30 + 20)
    expect(row!.width_cm).toBeCloseTo(30, 3);
    expect(row!.depth_cm).toBeCloseTo(20, 3);
  });
});
