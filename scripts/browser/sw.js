// The build prepends revision, shell, binaries and integrity. Cache the public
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

self.addEventListener('activate',event=>{
    event.waitUntil((async()=>{
        const keys = await caches.keys();
        await Promise.all(keys.filter(k=>k.startsWith(prefix) && k!==version && k!==models)
            .map(k=>caches.delete(k)));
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
