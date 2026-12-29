// Numeric pre/post-processing shared by the photo worker and the parity tests.
// See gnm_photos.py. Work on upright RGBA pixels and retain no image metadata.
const f32 = Math.fround;
const roundEven = x => {
    const n = Math.floor(x);
    return x - n === 0.5 ? n + (n % 2) : Math.round(x);
};

function luminance(rgba, i) {
    return (19595 * rgba[i] + 38470 * rgba[i + 1] + 7471 * rgba[i + 2] + 32768) >>> 16;
}

// A covered lens can produce a confident-looking outline. Assess the whole
// input to each check, never a face or body region. Skip preview padding.
export function lightingIssue({data,width,height}, contentWidth = width) {
    const left = Math.max(0, Math.floor((width-contentWidth)/2));
    const right = Math.min(width, left+contentWidth);
    const levels = new Uint32Array(256);
    // Sample about 65k points on a full photo, all pixels of a live preview.
    const step = Math.max(1, Math.ceil(Math.max(width,height)/256));
    let count = 0;
    for (let y=0; y<height; y+=step) {
        for (let x=left; x<right; x+=step) {
            levels[luminance(data,4*(y*width+x))]++;
            count++;
        }
    }
    if (!count) return null;
    // Ignore sparse highlights and sensor noise. Only flag very extreme
    // exposure or an almost featureless image, not ordinary backlighting.
    const trim = count * .005;
    let low = 0, high = 255;
    let below = 0, above = 0;
    while (below+levels[low]<=trim) below+=levels[low++];
    while (above+levels[high]<=trim) above+=levels[high--];
    if (high<32) return 'dark';
    if (low>223) return 'bright';
    if (high-low<8) return 'flat';
    return null;
}

// A sample may miss details or two colours with equal luminance. Only skip
// background removal if every pixel is identical and opaque.
export function solidColour({data}) {
    if (data[3]!==255) return false;
    for (let i=4; i<data.length; i+=4) {
        if (data[i]!==data[0] || data[i+1]!==data[1] || data[i+2]!==data[2] || data[i+3]!==255)
            return false;
    }
    return true;
}

export function directMask({ data, width, height }, mode = 'auto') {
    if (mode === 'photo') return null;
    const size = width * height;
    const pixels = new Uint8Array(size);
    let transparent = false, extremes = 0, peak = 0;
    for (let i = 0; i < size; i++) {
        if (data[i * 4 + 3] < 32) transparent = true;
        const gray = luminance(data, i * 4);
        pixels[i] = gray;
        if (gray < 4 || gray > 251) extremes++;
        if (gray > peak) peak = gray;
    }
    if (mode === 'auto' && transparent) {
        for (let i = 0; i < size; i++) pixels[i] = Number(data[4 * i + 3] >= 128);
        return { mask: pixels, source: 'alpha' };
    }
    if (mode === 'auto' && extremes <= size * 0.982) return null;
    if (peak === 1) for (let i = 0; i < size; i++) pixels[i] *= 255;
    const border = new Uint8Array(2 * (width + height));
    border.set(pixels.subarray(0, width));
    border.set(pixels.subarray(size - width), width);
    for (let y = 0; y < height; y++) {
        border[2 * (width + y)] = pixels[width * y];
        border[2 * (width + y) + 1] = pixels[width * (y + 1) - 1];
    }
    border.sort();
    const invert = border[width + height] + border[width + height - 1] > 254;
    for (let i = 0; i < size; i++) pixels[i] = Number(invert ? pixels[i] <= 127 : pixels[i] >= 128);
    return { mask: pixels, source: 'mask' };
}

// Separable resampling with Pillow's pixel centres, border renormalisation,
// 22-bit coefficients and rounding between passes. Canvas filters differ
// across browsers, enough to change a thin gap between an arm and the waist.
const UNIT = 2 ** 22;
function lanczos(x) {
    if (x === 0) return 1;
    if (Math.abs(x) >= 3) return 0;
    const t = x * Math.PI;
    return Math.sin(t) * Math.sin(t / 3) / (t * (t / 3));
}
function kernel(size, count, radius) {
    const scale = size / count;
    const width = Math.max(1, scale);
    const support = radius * width;
    return Array.from({length: count}, (_, i) => {
        const centre = (i + 0.5) * scale;
        const first = Math.max(0, Math.floor(centre - support + 0.5));
        const end = Math.min(size, Math.floor(centre + support + 0.5));
        const weights = new Float64Array(end - first);
        let sum = 0;
        for (let j = first; j < end; j++) {
            const d = (j - centre + 0.5) / width;
            const k = radius === 1 ? Math.max(0, 1 - Math.abs(d)) : lanczos(d);
            weights[j - first] = k;
            sum += k;
        }
        const coeff = Int32Array.from(weights, k => Math.trunc(k * UNIT / sum + Math.sign(k) * 0.5));
        return { first, coeff };
    });
}
function value(sum) {
    // Lanczos can overshoot the byte range in either direction.
    return Math.min(255, Math.max(0, Math.floor(sum / UNIT)));
}

