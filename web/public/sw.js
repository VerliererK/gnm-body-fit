// Offline-first PWA Service Worker for GNM Body Fit Web.
// - Navigation (HTML): Network-first with offline fallback so deployments never stick on stale bundles.
// - Static assets & voice clips: Cache-first (Vite content-hashes JS/CSS bundles).
// - Large AI model binaries (.bin/.onnx/.wasm): managed with 7 MiB SHA-256 verification in resources.mjs.
const CACHE_NAME = 'gnm-body-fit-web-shell-v2';
const ROOT = self.registration.scope;
const abs = (path) => new URL(path, ROOT).href;

const PRECACHE = [
  './',
  './index.html',
  './manifest.webmanifest',
  './mark.svg',
  './engine/demo-bodym.json',
  './engine/bodym-front.png',
  './engine/bodym-side.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => Promise.allSettled(PRECACHE.map((url) => cache.add(abs(url)))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith('gnm-body-fit-web-shell-') && k !== CACHE_NAME)
            .map((k) => caches.delete(k)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // Let resources.mjs own model binary chunk caching & SHA-256 verification
  if (/\.(bin|onnx|wasm)$/.test(url.pathname)) return;

  // Network-first for HTML navigations so users always get fresh deploys when online
  if (req.mode === 'navigate') {
    event.respondWith(
      caches.open(CACHE_NAME).then(async (cache) => {
        try {
          const fresh = await fetch(req);
          if (fresh.ok && fresh.type === 'basic') {
            cache.put(abs('./index.html'), fresh.clone()).catch(() => {});
          }
          return fresh;
        } catch {
          return (await cache.match(abs('./index.html'))) || (await cache.match(abs('./'))) || Response.error();
        }
      }),
    );
    return;
  }

  // Skip Range requests (e.g. MP4 streaming) so Cache Storage never rejects HTTP 206 responses
  if (req.headers.has('range')) return;

  // Cache-first for hashed assets, audio clips, and static resources
  event.respondWith(
    caches.open(CACHE_NAME).then(async (cache) => {
      const cached = await cache.match(req);
      if (cached) return cached;
      const resp = await fetch(req);
      if (resp.status === 200 && resp.type === 'basic') {
        cache.put(req, resp.clone()).catch(() => {});
      }
      return resp;
    }),
  );
});
