// Module-worker utilities. All fetch targets come from the build manifest.
import { assets } from './assets.mjs';

export function issue(code) {
    return Object.assign(new Error(code), { code });
}

export async function asset(name, progress, verify = true, timeoutMs = 45000) {
    const { url, bytes, sha256 } = assets[name];
    const signal = new AbortController();
    let timeout;
    const reset = () => {
        clearTimeout(timeout);
        timeout = setTimeout(() => signal.abort(), timeoutMs);
    };
    try {
        reset();
        progress(name, 0, bytes);
        const response = await fetch(new URL(url, import.meta.url), {
            mode: 'same-origin', credentials: 'omit', referrerPolicy: 'no-referrer', signal: signal.signal,
        });
        if (!response.ok || !response.body) throw issue('network');
        const reader = response.body.getReader();
        const result = new Uint8Array(bytes);
        let n = 0, tick = 0;
        while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            if (n + value.byteLength > bytes) throw issue('integrity');
            result.set(value, n);
            n += value.byteLength;
            reset();
            if (performance.now() - tick > 100 || n === bytes) {
                progress(name, n, bytes);
                tick = performance.now();
            }
        }
        if (n !== bytes) throw issue('integrity');
        if (verify) {
            const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', result));
            if (Array.from(digest, b => b.toString(16).padStart(2, '0')).join('') !== sha256)
                throw issue('integrity');
        }
        return result;
    } catch (err) {
        signal.abort();
        if (err.code === 'integrity') throw err;
        throw issue('network');
    } finally {
        clearTimeout(timeout);
    }
}

export function serve(handle) {
    // Process one job at a time. The GNM instance holds one front/side pair.
    let ready = Promise.resolve();
    self.onmessage = event => {
        const { id, command, data } = event.data;
        const progress = (step, bytes, total) => self.postMessage({ id, progress: { step, bytes, total } });
        ready = ready.then(async () => {
            try {
                const [result, buffers = []] = await handle(command, data, progress);
                self.postMessage({ id, result }, buffers);
            } catch (err) {
                const code = typeof err.code === 'string' ? err.code : 'runtime';
                self.postMessage({ id, error: code });
            }
        });
    };
}
