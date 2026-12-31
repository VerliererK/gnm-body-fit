import { useEffect, useState } from 'react';
import { Download, EyeOff, FileBox, FileSpreadsheet, FileText, ImageDown, X } from 'lucide-react';
import { text } from '../data/i18n';
import type { Lang, Unit } from '../data/measurements';
import { exportModelFormat } from '../engine/export';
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

export function ShareExportModal({ open, model, theme, lang, unit, onClose }: ShareExportModalProps) {
  const [hideNumbers, setHideNumbers] = useState(false);
  const [aspect, setAspect] = useState<'4:5' | '16:9'>('4:5');
  const [previewUrl, setPreviewUrl] = useState<string>('');

  useEffect(() => {
    if (!open || !model) return;
    const canvas = renderShareCardCanvas(model, { theme, lang, unit, hideNumbers, aspect });
    setPreviewUrl(canvas.toDataURL('image/png'));
  }, [open, model, theme, lang, unit, hideNumbers, aspect]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open || !model) return null;

  const handleDownloadCard = () => {
    const canvas = renderShareCardCanvas(model, { theme, lang, unit, hideNumbers, aspect });
    canvas.toBlob((blob) => {
      if (!blob) return;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `gnm-body-fit-card-${aspect === '4:5' ? 'portrait' : 'landscape'}.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 15000);
    }, 'image/png');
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
        <div className="shrink-0 px-5 py-3.5 border-b flex items-center justify-between" style={{ borderColor: 'var(--border-hairline)' }}>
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

        <div className="flex-1 min-h-0 list-scroll p-5 space-y-5">
          {/* Privacy-Safe Share Card Section */}
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold" style={{ color: 'var(--ink-primary)' }}>
                {text('shareCardTitle', lang)}
              </span>
              <div className="flex items-center p-0.5 rounded-full border text-xs" style={{ borderColor: 'var(--border-hairline)', background: 'var(--surface-muted)' }}>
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

            <label className="flex items-center gap-2 text-xs cursor-pointer" style={{ color: 'var(--ink-secondary)' }}>
              <input
                type="checkbox"
                checked={hideNumbers}
                onChange={(e) => setHideNumbers(e.target.checked)}
                style={{ accentColor: 'var(--accent-tape)' }}
              />
              <EyeOff className="w-3.5 h-3.5" />
              <span>{text('hideNumbers', lang)}</span>
            </label>

            <button
              type="button"
              onClick={handleDownloadCard}
              className="w-full h-11 rounded-xl text-xs font-semibold flex items-center justify-center gap-2 cursor-pointer"
              style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
            >
              <ImageDown className="w-4 h-4" />
              <span>{text('downloadCard', lang)}</span>
            </button>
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
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {(
                [
                  ['glb', 'GLB', FileBox],
                  ['obj', 'OBJ', FileBox],
                  ['csv', 'CSV', FileSpreadsheet],
                  ['json', 'JSON', FileText],
                ] as const
              ).map(([fmt, label, Icon]) => (
                <button
                  key={fmt}
                  type="button"
                  onClick={() => exportModelFormat(fmt, model, lang)}
                  className="h-10 rounded-xl border text-xs font-medium flex items-center justify-center gap-1.5 hover:opacity-80 cursor-pointer"
                  style={{
                    background: 'var(--bg-stage)',
                    borderColor: 'var(--border-hairline)',
                    color: 'var(--ink-primary)',
                  }}
                >
                  <Icon className="w-3.5 h-3.5" style={{ color: 'var(--ink-secondary)' }} />
                  <span>{label}</span>
                  <Download className="w-3 h-3 opacity-60" />
                </button>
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
