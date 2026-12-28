// The build prepends revision, shell and binaries. Only exact, known public
// assets are cacheable. Never put a Request from the client into storage.
const root = self.registration.scope;
const absolute = path => new URL(path, root).href;
const prefix = 'gnm-body-fit:' + new URL(root).pathname + ':';
const version = prefix + revision;
const index = absolute('index.html');
const common = new Set(shell.map(absolute));
const weights = new Map(Object.values(binaries).map(item => [absolute(item.url), item]));
const models = prefix + 'models';

self.addEventListener('install', event => {
    // Wait for existing sessions to close before switching code versions.
    event.waitUntil(caches.open(version).then(cache =>
        cache.addAll(shell.map(file => new Request(absolute(file), {
            cache: 'reload', credentials: 'omit', referrerPolicy: 'no-referrer',
        })))));
});

self.addEventListener('activate', event => {
    event.waitUntil((async () => {
        const keys = await caches.keys();
        await Promise.all(keys.filter(k => k.startsWith(prefix) && k !== version && k !== models)
            .map(k => caches.delete(k)));
        const cache = await caches.open(models);
        for (const request of await cache.keys()) if (!weights.has(request.url)) await cache.delete(request);
        await self.clients.claim();
    })());
});

function knownURL(request) {
    if (request.method !== 'GET' || request.headers.has('Range')) return null;
    const url = new URL(request.url);
    if (request.mode === 'navigate') {
        url.search = '';
        if (url.href === root || url.href === index) return index;
    }
    return common.has(url.href) || weights.has(url.href) ? url.href : null;
}

self.addEventListener('fetch', event => {
    const url = knownURL(event.request);
    if (!url) return;
    const binary = weights.get(url);
    // If storage is unavailable the page can still run directly from Pages.
    async function respond() {
        let cache;
        try {
            cache = await caches.open(binary ? models : version);
            const stored = await cache.match(url);
            if (stored) return [stored];
        } catch { /* Private browsing can disable Cache Storage. */ }
        const response = await fetch(url, { credentials: 'omit', referrerPolicy: 'no-referrer' });
        if (!cache || !response.ok || !binary) return [response];
        const duplicate = response.clone();
        const write = async () => {
            const bytes = await duplicate.arrayBuffer();
            if (bytes.byteLength !== binary.bytes) return;
            const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
            if (Array.from(hash, v => v.toString(16).padStart(2, '0')).join('') !== binary.sha256) return;
            await cache.put(url, new Response(bytes, { headers: {
                'Content-Type': response.headers.get('Content-Type') || 'application/octet-stream',
            }}));
        };
        return [response, write().catch(() => {})];
    }
    const task = respond();
    event.respondWith(task.then(([response]) => response));
    event.waitUntil(task.then(([, done]) => done).catch(() => {}));
});

self.addEventListener('message', event => {
    if (event.data !== 'status' || !event.ports[0]) return;
    event.waitUntil((async () => {
        const cache = await caches.open(models);
        const stored = new Set((await cache.keys()).map(r => r.url));
        const cached = Object.entries(binaries).filter(([, v]) => stored.has(absolute(v.url))).map(([k]) => k);
        event.ports[0].postMessage({ revision, cached });
    })());
});
