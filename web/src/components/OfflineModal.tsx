import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, Download, Pause, ShieldCheck, Trash2, X } from 'lucide-react';
import { text } from '../data/i18n';
import type { Lang } from '../data/measurements';
import {
  downloadOfflineAssets,
  formatBytes,
  inspectOfflineAssets,
  type OfflineStatus,
} from '../engine/offline';

export interface OfflineModalProps {
  open: boolean;
  lang: Lang;
  onClose: () => void;
  onStatusChange: (ready: boolean) => void;
  onClearSession: () => void;
}

function modelSizeHint(status: OfflineStatus, lang: Lang) {
  const storage = formatBytes(status.remainingBytes);
  const download = status.estimatedDownloadBytes && formatBytes(status.estimatedDownloadBytes);
  const partial = status.remainingBytes < status.totalBytes;
  if (lang === 'zh-TW') {
    const prefix = partial ? '剩餘下載量約' : '預計下載約';
    return `${download ? `${prefix} ${download}，` : ''}需約 ${storage} 儲存空間。建議使用 Wi-Fi 下載離線模型，支援中斷續傳。`;
  }
  const action = partial ? 'left to download' : 'to download';
  return `${download ? `About ${download} ${action}. ` : ''}Allow about ${storage} of storage for offline models. Wi-Fi is recommended. You can pause and resume.`;
}

