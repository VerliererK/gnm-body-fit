/**
 * Typed offline asset status & resumable SHA-256 verified downloader.
 * Verifies BOTH:
 * 1. The versioned PWA app shell (HTML/JS/CSS, inference workers, engine modules, rehearsal video, voice clips)
 * 2. All SHA-256 verified AI model binary chunks managed by ./engine/resources.mjs
 *
 * `ready` is true ONLY when the Service Worker is active AND every required shell file
 * AND every required model chunk is verified in Cache Storage.
 */

export interface OfflineStatus {
  available: boolean;
  ready: boolean;
  shellReady: boolean;
  missingShellCount: number;
  remainingBytes: number;
  estimatedDownloadBytes?: number;
  totalBytes: number;
  missingKeys: string[];
  simd: boolean;
}

interface ResourcesModule {
  asset: (
    name: string,
    progress?: (name: string, received: number, total: number) => void,
    options?: { cache?: Cache; signal?: AbortSignal; required?: boolean; scratch?: Uint8Array },
  ) => Promise<Uint8Array>;
  missingAssets: (cache: Cache, signal?: AbortSignal, verified?: Set<string>) => Promise<string[]>;
  modelCache: () => Promise<Cache | null>;
  scratchSpace: (names: string[]) => Uint8Array;
}

interface AssetsModule {
  assets: Record<string, { url: string; sha256: string; bytes: number; gzipBytes?: number }>;
  bundles: Record<string, { parts: string[]; bytes: number; sha256: string }>;
}

interface SupportModule {
  simd: boolean;
}

interface ShellCheckResult {
  ready: boolean;
  missingCount: number;
  totalCount: number;
  error?: string;
}

async function loadModules(): Promise<{
  res: ResourcesModule;
  mod: AssetsModule;
  sup: SupportModule;
}> {
  const base = new URL('./engine/', window.location.href).href;
  const [res, mod, sup] = (await Promise.all([
    import(/* @vite-ignore */ base + 'resources.mjs'),
    import(/* @vite-ignore */ base + 'assets.mjs'),
    import(/* @vite-ignore */ base + 'support.mjs'),
  ])) as [ResourcesModule, AssetsModule, SupportModule];
  return { res, mod, sup };
}

async function getActiveServiceWorker(): Promise<ServiceWorker | null> {
  if (!('serviceWorker' in navigator) || !window.isSecureContext) return null;
  try {
    let reg = await navigator.serviceWorker.getRegistration('./');
    if (!reg) {
      reg = await navigator.serviceWorker.register('./sw.js', { updateViaCache: 'none' });
    }
    if (reg.active) return reg.active;
    const readyReg = await Promise.race([
      navigator.serviceWorker.ready,
      new Promise<null>((resolve) => window.setTimeout(() => resolve(null), 5000)),
    ]);
    return readyReg?.active ?? reg.active ?? null;
  } catch {
    return null;
  }
}

async function queryServiceWorkerShell(
  type: 'INSPECT_SHELL' | 'ENSURE_SHELL',
  signal?: AbortSignal,
): Promise<ShellCheckResult> {
  if (signal?.aborted) {
    throw Object.assign(new Error('cancelled'), { code: 'cancelled' });
  }
  const worker = await getActiveServiceWorker();
  if (!worker) {
    return { ready: false, missingCount: 1, totalCount: 1, error: 'sw-unavailable' };
  }
  return new Promise<ShellCheckResult>((resolve, reject) => {
    const channel = new MessageChannel();
    const timer = window.setTimeout(() => {
      cleanup();
      resolve({ ready: false, missingCount: 1, totalCount: 1, error: 'sw-timeout' });
    }, type === 'ENSURE_SHELL' ? 60_000 : 10_000);

    const onAbort = () => {
      cleanup();
      reject(Object.assign(new Error('cancelled'), { code: 'cancelled' }));
    };

    const cleanup = () => {
      window.clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
      channel.port1.onmessage = null;
      channel.port1.close();
    };

    signal?.addEventListener('abort', onAbort, { once: true });
    channel.port1.onmessage = (event: MessageEvent<ShellCheckResult>) => {
      cleanup();
      resolve(event.data ?? { ready: false, missingCount: 1, totalCount: 1 });
    };
    worker.postMessage({ type }, [channel.port2]);
  });
}

