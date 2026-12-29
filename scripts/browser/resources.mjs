// Pages and inference workers use the same verified public assets. Keep model
// downloads out of the service worker so there is only one stream to cancel,
// one byte buffer to fill, and one SHA-256 check before use and storage.
import { assets } from './assets.mjs';
import { simd } from './support.mjs';

export function issue(code) {
    return Object.assign(new Error(code), { code });
}

const root = new URL('./', import.meta.url);
const key = 'gnm-body-fit:' + root.pathname + ':models';
const locationFor = name => new URL(assets[name].url, root).href;
const cancelled = signal => {
    if (signal?.aborted) throw issue('cancelled');
};

export async function modelCache() {
    try { return await caches.open(key); }
    catch { return null; } // Storage is optional for online use.
}

async function verify(data, sha256) {
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', data));
    if (Array.from(hash, b=>b.toString(16).padStart(2,'0')).join('') !== sha256)
        throw issue('integrity');
}

async function read(name, stored, { signal, progress, timeoutMs = 45000, install, scratch }) {
    const { bytes, sha256 } = assets[name];
    const control = new AbortController();
    let reader, timer;
    const stop = () => {
        control.abort();
        reader?.cancel().catch(()=>{});
    };
    const reset = () => {
        clearTimeout(timer);
        timer = setTimeout(stop,timeoutMs);
    };
    cancelled(signal);
    signal?.addEventListener('abort',stop,{once:true});
    try {
        progress?.(name,0,bytes);
        reset();
        const response = stored || await fetch(locationFor(name), {
            mode:'same-origin', credentials:'omit', referrerPolicy:'no-referrer',
            cache:'no-store', signal:control.signal,
        });
        if (!response.ok || !response.body) throw issue('network');
        reader = response.body.getReader();
        let data, result;
        async function readInto(target) {
            data = target;
            let n = 0, tick = 0;
            while (true) {
                const { value, done } = await reader.read();
                if (control.signal.aborted) throw issue('network');
                if (done) break;
                if (n + value.byteLength > bytes) throw issue('integrity');
                data.set(value,n);
                n += value.byteLength;
                reset();
                if (progress && (performance.now() - tick > 100 || n === bytes)) {
                    progress(name,n,bytes);
                    tick = performance.now();
                }
            }
            clearTimeout(timer);
            if (n !== bytes) throw issue('integrity');
            return n;
        }
        if (install) {
            // The mesh loader supplies the final WASM view and verifies the
            // digest there. No staging buffer or second digest is needed.
            result = await install({ byteLength:bytes, readInto },sha256);
        } else {
            await readInto(scratch ? scratch.subarray(0,bytes) : new Uint8Array(bytes));
            await verify(data,sha256);
        }
        cancelled(signal);
        return { data, result };
    } catch (err) {
        stop();
        cancelled(signal);
        if (typeof err.code === 'string') throw err;
        if (err instanceof TypeError || err.name==='AbortError') throw issue('network');
        throw err;
    } finally {
        clearTimeout(timer);
        signal?.removeEventListener('abort',stop);
    }
}

async function cached(cache,name,options) {
    if (!cache) return;
    const url = locationFor(name);
    try {
        const response = await cache.match(url);
        if (response) return await read(name,response,options);
    } catch (err) {
        cancelled(options.signal);
        if (err.code === 'integrity') await cache.delete(url).catch(()=>{});
        else if (options.required || err.code !== 'network' && !(err instanceof DOMException)) throw err;
    }
}

// An offline panel can reuse one temporary allocation. The verified set lives
// for this dialog only. Recheck presence on retry and hash again on reopening.
export function scratchSpace(names) {
    return new Uint8Array(Math.max(0,...names.map(name=>assets[name].bytes)));
}

export async function missingAssets(cache,signal,verified) {
    const present = new Set((await cache.keys()).map(request=>request.url));
    const names = simd ? Object.keys(assets) : ['body','calibration','review','scalar'];
    const check = names.filter(name=>present.has(locationFor(name)) && !verified.has(name));
    const scratch = scratchSpace(check);
    for (const name of check) {
        cancelled(signal);
        if (await cached(cache,name,{ signal, required:true, scratch })) verified.add(name);
    }
    for (const name of names) if (!present.has(locationFor(name))) verified.delete(name);
    return names.filter(name=>!verified.has(name));
}

export async function asset(name, progress, options = {}) {
    const config = { ...options, progress };
    const cache = options.cache || await modelCache();
    let item = await cached(cache,name,config);
    if (!item) {
        item = await read(name,null,config);
        if (cache) {
            try {
                await cache.put(locationFor(name),new Response(item.data));
            } catch {
                if (options.required) throw issue('storage');
            }
        }
    }
    return options.install ? item.result : item.data;
}
