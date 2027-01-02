import { useEffect, useRef, useState } from 'react';
import {
  formatLength,
  MEASUREMENT_BY_ID,
  type CameraPresetId,
  type Lang,
  type Unit,
} from '../data/measurements';
import { Body3DEngine, type FrameState } from '../engine/viewer3d';
import type { BodyModelData, ThemeMode, TorsoRow } from '../engine/types';

export interface BodyStage3DProps {
  model: BodyModelData | null;
  theme: ThemeMode;
  lang: Lang;
  unit: Unit;
  activeKey: string;
  sliceHeightCm?: number | null;
  sliceRow?: TorsoRow | null;
  autoSpin?: boolean;
  cameraCommand?: { id: number; angle?: 'front' | 'angle' | 'side' | 'back'; preset?: CameraPresetId } | null;
  onSliceComputed?: (row: TorsoRow | null) => void;
  onPickZone?: (zone: 'core' | 'upper' | 'lower') => void;
  className?: string;
}

export function BodyStage3D({
  model,
  theme,
  lang,
  unit,
  activeKey,
  sliceHeightCm,
  sliceRow,
  autoSpin = false,
  cameraCommand,
  onSliceComputed,
  onPickZone,
  className = '',
}: BodyStage3DProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const engineRef = useRef<Body3DEngine | null>(null);
  const onPickZoneRef = useRef(onPickZone);
  onPickZoneRef.current = onPickZone;
  const [frame, setFrame] = useState<FrameState | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const engine = new Body3DEngine(canvas, {
      theme,
      autoSpin,
      onFrame: setFrame,
      onPickZone: (zone) => onPickZoneRef.current?.(zone),
    });
    engineRef.current = engine;
    return () => {
      engine.dispose();
      engineRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (model && engineRef.current) {
      engineRef.current.load(model);
      if (activeKey === 'slice' && sliceRow) {
        engineRef.current.setSliceRow(sliceRow);
      } else {
        const def = MEASUREMENT_BY_ID[activeKey];
        engineRef.current.setActive(activeKey, false, def?.defaultCameraPreset);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [model]);

  useEffect(() => {
    engineRef.current?.setTheme(theme);
  }, [theme]);

  useEffect(() => {
    if (!engineRef.current || !model) return;
    if (activeKey === 'slice') {
      if (sliceRow) {
        engineRef.current.setSliceRow(sliceRow);
      } else if (sliceHeightCm != null) {
        const row = engineRef.current.setSliceLevel(sliceHeightCm);
        onSliceComputed?.(row);
      }
    } else {
      const def = MEASUREMENT_BY_ID[activeKey];
      engineRef.current.setActive(activeKey, true, def?.defaultCameraPreset);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeKey, sliceHeightCm, sliceRow]);

  useEffect(() => {
    if (!cameraCommand || !engineRef.current) return;
    if (cameraCommand.angle) {
      engineRef.current.setViewAngle(cameraCommand.angle);
    } else if (cameraCommand.preset) {
      engineRef.current.animateToPreset(cameraCommand.preset);
    }
  }, [cameraCommand]);

  const activeDef = MEASUREMENT_BY_ID[activeKey];
  const activeValueCm = model?.values_cm[activeKey];
  const dim = frame?.dimension;

  return (
    <div className={`relative w-full h-full overflow-hidden select-none ${className}`}>
      <canvas
        ref={canvasRef}
        className="w-full h-full block cursor-grab active:cursor-grabbing touch-none"
        aria-label={lang === 'zh-TW' ? '3D 人體身形模型' : '3D body model'}
      />

      {/* SVG Dimension Overlay for length / height / breadth measurements */}
      {dim && activeValueCm != null && (
        <svg
          className="absolute inset-0 w-full h-full pointer-events-none"
          viewBox={`0 0 ${dim.width} ${dim.height}`}
          aria-hidden="true"
        >
          {dim.points.map((pt, i) => {
            const target = dim.line[i]!;
            return (
              <line
                key={i}
                x1={pt[0]}
                y1={pt[1]}
                x2={target[0]}
                y2={target[1]}
                stroke="var(--accent-tape)"
                strokeOpacity={0.55}
                strokeWidth={1.3}
                strokeDasharray="4 4"
              />
            );
          })}
          <polyline
            points={dim.line.map((p) => p.join(',')).join(' ')}
            fill="none"
            stroke="var(--accent-tape)"
            strokeWidth={2.4}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {dim.points.map((pt, i) => (
            <circle
              key={`a-${i}`}
              cx={pt[0]}
              cy={pt[1]}
              r={3.8}
              fill="var(--accent-tape)"
              stroke="var(--pill-bg)"
              strokeWidth={1.6}
            />
          ))}
          <g transform={`translate(${dim.tag[0]}, ${dim.tag[1]})`}>
            <rect
              x={-44}
              y={-13}
              width={88}
              height={26}
              rx={13}
              fill="var(--pill-bg)"
              stroke="var(--border-hairline)"
              strokeWidth={1}
            />
            <text
              x={0}
              y={4.5}
              textAnchor="middle"
              fill="var(--ink-primary)"
              fontSize={12}
              fontWeight={600}
              className="tnum"
            >
              {formatLength(activeValueCm, unit)} {unit}
            </text>
          </g>
        </svg>
      )}

      {/* Single Clean Floating Callout Pill for active girth loop */}
      {frame?.callout && activeDef && activeValueCm != null && !dim && (
        <div
          className="absolute pointer-events-none px-3 py-1 rounded-full text-xs font-medium flex items-center gap-1.5 tnum whitespace-nowrap w-max transition-opacity duration-150"
          style={{
            left: `${frame.callout.x}px`,
            top: `${frame.callout.y}px`,
            transform: 'translate(-50%, -50%)',
            background: 'var(--pill-bg)',
            border: '1px solid var(--border-hairline)',
            boxShadow: 'var(--pill-shadow)',
          }}
        >
          <span
            className="w-2 h-2 rounded-full shrink-0"
            style={{ background: 'var(--accent-tape)' }}
          />
          <span style={{ color: 'var(--ink-secondary)' }}>{activeDef.label[lang]}</span>
          <span className="font-semibold" style={{ color: 'var(--ink-primary)' }}>
            {formatLength(activeValueCm, unit)} {unit}
          </span>
        </div>
      )}
    </div>
  );
}