export function OfflineModal({
  open,
  lang,
  onClose,
  onStatusChange,
  onClearSession,
}: OfflineModalProps) {
  const [status, setStatus] = useState<OfflineStatus | null>(null);
  const [checking, setChecking] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [progress, setProgress] = useState<{ loaded: number; total: number } | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const check = async (preserveMessage = false) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setChecking(true);
    if (!preserveMessage) setMessage(null);
    const info = await inspectOfflineAssets(ctrl.signal);
    if (!ctrl.signal.aborted) {
      setStatus(info);
      setChecking(false);
      onStatusChange(info.ready);
    }
  };

  useEffect(() => {
    if (open) {
      void check();
      const onKey = (e: KeyboardEvent) => {
        if (e.key === 'Escape') onClose();
      };
      window.addEventListener('keydown', onKey);
      return () => window.removeEventListener('keydown', onKey);
    } else {
      abortRef.current?.abort();
      setDownloading(false);
      setProgress(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  const handleDownload = async () => {
    if (!status || status.ready) return;
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setDownloading(true);
    setMessage(null);
    setProgress({ loaded: 0, total: status.remainingBytes });
    try {
      await downloadOfflineAssets(
        status.missingKeys,
        (loaded, total) => setProgress({ loaded, total }),
        ctrl.signal,
      );
      setDownloading(false);
      setProgress(null);
      await check();
    } catch (err) {
      setDownloading(false);
      setProgress(null);
      if (ctrl.signal.aborted) {
        setMessage(lang === 'zh-TW' ? '下載已暫停，已驗證的分段已保留。' : 'Paused. Verified chunks are saved.');
      } else {
        const code = (err as { code?: string }).code;
        setMessage(
          code === 'storage'
            ? lang === 'zh-TW'
              ? '儲存空間不足或瀏覽器停用了網站快取。'
              : 'Insufficient storage or cache disabled.'
            : lang === 'zh-TW'
              ? '下載中斷，請檢查網路後繼續。'
              : 'Download interrupted. Check connection and resume.',
        );
      }
      await check(true);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ background: 'rgba(15, 16, 18, 0.56)', backdropFilter: 'blur(6px)' }}
      role="dialog"
      aria-modal="true"
    >
      <div
        className="w-full max-w-md rounded-2xl border overflow-hidden shadow-2xl"
        style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}
      >
        <div className="px-5 py-3.5 border-b flex items-center justify-between" style={{ borderColor: 'var(--border-hairline)' }}>
          <h2 className="text-sm font-semibold" style={{ color: 'var(--ink-primary)' }}>
            {text('offlineTitle', lang)}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="w-8 h-8 rounded-full flex items-center justify-center hover:opacity-70 cursor-pointer"
            style={{ color: 'var(--ink-secondary)' }}
            aria-label="Close"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs">
          {/* Privacy guarantee */}
          <div
            className="rounded-xl p-3.5 border flex items-start gap-2.5"
            style={{ background: 'var(--bg-stage)', borderColor: 'var(--border-hairline)' }}
          >
            <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5" style={{ color: 'var(--status-ok)' }} />
            <div className="space-y-1 leading-relaxed" style={{ color: 'var(--ink-secondary)' }}>
              <div className="font-semibold" style={{ color: 'var(--ink-primary)' }}>
                {lang === 'zh-TW' ? '可驗證的裝置端隱私' : 'Verifiable on-device privacy'}
              </div>
              <p>
                {lang === 'zh-TW'
                  ? '照片、身高、體重與 3D 模型全程只留在分頁記憶體中，不會上傳至伺服器，也不寫入網站快取。'
                  : 'Photos, height, weight, and 3D meshes stay strictly in tab memory—never uploaded or cached.'}
              </p>
            </div>
          </div>

          {/* Offline asset cache status */}
          <div className="space-y-2.5">
            {checking ? (
              <div style={{ color: 'var(--ink-tertiary)' }}>
                {lang === 'zh-TW' ? '正在驗證本機離線資產…' : 'Checking local offline assets…'}
              </div>
            ) : status?.ready ? (
              <div className="flex items-start gap-2 leading-relaxed" style={{ color: 'var(--status-ok)' }}>
                <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{text('offlineReady', lang)}</span>
              </div>
            ) : status?.available ? (
              <>
                <p className="leading-relaxed" style={{ color: 'var(--ink-secondary)' }}>
                  {status.remainingBytes > 0
                    ? modelSizeHint(status, lang)
                    : lang === 'zh-TW'
                      ? 'AI 模型已驗證完成，尚需補齊應用程式離線殼層檔案才能在斷網時重新開啟。'
                      : 'AI models are verified, but offline app shell files still need to be cached for offline startup.'}
                </p>

                {progress && (
                  <div className="space-y-1.5">
                    <div className="flex justify-between tnum" style={{ color: 'var(--ink-secondary)' }}>
                      <span>{lang === 'zh-TW' ? '模型進度（解壓後）' : 'Model data (uncompressed)'}</span>
                      <span>
                        {formatBytes(progress.loaded)} / {formatBytes(progress.total)}
                      </span>
                    </div>
                    <div className="h-1.5 w-full rounded-full overflow-hidden" style={{ background: 'var(--surface-muted)' }}>
                      <div
                        className="h-full transition-[width] duration-150"
                        style={{
                          width: `${progress.total ? Math.min(100, (progress.loaded / progress.total) * 100) : 0}%`,
                          background: 'var(--accent-tape)',
                        }}
                      />
                    </div>
                  </div>
                )}

                {message && <p style={{ color: 'var(--status-warn)' }}>{message}</p>}

                <div className="flex items-center gap-2">
                  {downloading ? (
                    <button
                      type="button"
                      onClick={() => abortRef.current?.abort()}
                      className="h-10 px-4 rounded-xl border font-medium flex items-center gap-1.5 cursor-pointer"
                      style={{ borderColor: 'var(--border-hairline)', color: 'var(--ink-primary)' }}
                    >
                      <Pause className="w-3.5 h-3.5" />
                      <span>{text('offlinePause', lang)}</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void handleDownload()}
                      className="h-10 px-4 rounded-xl font-semibold flex items-center gap-1.5 cursor-pointer"
                      style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
                    >
                      <Download className="w-3.5 h-3.5" />
                      <span>{message ? text('offlineResume', lang) : text('offlineDownload', lang)}</span>
                    </button>
                  )}
                </div>
              </>
            ) : (
              <p style={{ color: 'var(--ink-tertiary)' }}>
                {lang === 'zh-TW'
                  ? '目前瀏覽器未啟用 Cache Storage，仍可於連線時正常建模。'
                  : 'Cache Storage is unavailable; online on-device modeling still works.'}
              </p>
            )}
          </div>

          <hr style={{ borderColor: 'var(--border-hairline)' }} />

          {/* Clear session */}
          <div className="flex items-center justify-between gap-2">
            <span style={{ color: 'var(--ink-tertiary)' }}>
              {lang === 'zh-TW' ? '清除分頁內所有個人資料與暫存' : 'Clear session photos & results'}
            </span>
            <button
              type="button"
              onClick={() => {
                onClearSession();
                onClose();
              }}
              className="h-8 px-3 rounded-lg border font-medium flex items-center gap-1.5 cursor-pointer"
              style={{ borderColor: 'var(--status-error)', color: 'var(--status-error)' }}
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>{text('clear', lang)}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
