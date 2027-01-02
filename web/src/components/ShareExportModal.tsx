import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Download,
  EyeOff,
  FileBox,
  FileSpreadsheet,
  FileText,
  ImageDown,
  Share2,
  X,
} from 'lucide-react';
import { text } from '../data/i18n';
import type { Lang, Unit } from '../data/measurements';
import {
  canNativeShareFile,
  canNativeShareFormat,
  createExportFile,
  exportModelFormat,
  shareFileNative,
  triggerDownload,
  type ExportFormat,
} from '../engine/export';
import { renderShareCardCanvas } from '../engine/shareCard';
import type { BodyModelData, ThemeMode } from '../engine/types';

export interface ShareExportModalProps {
  open: boolean;
  model: BodyModelData | null;
  theme: ThemeMode;
  lang: Lang;
  unit: Unit;
  onClose: () => void;
}

function cardFilename(aspect: '4:5' | '16:9'): string {
  return `gnm-body-fit-card-${aspect === '4:5' ? 'portrait' : 'landscape'}.png`;
}

function dataUrlToBlob(dataUrl: string): Blob | null {
  const comma = dataUrl.indexOf(',');
  if (comma < 0) return null;
  const header = dataUrl.slice(0, comma);
  const encoded = dataUrl.slice(comma + 1);
  if (!encoded) return null;
  const mime = /data:([^;]+)/.exec(header)?.[1] ?? 'image/png';
  try {
    const raw = atob(encoded);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return new Blob([bytes], { type: mime });
  } catch {
    return null;
  }
}