export async function inspectOfflineAssets(signal?: AbortSignal): Promise<OfflineStatus> {
  try {
    const [{ res, mod, sup }, shell] = await Promise.all([
      loadModules(),
      queryServiceWorkerShell('INSPECT_SHELL', signal),
    ]);
    const cache = await res.modelCache();
    const allKeys = sup.simd
      ? Object.keys(mod.assets)
      : [...(mod.bundles.body?.parts ?? ['body']), 'calibration', 'review', 'scalar'];
    const totalBytes = allKeys.reduce((sum, k) => sum + (mod.assets[k]?.bytes ?? 0), 0);
    if (!cache) {
      return {
        available: false,
        ready: false,
        shellReady: false,
        missingShellCount: shell.missingCount,
        remainingBytes: totalBytes,
        totalBytes,
        missingKeys: allKeys,
        simd: sup.simd,
      };
    }
    const verified = new Set<string>();
    const missingKeys = await res.missingAssets(cache, signal, verified);
    const remainingBytes = missingKeys.reduce((sum, k) => sum + (mod.assets[k]?.bytes ?? 0), 0);
    const transferSizes = missingKeys.map((k) => mod.assets[k]?.gzipBytes);
    const estimatedDownloadBytes = transferSizes.every((size) => size !== undefined)
      ? transferSizes.reduce((sum, size) => sum + size, 0)
      : undefined;
    const shellReady = shell.ready && shell.missingCount === 0;
    return {
      available: true,
      ready: shellReady && missingKeys.length === 0,
      shellReady,
      missingShellCount: shell.missingCount,
      remainingBytes,
      estimatedDownloadBytes,
      totalBytes,
      missingKeys,
      simd: sup.simd,
    };
  } catch {
    return {
      available: false,
      ready: false,
      shellReady: false,
      missingShellCount: 1,
      remainingBytes: 0,
      totalBytes: 0,
      missingKeys: [],
      simd: false,
    };
  }
}

export async function downloadOfflineAssets(
  missingKeys: string[],
  onProgress: (loadedBytes: number, totalBytes: number) => void,
  signal?: AbortSignal,
): Promise<void> {
  // 1. Atomically verify and cache the complete versioned app shell first.
  const shellResult = await queryServiceWorkerShell('ENSURE_SHELL', signal);
  if (!shellResult.ready || shellResult.missingCount > 0) {
    throw Object.assign(new Error(shellResult.error || 'network'), { code: 'network' });
  }

  // 2. Download & SHA-256 verify any missing model binary chunks.
  if (!missingKeys.length) return;
  const { res, mod } = await loadModules();
  const cache = await res.modelCache();
  if (!cache) throw Object.assign(new Error('storage'), { code: 'storage' });
  const totalBytes = missingKeys.reduce((sum, k) => sum + (mod.assets[k]?.bytes ?? 0), 0);
  const scratch = res.scratchSpace(missingKeys);
  let offset = 0;
  for (const key of missingKeys) {
    await res.asset(
      key,
      (_, received) => {
        onProgress(offset + received, totalBytes);
      },
      { cache, signal, required: true, scratch },
    );
    offset += mod.assets[key]?.bytes ?? 0;
    onProgress(offset, totalBytes);
  }
}

export function formatBytes(bytes: number): string {
  if (bytes <= 0) return '0 MB';
  if (bytes < 100_000) return `${Math.ceil(bytes / 1000)} KB`;
  return `${bytes < 1e7 ? (bytes / 1e6).toFixed(1) : Math.ceil(bytes / 1e6)} MB`;
}

export async function registerPwaServiceWorker(): Promise<void> {
  if (!('serviceWorker' in navigator) || !window.isSecureContext) return;
  try {
    await navigator.serviceWorker.register('./sw.js', { updateViaCache: 'none' });
  } catch {
    // App still functions online without SW
  }
}
