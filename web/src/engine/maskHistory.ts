/**
 * 1-bit-per-pixel binary mask history with 12-step undo/redo and round brush rasterizer.
 * Direct typed port of scripts/browser/mask.mjs so edits stay source-resolution exact.
 */
function packBits(pixels: Uint8Array): Uint8Array {
  const bytes = new Uint8Array(Math.ceil(pixels.length / 8));
  for (let i = 0; i < pixels.length; i++) {
    if (pixels[i]) bytes[i >> 3]! |= 1 << (i & 7);
  }
  return bytes;
}

export function identicalMasks(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

export interface DirtyRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

export class MaskHistory {
  readonly width: number;
  readonly height: number;
  private bits: Uint8Array;
  private before: Uint8Array | null = null;
  private past: Uint8Array[] = [];
  private future: Uint8Array[] = [];

  constructor(pixels: Uint8Array, width: number, height: number) {
    if (pixels.length !== width * height) {
      throw new RangeError('Invalid mask dimensions');
    }
    this.width = width;
    this.height = height;
    this.bits = packBits(pixels);
  }

  get canUndo(): boolean {
    return this.past.length > 0;
  }

  get canRedo(): boolean {
    return this.future.length > 0;
  }

  pixel(i: number): number {
    return (this.bits[i >> 3]! >> (i & 7)) & 1;
  }

  pixels(): Uint8Array {
    const result = new Uint8Array(this.width * this.height);
    for (let i = 0; i < result.length; i++) {
      result[i] = this.pixel(i);
    }
    return result;
  }

  draw(
    from: { x: number; y: number },
    to: { x: number; y: number },
    diameter: number,
    keep: boolean,
  ): DirtyRect | null {
    const ax = Math.floor(from.x);
    const ay = Math.floor(from.y);
    const bx = Math.floor(to.x);
    const by = Math.floor(to.y);
    const dx = bx - ax;
    const dy = by - ay;
    const length2 = dx * dx + dy * dy;
    const radius = Math.max(1, diameter) / 2;
    const left = Math.max(0, Math.ceil(Math.min(ax, bx) - radius));
    const top = Math.max(0, Math.ceil(Math.min(ay, by) - radius));
    const right = Math.min(this.width - 1, Math.floor(Math.max(ax, bx) + radius));
    const bottom = Math.min(this.height - 1, Math.floor(Math.max(ay, by) + radius));
    const targetBit = keep ? 1 : 0;
    let changed = false;

    for (let y = top; y <= bottom; y++) {
      for (let x = left; x <= right; x++) {
        const fraction = length2 ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / length2)) : 0;
        const u = x - ax - fraction * dx;
        const v = y - ay - fraction * dy;
        if (u * u + v * v > radius * radius) continue;
        const i = y * this.width + x;
        if (this.pixel(i) === targetBit) continue;
        if (!this.before) this.before = this.bits.slice();
        this.bits[i >> 3]! ^= 1 << (i & 7);
        changed = true;
      }
    }
    return changed ? { left, top, width: right - left + 1, height: bottom - top + 1 } : null;
  }

  finish(commit = true): void {
    if (!this.before) return;
    if (commit) {
      this.past.push(this.before);
      if (this.past.length > 12) this.past.shift();
      this.future.length = 0;
    } else {
      this.bits = this.before;
    }
    this.before = null;
  }

  replace(pixels: Uint8Array): void {
    const next = packBits(pixels);
    if (identicalMasks(this.bits, next)) return;
    this.before = this.bits;
    this.bits = next;
    this.finish(true);
  }

  undo(): void {
    if (!this.canUndo) return;
    this.future.push(this.bits);
    this.bits = this.past.pop()!;
  }

  redo(): void {
    if (!this.canRedo) return;
    this.past.push(this.bits);
    this.bits = this.future.pop()!;
  }
}