export function ShareExportModal({ open, model, theme, lang, unit, onClose }: ShareExportModalProps) {
  const [hideNumbers, setHideNumbers] = useState(false);
  const [aspect, setAspect] = useState<'4:5' | '16:9'>('4:5');
  const [previewUrl, setPreviewUrl] = useState<string>('');
  const [shareNote, setShareNote] = useState<string | null>(null);
  const cardCacheRef = useRef<{ key: string; file: File } | null>(null);

  const cardKey = `${model?.id ?? ''}|${theme}|${lang}|${unit}|${hideNumbers}|${aspect}`;

  const buildCurrentCard = (): { dataUrl: string; file: File } | null => {
    if (!model) return null;
    const canvas = renderShareCardCanvas(model, { theme, lang, unit, hideNumbers, aspect });
    const dataUrl = canvas.toDataURL('image/png');
    const blob = dataUrlToBlob(dataUrl) ?? new Blob([], { type: 'image/png' });
    const file = new File([blob], cardFilename(aspect), { type: 'image/png' });
    cardCacheRef.current = { key: cardKey, file };
    return { dataUrl, file };
  };

  useEffect(() => {
    if (!open || !model) {
      setShareNote(null);
      return;
    }
    setShareNote(null);
    const built = buildCurrentCard();
    if (built) setPreviewUrl(built.dataUrl);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, model, theme, lang, unit, hideNumbers, aspect]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const canShareCard = useMemo(() => {
    if (!open || typeof File === 'undefined') return false;
    return canNativeShareFile(new File([' '], cardFilename(aspect), { type: 'image/png' }));
  }, [open, aspect]);

  const canShareFormats = useMemo<Record<ExportFormat, boolean>>(() => {
    if (!open) return { glb: false, obj: false, csv: false, json: false };
    return {
      glb: canNativeShareFormat('glb'),
      obj: canNativeShareFormat('obj'),
      csv: canNativeShareFormat('csv'),
      json: canNativeShareFormat('json'),
    };
  }, [open]);

  if (!open || !model) return null;

  const getCurrentCardFile = (): File | null => {
    if (cardCacheRef.current?.key === cardKey) {
      return cardCacheRef.current.file;
    }
    return buildCurrentCard()?.file ?? null;
  };

  const handleShareCard = async () => {
    setShareNote(null);
    const file = getCurrentCardFile();
    if (!file) return;
    const result = await shareFileNative(file, 'GNM Body Fit');
    if (result === 'cancelled' || result === 'shared') return;
    setShareNote(text('shareUnavailable', lang));
  };

  const handleDownloadCard = () => {
    setShareNote(null);
    const file = getCurrentCardFile();
    if (!file) return;
    triggerDownload(file.name, file, 'image/png');
  };

  const handleShareFormat = async (fmt: ExportFormat) => {
    setShareNote(null);
    const file = createExportFile(fmt, model, lang);
    const result = await shareFileNative(file, file.name);
    if (result === 'cancelled' || result === 'shared') return;
    setShareNote(text('shareUnavailable', lang));
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ background: 'rgba(15, 16, 18, 0.56)', backdropFilter: 'blur(6px)' }}
      role="dialog"
      aria-modal="true"
    >
      <div
        className="w-full max-w-lg max-h-[90vh] flex flex-col rounded-2xl border overflow-hidden shadow-2xl"
        style={{ background: 'var(--surface)', borderColor: 'var(--border-hairline)' }}
      >
        <div
          className="shrink-0 px-5 py-3.5 border-b flex items-center justify-between"
          style={{ borderColor: 'var(--border-hairline)' }}
        >
          <h2 className="text-sm font-semibold" style={{ color: 'var(--ink-primary)' }}>
            {text('share', lang)}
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

        <div
          className="flex-1 min-h-0 list-scroll p-5 space-y-5"
          style={{ paddingBottom: 'calc(env(safe-area-inset-bottom, 0px) + 20px)' }}
        >
          {/* Privacy-Safe Share Card Section */}
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold" style={{ color: 'var(--ink-primary)' }}>
                {text('shareCardTitle', lang)}
              </span>
              <div
                className="flex items-center p-0.5 rounded-full border text-xs"
                style={{ borderColor: 'var(--border-hairline)', background: 'var(--surface-muted)' }}
              >
                {(['4:5', '16:9'] as const).map((ratio) => (
                  <button
                    key={ratio}
                    type="button"
                    onClick={() => setAspect(ratio)}
                    className="px-2.5 py-0.5 rounded-full font-medium cursor-pointer"
                    style={{
                      background: aspect === ratio ? 'var(--surface)' : 'transparent',
                      color: aspect === ratio ? 'var(--ink-primary)' : 'var(--ink-secondary)',
                    }}
                  >
                    {ratio}
                  </button>
                ))}
              </div>
            </div>

            {previewUrl && (
              <div
                className="rounded-xl overflow-hidden border flex items-center justify-center p-2"
                style={{ background: 'var(--bg-stage)', borderColor: 'var(--border-hairline)' }}
              >
                <img
                  src={previewUrl}
                  alt={text('shareCardTitle', lang)}
                  className="max-h-72 w-auto rounded-lg shadow-sm"
                />
              </div>
            )}

            <label
              className="flex items-center gap-2 text-xs cursor-pointer"
              style={{ color: 'var(--ink-secondary)' }}
            >
              <input
                type="checkbox"
                checked={hideNumbers}
                onChange={(e) => setHideNumbers(e.target.checked)}
                style={{ accentColor: 'var(--accent-tape)' }}
              />
              <EyeOff className="w-3.5 h-3.5" />
              <span>{text('hideNumbers', lang)}</span>
            </label>

            {canShareCard ? (
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => void handleShareCard()}
                  className="h-11 rounded-xl text-xs font-semibold flex items-center justify-center gap-2 cursor-pointer"
                  style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
                >
                  <Share2 className="w-4 h-4" />
                  <span>{text('shareCardBtn', lang)}</span>
                </button>
                <button
                  type="button"
                  onClick={handleDownloadCard}
                  className="h-11 rounded-xl border text-xs font-semibold flex items-center justify-center gap-2 hover:opacity-80 cursor-pointer"
                  style={{
                    background: 'var(--bg-stage)',
                    borderColor: 'var(--border-hairline)',
                    color: 'var(--ink-primary)',
                  }}
                >
                  <ImageDown className="w-4 h-4" />
                  <span>{text('downloadCardShort', lang)}</span>
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={handleDownloadCard}
                className="w-full h-11 rounded-xl text-xs font-semibold flex items-center justify-center gap-2 cursor-pointer"
                style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
              >
                <ImageDown className="w-4 h-4" />
                <span>{text('downloadCard', lang)}</span>
              </button>
            )}

            {shareNote && (
              <p className="text-[11px] leading-relaxed" style={{ color: 'var(--status-warn)' }} role="status">
                {shareNote}
              </p>
            )}

            <p className="text-[11px] leading-relaxed" style={{ color: 'var(--ink-tertiary)' }}>
              {text('shareCardNote', lang)}
            </p>
          </div>

          <hr style={{ borderColor: 'var(--border-hairline)' }} />

          {/* Raw 3D & Data Export Section */}
          <div className="space-y-3">
            <div className="text-xs font-semibold" style={{ color: 'var(--ink-primary)' }}>
              {text('exportFilesTitle', lang)}
            </div>
            <div className="grid grid-cols-2 gap-2">
              {(
                [
                  ['glb', 'GLB', FileBox],
                  ['obj', 'OBJ', FileBox],
                  ['csv', 'CSV', FileSpreadsheet],
                  ['json', 'JSON', FileText],
                ] as const
              ).map(([fmt, label, Icon]) => (
                <div
                  key={fmt}
                  className="flex items-stretch rounded-xl border overflow-hidden"
                  style={{
                    background: 'var(--bg-stage)',
                    borderColor: 'var(--border-hairline)',
                  }}
                >
                  <button
                    type="button"
                    onClick={() => exportModelFormat(fmt, model, lang)}
                    className="flex-1 h-10 px-3 text-xs font-medium flex items-center justify-center gap-1.5 hover:opacity-80 cursor-pointer"
                    style={{ color: 'var(--ink-primary)' }}
                  >
                    <Icon className="w-3.5 h-3.5" style={{ color: 'var(--ink-secondary)' }} />
                    <span>{label}</span>
                    <Download className="w-3 h-3 opacity-60" />
                  </button>
                  {canShareFormats[fmt] && (
                    <button
                      type="button"
                      onClick={() => void handleShareFormat(fmt)}
                      className="w-10 h-10 border-l flex items-center justify-center hover:opacity-75 cursor-pointer shrink-0"
                      style={{
                        borderColor: 'var(--border-hairline)',
                        color: 'var(--accent-tape)',
                      }}
                      aria-label={lang === 'zh-TW' ? `分享 ${label}` : `Share ${label}`}
                      title={lang === 'zh-TW' ? `分享 ${label}` : `Share ${label}`}
                    >
                      <Share2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              ))}
            </div>
            <p className="text-[11px] leading-relaxed" style={{ color: 'var(--ink-tertiary)' }}>
              {text('sensitiveNote', lang)}
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
