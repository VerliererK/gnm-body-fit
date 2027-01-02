import { formatLength, MEASUREMENT_BY_ID, type Lang, type Unit } from '../data/measurements';
import type { BodyModelData, ThemeMode } from './types';
import { Body3DEngine } from './viewer3d';

export interface ShareCardOptions {
  theme: ThemeMode;
  lang: Lang;
  unit: Unit;
  hideNumbers: boolean;
  aspect: '4:5' | '16:9';
}

const CARD_KEYS = ['chest', 'natural_waist', 'waist', 'hip', 'height'] as const;

export function renderShareCardCanvas(
  model: BodyModelData,
  options: ShareCardOptions,
): HTMLCanvasElement {
  const isPortrait = options.aspect === '4:5';
  const W = isPortrait ? 1080 : 1200;
  const H = isPortrait ? 1350 : 630;
  const dark = options.theme === 'dark';

  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d')!;

  // Background gradient matching Atelier Porcelain / Optical Darkroom
  const bg = ctx.createRadialGradient(W * 0.45, H * 0.32, 40, W * 0.5, H * 0.5, Math.max(W, H) * 0.8);
  if (dark) {
    bg.addColorStop(0, '#202227');
    bg.addColorStop(0.65, '#131416');
    bg.addColorStop(1, '#0D0E10');
  } else {
    bg.addColorStop(0, '#F8F6F1');
    bg.addColorStop(0.65, '#F2EFE9');
    bg.addColorStop(1, '#E8E3D9');
  }
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  const ink1 = dark ? '#F2F0EC' : '#1C1A17';
  const ink2 = dark ? '#A0A5AE' : '#5F5A53';
  const ink3 = dark ? '#767C86' : '#7A736A';
  const accent = dark ? '#E5A035' : '#C4452C';
  const border = dark ? '#2E323A' : '#DDD6CB';
  const surface = dark ? '#1B1D21' : '#FAF8F4';

  const fontStack = '-apple-system, BlinkMacSystemFont, "PingFang TC", "Noto Sans TC", "Segoe UI", sans-serif';

  // Header
  ctx.fillStyle = accent;
  ctx.beginPath();
  ctx.arc(64, 66, 8, 0, Math.PI * 2);
  ctx.fill();

  ctx.fillStyle = ink1;
  ctx.font = `600 28px ${fontStack}`;
  ctx.fillText('GNM Body Fit', 88, 76);

  ctx.fillStyle = ink3;
  ctx.font = `500 20px ${fontStack}`;
  ctx.textAlign = 'right';
  ctx.fillText(
    options.lang === 'zh-TW' ? '100% 裝置內離線運算 · 無原照輸出' : '100% On-Device · Faceless 3D Export',
    W - 64,
    74,
  );
  ctx.textAlign = 'left';

  // Hairline rule under header
  ctx.strokeStyle = border;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(64, 108);
  ctx.lineTo(W - 64, 108);
  ctx.stroke();

  // Render Front + Side 3D snapshots offscreen
  const snapW = isPortrait ? 460 : 300;
  const snapH = isPortrait ? 720 : 440;
  const frontSnap = Body3DEngine.renderOffscreenSnapshot(model, {
    width: snapW,
    height: snapH,
    yaw: 0.24,
    theme: options.theme,
    highlightKeys: ['chest', 'waist', 'hip'],
  });
  const sideSnap = Body3DEngine.renderOffscreenSnapshot(model, {
    width: snapW,
    height: snapH,
    yaw: -Math.PI / 2,
    theme: options.theme,
    highlightKeys: ['chest', 'waist', 'hip'],
  });

  if (isPortrait) {
    // 4:5 layout: Front & Side 3D models on top, clean measurement strip below
    ctx.drawImage(frontSnap, 64, 140, snapW, snapH);
    ctx.drawImage(sideSnap, W - 64 - snapW, 140, snapW, snapH);

    // Subtle labels under views
    ctx.fillStyle = ink3;
    ctx.font = `500 18px ${fontStack}`;
    ctx.textAlign = 'center';
    ctx.fillText(options.lang === 'zh-TW' ? '正面 3D' : 'FRONT 3D', 64 + snapW / 2, 886);
    ctx.fillText(options.lang === 'zh-TW' ? '側面 3D' : 'SIDE 3D', W - 64 - snapW / 2, 886);
    ctx.textAlign = 'left';

    // Summary surface
    const cardY = 928;
    const cardH = 310;
    ctx.fillStyle = surface;
    ctx.strokeStyle = border;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.roundRect(64, cardY, W - 128, cardH, 24);
    ctx.fill();
    ctx.stroke();

    if (options.hideNumbers) {
      ctx.fillStyle = ink1;
      ctx.font = `600 34px ${fontStack}`;
      ctx.fillText(
        options.lang === 'zh-TW' ? '3D 體型比例模型' : '3D Body Proportion Model',
        104,
        cardY + 126,
      );
      ctx.fillStyle = ink2;
      ctx.font = `400 22px ${fontStack}`;
      ctx.fillText(
        options.lang === 'zh-TW'
          ? '已隱藏個人尺寸數值 · 僅展示無臉素色 3D 網格'
          : 'Personal measurements hidden · Faceless 3D silhouette only',
        104,
        cardY + 178,
      );
    } else {
      const colW = (W - 208) / 3;
      CARD_KEYS.forEach((key, idx) => {
        const col = idx % 3;
        const row = Math.floor(idx / 3);
        const x = 104 + col * colW;
        const y = cardY + 68 + row * 134;
        const label = MEASUREMENT_BY_ID[key]?.label[options.lang] ?? key;
        const cm = model.values_cm[key] ?? 0;

        ctx.fillStyle = ink2;
        ctx.font = `500 20px ${fontStack}`;
        ctx.fillText(label, x, y);

        ctx.fillStyle = key === 'waist' ? accent : ink1;
        ctx.font = `600 46px ${fontStack}`;
        ctx.fillText(`${formatLength(cm, options.unit)}`, x, y + 54);

        const numW = ctx.measureText(`${formatLength(cm, options.unit)}`).width;
        ctx.fillStyle = ink3;
        ctx.font = `500 22px ${fontStack}`;
        ctx.fillText(` ${options.unit}`, x + numW, y + 54);
      });
    }

    // Footer
    ctx.fillStyle = ink3;
    ctx.font = `400 18px ${fontStack}`;
    ctx.fillText('verliererk.github.io/gnm-body-fit', 64, H - 48);
  } else {
    // 16:9 layout: Left front/side models, Right measurement list
    ctx.drawImage(frontSnap, 48, 126, snapW, snapH);
    ctx.drawImage(sideSnap, 336, 126, snapW, snapH);

    const panelX = 670;
    const panelW = W - panelX - 64;
    const panelY = 136;
    const panelH = H - 186;
    ctx.fillStyle = surface;
    ctx.strokeStyle = border;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.roundRect(panelX, panelY, panelW, panelH, 20);
    ctx.fill();
    ctx.stroke();

    if (options.hideNumbers) {
      ctx.fillStyle = ink1;
      ctx.font = `600 30px ${fontStack}`;
      ctx.fillText(options.lang === 'zh-TW' ? '3D 體型比例' : '3D Body Proportions', panelX + 32, panelY + 185);
      ctx.fillStyle = ink2;
      ctx.font = `400 19px ${fontStack}`;
      ctx.fillText(
        options.lang === 'zh-TW' ? '已隱藏數值 · 照片不離開裝置' : 'Numbers hidden · Computed locally',
        panelX + 32,
        panelY + 228,
      );
    } else {
      CARD_KEYS.forEach((key, idx) => {
        const y = panelY + 66 + idx * 78;
        const label = MEASUREMENT_BY_ID[key]?.label[options.lang] ?? key;
        const cm = model.values_cm[key] ?? 0;

        if (idx > 0) {
          ctx.strokeStyle = border;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(panelX + 28, y - 42);
          ctx.lineTo(panelX + panelW - 28, y - 42);
          ctx.stroke();
        }
        ctx.fillStyle = ink2;
        ctx.font = `500 22px ${fontStack}`;
        ctx.fillText(label, panelX + 30, y);

        ctx.textAlign = 'right';
        ctx.fillStyle = key === 'waist' ? accent : ink1;
        ctx.font = `600 30px ${fontStack}`;
        ctx.fillText(`${formatLength(cm, options.unit)} ${options.unit}`, panelX + panelW - 30, y);
        ctx.textAlign = 'left';
      });
    }
  }

  return canvas;
}
