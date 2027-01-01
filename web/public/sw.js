// Offline-first PWA Service Worker for GNM Body Fit Web.
// At build time, Vite prepends BUILD_REVISION and BUILD_SHELL_FILES covering the full
// app shell (entry HTML/JS/CSS, inference workers & engine modules, rehearsal video, voice clips).
// Large model binaries (.bin/.onnx/.wasm) remain owned by resources.mjs with SHA-256 verification.

const REVISION = typeof BUILD_REVISION === 'string' ? BUILD_REVISION : 'dev';
const SHELL_FILES = Array.isArray(typeof BUILD_SHELL_FILES !== 'undefined' ? BUILD_SHELL_FILES : null)
  ? BUILD_SHELL_FILES
  : ['./index.html', './manifest.webmanifest', './mark.svg'];

const ROOT = self.registration.scope;
const abs = (path) => new URL(path, ROOT).href;
const CACHE_PREFIX = 'gnm-body-fit:' + new URL(ROOT).pathname + ':shell:';
const CACHE_NAME = CACHE_PREFIX + REVISION;
const INDEX_URL = abs('./index.html');
const SHELL_URLS = SHELL_FILES.map(abs);
const SHELL_SET = new Set(SHELL_URLS);

async function cacheFilesAtomically(cache, urls) {
  await Promise.all(
    urls.map(async (url) => {
      const req = new Request(url, {
        cache: 'reload',
        credentials: 'omit',
        referrerPolicy: 'no-referrer',
      });
      const resp = await fetch(req);
      if (resp.status !== 200) {
        throw new Error(`Failed to cache ${url}: HTTP ${resp.status}`);
      }
      await cache.put(url, resp);
    }),
  );
}

async function findMissingShellUrls(cache) {
  const keys = new Set((await cache.keys()).map((r) => r.url));
  return SHELL_URLS.filter((u) => !keys.has(u));
}

async function serveRangeFromCache(req, cache) {
  const cleanUrl = new URL(req.url);
  cleanUrl.search = '';
  cleanUrl.hash = '';
  const stored = (await cache.match(cleanUrl.href)) || (await cache.match(req.url));
  if (!stored) {
    return fetch(req);
  }
  const rangeHeader = req.headers.get('range') || '';
  const match = /^bytes=(\d*)-(\d*)$/i.exec(rangeHeader.trim());
  const buf = await stored.arrayBuffer();
  const total = buf.byteLength;
  if (!match) {
    return new Response(buf, {
      status: 200,
      headers: {
        'Content-Type': stored.headers.get('Content-Type') || 'application/octet-stream',
        'Content-Length': String(total),
        'Accept-Ranges': 'bytes',
      },
    });
  }
  let start = match[1] ? parseInt(match[1], 10) : 0;
  let end = match[2] ? parseInt(match[2], 10) : total - 1;
  if (!match[1] && match[2]) {
    // Suffix range bytes=-N
    const suffix = parseInt(match[2], 10);
    start = Math.max(0, total - suffix);
    end = total - 1;
  }
  end = Math.min(end, total - 1);
  if (Number.isNaN(start) || Number.isNaN(end) || start > end || start >= total) {
    return new Response(null, {
      status: 416,
      headers: { 'Content-Range': `bytes */${total}` },
    });
  }
  const chunk = buf.slice(start, end + 1);
  return new Response(chunk, {
    status: 206,
    statusText: 'Partial Content',
    headers: {
      'Content-Type': stored.headers.get('Content-Type') || 'application/octet-stream',
      'Accept-Ranges': 'bytes',
      'Content-Range': `bytes ${start}-${end}/${total}`,
      'Content-Length': String(chunk.byteLength),
    },
  });
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cacheFilesAtomically(cache, SHELL_URLS))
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
            .filter((k) => k.startsWith(CACHE_PREFIX) && k !== CACHE_NAME)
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

  // Handle Range requests (e.g. MP4 / MP3 streaming) seamlessly online AND offline
  if (req.headers.has('range')) {
    event.respondWith(caches.open(CACHE_NAME).then((cache) => serveRangeFromCache(req, cache)));
    return;
  }

  // Network-first for HTML navigations so fresh deploys take effect when online,
  // with guaranteed fallback to the precached app shell index.html when offline.
  if (req.mode === 'navigate') {
    const clean = new URL(req.url);
    clean.search = '';
    clean.hash = '';
    if (clean.href === ROOT || clean.href === INDEX_URL) {
      event.respondWith(
        caches.open(CACHE_NAME).then(async (cache) => {
          try {
            const fresh = await fetch(req);
            if (fresh.status === 200 && fresh.type === 'basic') {
              cache.put(INDEX_URL, fresh.clone()).catch(() => {});
            }
            return fresh;
          } catch {
            return (await cache.match(INDEX_URL)) || Response.error();
          }
        }),
      );
      return;
    }
  }

  const clean = new URL(req.url);
  clean.search = '';
  clean.hash = '';
  if (!SHELL_SET.has(clean.href)) return;

  event.respondWith(
    caches.open(CACHE_NAME).then(async (cache) => {
      const cached = await cache.match(clean.href);
      if (cached) return cached;
      const resp = await fetch(clean.href, {
        credentials: 'omit',
        referrerPolicy: 'no-referrer',
      });
      if (resp.status === 200 && resp.type === 'basic') {
        cache.put(clean.href, resp.clone()).catch(() => {});
      }
      return resp;
    }),
  );
});

self.addEventListener('message', (event) => {
  const data = event.data;
  const port = event.ports && event.ports[0];
  if (!port || !data || (data.type !== 'INSPECT_SHELL' && data.type !== 'ENSURE_SHELL')) return;

  event.waitUntil(
    (async () => {
      try {
        const cache = await caches.open(CACHE_NAME);
        let missing = await findMissingShellUrls(cache);
        if (data.type === 'ENSURE_SHELL' && missing.length > 0) {
          await cacheFilesAtomically(cache, missing);
          missing = await findMissingShellUrls(cache);
        }
        port.postMessage({
          revision: REVISION,
          ready: missing.length === 0,
          missingCount: missing.length,
          totalCount: SHELL_URLS.length,
        });
      } catch (err) {
        port.postMessage({
          revision: REVISION,
          ready: false,
          missingCount: SHELL_URLS.length,
          totalCount: SHELL_URLS.length,
          error: err instanceof Error ? err.message : String(err),
        });
      }
    })(),
  );
});
