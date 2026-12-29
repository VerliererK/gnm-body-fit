// The build prepends revision, shell, binaries, integrity and bundles. Cache the public
// shell as a unit. Verified models have independent, content-addressed lifetimes.
const root = self.registration.scope;
const absolute = path => new URL(path, root).href;
const prefix = 'gnm-body-fit:' + new URL(root).pathname + ':';
const version = prefix + revision;
const index = absolute('index.html');
const common = new Set(shell.map(absolute));
const weights = new Set(Object.values(binaries).map(item => absolute(item.url)));
const models = prefix + 'models';

function install(cache,files) {
    return cache.addAll(files.map(file=>new Request(absolute(file),{
        cache:'reload', credentials:'omit', referrerPolicy:'no-referrer', integrity:integrity[file],
    })));
}

self.addEventListener('install',event=>{
    // Never activate over an open tab with unsaved photos or a running fit.
    event.waitUntil(caches.open(version).then(cache=>install(cache,shell)));
});

// Reuse an older single-file download without allocating another full model.
// Only matching parts of the current release can enter its cache.
async function migrate(cache,request) {
    const old = Object.values(bundles).find(({legacy})=>{
        const start = absolute(legacy);
        return request.url.startsWith(start) && /^[a-f0-9]{16}\.(bin|onnx|wasm)$/.test(request.url.slice(start.length));
    });
    if (!old) return;
    const reader = (await cache.match(request))?.body?.getReader();
    if (!reader) return;
    const buffer = new Uint8Array(Math.max(...old.parts.map(key=>binaries[key].bytes)));
    let rest = new Uint8Array();
    try {
        for (const key of old.parts) {
            const {url,bytes,sha256} = binaries[key];
            const part = buffer.subarray(0,bytes);
            for (let offset=0;offset<bytes;) {
                if (!rest.length) {
                    const {value,done} = await reader.read();
                    if (done) return;
                    rest = value;
                }
                const n = Math.min(bytes-offset,rest.length);
                part.set(rest.subarray(0,n),offset);
                offset += n;
                rest = rest.subarray(n);
            }
            const digest = new Uint8Array(await crypto.subtle.digest('SHA-256',part));
            if (Array.from(digest,b=>b.toString(16).padStart(2,'0')).join('')===sha256)
                await cache.put(absolute(url),new Response(part));
        }
    } finally {
        await reader.cancel();
    }
}

self.addEventListener('activate',event=>{
    event.waitUntil((async()=>{
        const keys = await caches.keys();
        await Promise.all(keys.filter(k=>k.startsWith(prefix) && k!==version && k!==models)
            .map(k=>caches.delete(k)));
        const cache = await caches.open(models);
        for (const request of await cache.keys()) if (!weights.has(request.url)) {
            try { await migrate(cache,request); }
            catch { /* Storage pressure must not block activation. */ }
            await cache.delete(request);
        }
        await self.clients.claim();
    })());
});

function knownURL(request) {
    if (request.method !== 'GET' || request.headers.has('Range')) return null;
    const url = new URL(request.url);
    if (request.mode === 'navigate') {
        // Use the cached document even when Chromium includes #guide in the
        // navigation request. The page still sees its language and fragment.
        url.search = '';
        url.hash = '';
        if (url.href === root || url.href === index) return index;
    }
    return common.has(url.href) ? url.href : null;
}

self.addEventListener('fetch',event=>{
    const url = knownURL(event.request);
    if (!url) return;
    event.respondWith((async()=>{
        try {
            const stored = await (await caches.open(version)).match(url);
            if (stored) return stored;
        } catch { /* Storage can be disabled while browsing. */ }
        const name = shell.find(file=>absolute(file)===url);
        return fetch(url,{ credentials:'omit',referrerPolicy:'no-referrer',integrity:integrity[name] });
    })());
});

self.addEventListener('message',event=>{
    if (event.data !== 'status' || !event.ports[0]) return;
    event.waitUntil((async()=>{
        try {
            const cache = await caches.open(version);
            const present = new Set((await cache.keys()).map(r=>r.url));
            const missing = shell.filter(file=>!present.has(absolute(file)));
            if (missing.length) await install(cache,missing);
            event.ports[0].postMessage({ revision, ready:true });
        } catch {
            event.ports[0].postMessage({ revision, ready:false });
        }
    })());
});
