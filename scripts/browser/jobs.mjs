import { previewInput } from './pose.mjs';

class Jobs {
    constructor(module) {
        this.url = new URL(module, import.meta.url);
        this.nextId = 0;
        this.pending = new Map();
    }
    run(command, data, progress = () => {}, transfers = []) {
        return new Promise((resolve, reject) => {
            if (!this.worker) {
                const worker = new Worker(this.url, { type: 'module' });
                this.worker = worker;
                worker.onmessage = ({ data: event }) => {
                    const job = this.pending.get(event.id);
                    if (!job) return;
                    if (event.progress) return job.progress(event.progress);
                    this.pending.delete(event.id);
                    if (event.error) job.reject(Object.assign(Error(event.error), { code: event.error }));
                    else job.resolve(event.result);
                };
                worker.onerror = () => {
                    if (this.worker === worker) this.stop('worker');
                };
            }
            const id = ++this.nextId;
            this.pending.set(id, { resolve, reject, progress });
            try {
                this.worker.postMessage({ id, command, data }, transfers);
            } catch (error) {
                this.pending.delete(id);
                reject(error);
            }
        });
    }
    stop(code = 'cancelled') {
        this.worker?.terminate();
        this.worker = null;
        for (const { reject } of this.pending.values()) reject(Object.assign(Error(code), { code }));
        this.pending.clear();
    }
}

const photo = new Jobs('./photo.mjs');
const fit = new Jobs('./fit.mjs');

export function closeJobs() {
    photo.stop();
    fit.stop();
}

export function frame(source, limit = 1800, zoom = 1) {
    const w = source.videoWidth || source.naturalWidth || source.width;
    const h = source.videoHeight || source.naturalHeight || source.height;
    if (!w || !h || Math.min(w, h) < 48 || w * h > 50000000)
        throw Object.assign(Error('size'), { code: 'size' });
    // Digital framing uses the original central pixels, without upscaling.
    const scale = Math.min(limit / w, limit / h, 1 / zoom);
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    ctx.imageSmoothingQuality = 'high';
    const sw=w/zoom, sh=h/zoom;
    ctx.drawImage(source, (w-sw)/2, (h-sh)/2, sw, sh, 0, 0, canvas.width, canvas.height);
    return canvas;
}

export async function decode(file) {
    if (file.size > 50 * 1024 * 1024) throw Object.assign(Error('size'), { code: 'size' });
    const url = URL.createObjectURL(file);
    try {
        // Native <img> applies the EXIF orientation. Discard the original
        // bytes, filename and metadata after copying the first frame.
        const img = new Image();
        img.src = url;
        await img.decode();
        return frame(img);
    } catch (err) {
        if (err.code === 'size') throw err;
        throw Object.assign(Error('decode'), { code: 'decode' });
    } finally {
        URL.revokeObjectURL(url);
    }
}

export async function segment(canvas, progress) {
    const image = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height);
    try {
        return await photo.run('segment', { image }, progress, [image.data.buffer]);
    } catch (error) {
        if (error.code !== 'cancelled') photo.stop();
        throw error;
    }
}

function input(view) {
    return { width: view.canvas.width, height: view.canvas.height, mask: view.mask };
}

export function profile(view, entry, progress) {
    return fit.run('profile', { view, ...input(entry) }, progress);
}

// A live preview may be cancelled while inference is still in progress.
// Dispose both workers, including their frame buffers and pending downloads.
export function previewJobs() {
    if (!photo.pending.size) photo.stop();
    const images = new Jobs('./photo.mjs'), shapes = new Jobs('./fit.mjs');
    let active = true;
    return {
        prepare(progress) {
            // Warm both workers before sampling. A person may have crossed
            // the room by the time the first download finishes.
            return Promise.all([images.run('prepare',{},progress),shapes.run('prepare',{})]);
        },
        async analyze(view, canvas, progress) {
            const {image,width,height} = previewInput(canvas);
            const {mask,pose} = await images.run('preview',{image,width},progress,[image.data.buffer]);
            if (!active) throw Object.assign(Error('cancelled'),{code:'cancelled'});
            const p = await shapes.run('preview',{view,width,height,mask},progress,[mask.buffer]);
            return {p,pose,width,height};
        },
        stop() {
            active = false;
            images.stop();
            shapes.stop();
        },
    };
}

export function checkPair(views) {
    return fit.run('observe', { front: input(views.front), side: input(views.side) });
}

export function solve(views, height, weight, progress) {
    // Release ONNX memory before allocating the 52 MB GNM basis.
    photo.stop();
    return fit.run('solve', { front: input(views.front), side: input(views.side), height, weight }, progress);
}