export function resize(data, w, h, width, height, rgb) {
    const channels = rgb ? 3 : 1;
    const stride = rgb ? 4 : 1;
    const xTable = kernel(w, width, rgb ? 3 : 1);
    const yTable = kernel(h, height, rgb ? 3 : 1);
    const rows = new Uint8Array(width * channels * h);
    for (let y = 0; y < h; y++) {
        for (let x = 0; x < width; x++) {
            const { first, coeff } = xTable[x];
            const start = (y * w + first) * stride;
            const dst = (y * width + x) * channels;
            for (let k = 0; k < channels; k++) {
                let sum = UNIT / 2;
                for (let i = 0; i < coeff.length; i++) sum += data[start + k + i * stride] * coeff[i];
                rows[dst + k] = value(sum);
            }
        }
    }
    const output = new Uint8Array(width * channels * height);
    const step = width * channels;
    for (let y = 0; y < height; y++) {
        const { first, coeff } = yTable[y];
        for (let x = 0; x < step; x++) {
            let sum = UNIT / 2;
            for (let i = 0; i < coeff.length; i++) sum += rows[(first + i) * step + x] * coeff[i];
            output[y * step + x] = value(sum);
        }
    }
    return output;
}

export function modelInput({ data, width: w, height: h }, longSide = 960) {
    const scale = Math.min(longSide / Math.max(w, h), longSide * 2 / 3 / Math.min(w, h));
    const multiple = v => Math.max(32, roundEven(v * scale / 32) * 32);
    const width = multiple(w), height = multiple(h);
    const rgb = resize(data, w, h, width, height, true);
    const n = width * height;
    const input = new Float32Array(3 * n);
    for (let i = 0; i < n; i++) {
        for (let k = 0; k < 3; k++) input[k * n + i] = f32(rgb[3 * i + k] / 127.5) - 1;
    }
    return { input, dims: [1, 3, height, width] };
}

// scipy.ndimage.uniform_filter(size=5, mode='reflect') uses a float32
// intermediate after each axis. The caller reuses temporary buffers.
function box(data, tmp, width, height) {
    const end = width * (height - 1);
    for (let y = 0; y < height; y++) {
        const offset = y * width;
        const a = y < 2 ? (1 - y) * width : offset - 2 * width;
        const b = Math.max(0, offset - width);
        const c = Math.min(end, offset + width);
        const d = y >= height - 2 ? 2 * end - offset - width : offset + 2 * width;
        for (let x = 0; x < width; x++) {
            tmp[offset + x] = (data[a + x] + data[b + x] + data[offset + x] + data[c + x] + data[d + x]) / 5;
        }
    }
    for (let i = 0; i <= end; i += width) {
        const last = i + width - 1;
        for (let j = i; j <= last; j++) {
            const a = j < i + 2 ? 2 * i - j + 1 : j - 2;
            const d = j >= last - 1 ? 2 * last - j - 1 : j + 2;
            data[j] = (tmp[a] + tmp[Math.max(i, j - 1)] + tmp[j] + tmp[Math.min(last, j + 1)] + tmp[d]) / 5;
        }
    }
}

function guided(matte, { data, width, height }) {
    const n = matte.length;
    const mean = new Float32Array(n);
    const mu = new Float32Array(n);
    const variance = new Float32Array(n);
    const slope = new Float32Array(n);
    const tmp = new Float32Array(n);
    for (let i = 0; i < n; i++) {
        const light = f32(luminance(data, i * 4) / 255);
        const alpha = f32(matte[i] / 255);
        mean[i] = alpha;
        mu[i] = light;
        variance[i] = light * light;
        slope[i] = alpha * light;
    }
    for (const buffer of [mean, mu, variance, slope]) box(buffer, tmp, width, height);
    for (let i = 0; i < n; i++) {
        const v = f32(variance[i] - f32(mu[i] * mu[i]));
        slope[i] = f32(slope[i] - f32(mu[i] * mean[i])) / f32(v + f32(0.005));
        mean[i] -= f32(slope[i] * mu[i]);
    }
    box(mean, tmp, width, height);
    box(slope, tmp, width, height);
    for (let i = 0; i < n; i++) {
        const light = f32(luminance(data, i * 4) / 255);
        mean[i] = Math.min(1, Math.max(0, f32(mean[i] + f32(slope[i] * light))));
    }
    return mean;
}

export function resolutionCurve(side) {
    const blend = Math.min(1, Math.max(0, (side - 640) / 320));
    const threshold = 0.15 + 0.08 * Math.min(1, Math.max(0, (480 - side) / 160)) + 0.2 * blend;
    return { blend, threshold: f32(threshold) };
}

export function matteMask(image, alpha, dims) {
    const { width, height } = image;
    const [, , h, w] = dims;
    if (alpha.length !== w * h) throw Error('Unexpected matte dimensions');
    const raw = new Uint8Array(alpha.length);
    for (let i = 0; i < raw.length; i++) {
        if (!Number.isFinite(alpha[i])) throw Error('Non-finite matte');
        raw[i] = roundEven(f32(Math.min(1, Math.max(0, alpha[i])) * 255));
    }
    const matte = resize(raw, w, h, width, height, false);
    const { blend, threshold } = resolutionCurve(Math.max(width, height));
    const refined = blend ? guided(matte, image) : null;
    const mask = new Uint8Array(width * height);
    for (let i = 0; i < mask.length; i++) {
        const a = f32(matte[i] / 255);
        const result = !blend ? a : f32(f32(f32(1 - blend) * a) + f32(f32(blend) * refined[i]));
        mask[i] = Number(result >= threshold);
    }
    return { mask, source: 'ppmattingv2' };
}
