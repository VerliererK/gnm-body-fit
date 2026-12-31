/**
 * Typed offline asset status & resumable SHA-256 verified downloader.
 * Dynamically imports the verified public ./engine/resources.mjs & ./engine/assets.mjs
 * so cache keys and 7 MiB chunk verification stay 100% consistent with the inference workers.
 */

export interface OfflineStatus {
  available: boolean;
  ready: boolean;
  remainingBytes: number;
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
  assets: Record<string, { url: string; sha256: string; bytes: number }>;
  bundles: Record<string, { parts: string[]; bytes: number; sha256: string }>;
}

interface SupportModule {
  simd: boolean;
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

export async function inspectOfflineAssets(signal?: AbortSignal): Promise<OfflineStatus> {
  try {
    const { res, mod, sup } = await loadModules();
    const cache = await res.modelCache();
    const allKeys = sup.simd
      ? Object.keys(mod.assets)
      : [...(mod.bundles.body?.parts ?? ['body']), 'calibration', 'review', 'scalar'];
    const totalBytes = allKeys.reduce((sum, k) => sum + (mod.assets[k]?.bytes ?? 0), 0);
    if (!cache) {
      return {
        available: false,
        ready: false,
        remainingBytes: totalBytes,
        totalBytes,
        missingKeys: allKeys,
        simd: sup.simd,
      };
    }
    const verified = new Set<string>();
    const missingKeys = await res.missingAssets(cache, signal, verified);
    const remainingBytes = missingKeys.reduce((sum, k) => sum + (mod.assets[k]?.bytes ?? 0), 0);
    return {
      available: true,
      ready: missingKeys.length === 0,
      remainingBytes,
      totalBytes,
      missingKeys,
      simd: sup.simd,
    };
  } catch {
    return {
      available: false,
      ready: false,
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
