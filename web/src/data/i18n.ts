import type { Lang } from './measurements';

export const COPY = {
  brand: { 'zh-TW': 'GNM Body Fit', en: 'GNM Body Fit' },
  privacyBadge: {
    'zh-TW': '100% 裝置內離線運算 · 照片絕不上傳',
    en: '100% on-device & offline · Photos never leave your device',
  },
  heroTitle: {
    'zh-TW': '兩張照片，離線建出你的 3D 身形',
    en: 'Two photos. Your 3D body, computed offline.',
  },
  heroSubtitle: {
    'zh-TW': '輸入身高並拍下正、側面全身照，即可在裝置內估算 19 項尺寸與立體網格。',
    en: 'Enter your height and capture front & side views to estimate 19 dimensions locally.',
  },
  ctaStart: { 'zh-TW': '建立我的 3D 身形', en: 'Create my 3D model' },
  ctaExploreDemo: { 'zh-TW': '檢視完整 19 項尺寸', en: 'Explore all 19 measurements' },
  ctaTryComfi: { 'zh-TW': '試跑實拍去背範例', en: 'Try real photo demo' },
  demoChip: { 'zh-TW': '公開範例 · 拖曳旋轉 3D', en: 'Public demo · Drag to orbit' },
  back: { 'zh-TW': '返回', en: 'Back' },
  mode3d: { 'zh-TW': '3D 模型', en: '3D Model' },
  modeOverlay: { 'zh-TW': '輪廓對照', en: 'Overlay' },
  freeRuler: { 'zh-TW': '自由皮尺', en: 'Free tape' },
  share: { 'zh-TW': '分享 / 匯出', en: 'Share & Export' },
  offline: { 'zh-TW': '離線資產', en: 'Offline' },
  clear: { 'zh-TW': '清除資料', en: 'Clear' },

  // Phase 1 minimalist tabs
  tabCore: { 'zh-TW': '三圍', en: 'Core' },
  tabUpper: { 'zh-TW': '上半身', en: 'Upper' },
  tabLower: { 'zh-TW': '下半身', en: 'Lower' },
  tabAll: { 'zh-TW': '全部', en: 'All' },

  // Views
  front: { 'zh-TW': '正面', en: 'Front' },
  side: { 'zh-TW': '側面', en: 'Side' },
  rear: { 'zh-TW': '背面', en: 'Back' },
  angle: { 'zh-TW': '3/4', en: '3/4' },

  // Capture flow
  stepBasics: { 'zh-TW': '1. 基本資料', en: '1. Basics' },
  stepPhotos: { 'zh-TW': '2. 正側面照', en: '2. Photos' },
  stepReview: { 'zh-TW': '3. 確認與建立', en: '3. Build' },
  heightLabel: { 'zh-TW': '赤腳身高', en: 'Barefoot height' },
  weightLabel: { 'zh-TW': '體重（選填）', en: 'Weight (optional)' },
  weightHint: {
    'zh-TW': '加填體重可將三圍平均誤差從 3.16 cm 降至 2.34 cm（BodyM 測試集）。',
    en: 'Adding weight lowers chest/waist/hip MAE from 3.16 cm to 2.34 cm on BodyM.',
  },
  heightError: { 'zh-TW': '請輸入 120 到 230 cm 之間的身高。', en: 'Enter a height between 120 and 230 cm.' },
  weightError: { 'zh-TW': '體重需介於 20 到 300 kg，或留空。', en: 'Weight must be 20–300 kg, or leave blank.' },
  selfiePair: { 'zh-TW': '正側面連拍（自動轉身指引）', en: 'Self-timer front & side pair' },
  rehearsalBtn: { 'zh-TW': '先聽語音 & 12 秒演練', en: '12s voice rehearsal' },
  takePhoto: { 'zh-TW': '開啟相機', en: 'Camera' },
  chooseAlbum: { 'zh-TW': '從相簿選圖', en: 'Album' },
  editMask: { 'zh-TW': '修正剪影', en: 'Refine mask' },
  swapViews: { 'zh-TW': '對調正側面', en: 'Swap views' },
  buildModel: { 'zh-TW': '建立 3D 身形', en: 'Build 3D model' },
  trySampleBodyM: { 'zh-TW': '載入 BodyM 剪影範例', en: 'Load BodyM silhouettes' },
  trySampleComfi: { 'zh-TW': '載入 COMFI 實拍範例', en: 'Load COMFI photos' },
  voiceGuideLabel: { 'zh-TW': '自然語音指引（台灣中文 / 英文，完全離線）', en: 'Offline natural voice prompts' },

  // Overlay
  showPhotos: { 'zh-TW': '顯示原圖對照', en: 'Show original photos' },
  showMasks: { 'zh-TW': '改看去背剪影', en: 'Show silhouettes' },
  zoomTorso: { 'zh-TW': '放大軀幹', en: 'Zoom torso' },
  fullLength: { 'zh-TW': '顯示全身', en: 'Full length' },

  // Share & Export
  shareCardTitle: { 'zh-TW': '隱私安全分享卡', en: 'Privacy-safe share card' },
  shareCardNote: {
    'zh-TW': '僅輸出無臉素色 3D 模型與選定尺寸，絕不含個人原照或 EXIF 資訊。',
    en: 'Exports only the faceless 3D mesh and selected readings—never real photos.',
  },
  hideNumbers: { 'zh-TW': '隱藏具體數字（只秀 3D 比例）', en: 'Hide numbers (3D proportions only)' },
  downloadCard: { 'zh-TW': '下載分享圖卡 (PNG)', en: 'Download share card (PNG)' },
  exportFilesTitle: { 'zh-TW': '下載模型與尺寸檔案', en: 'Download model & data' },
  sensitiveNote: {
    'zh-TW': '匯出檔包含個人身形數值，請妥善保管。非商業研究用途（BodyM CC BY-NC 4.0）。',
    en: 'Exports contain personal body metrics. Non-commercial research use (BodyM CC BY-NC 4.0).',
  },

  // Offline
  offlineTitle: { 'zh-TW': '離線模型與隱私狀態', en: 'Offline assets & privacy' },
  offlineReady: {
    'zh-TW': '所有公開模型已通過 SHA-256 驗證並快取於本機，現在可完全斷網建立 3D 模型。',
    en: 'All public models are SHA-256 verified and cached locally. Ready for offline use.',
  },
  offlineDownload: { 'zh-TW': '下載全部離線資產', en: 'Download offline assets' },
  offlinePause: { 'zh-TW': '暫停下載', en: 'Pause' },
  offlineResume: { 'zh-TW': '繼續下載', en: 'Resume' },
} as const;

export type CopyKey = keyof typeof COPY;

export function text(key: CopyKey, lang: Lang): string {
  return COPY[key][lang];
}

const ERROR_MESSAGES: Record<string, { 'zh-TW': string; en: string }> = {
  network: { 'zh-TW': '網路中斷，無法下載模型，請稍後重試。', en: 'Network interrupted while downloading model assets.' },
  integrity: { 'zh-TW': '模型完整性檢查失敗，請重新下載。', en: 'Asset SHA-256 verification failed. Please retry.' },
  storage: { 'zh-TW': '裝置儲存空間不足或瀏覽器停用了網站快取。', en: 'Insufficient storage or site storage is disabled.' },
  simdRequired: { 'zh-TW': '此瀏覽器不支援 WebAssembly SIMD，無法自動去背；可改用黑白剪影或透明圖。', en: 'WebAssembly SIMD is required for photo matting; masks still work.' },
  decode: { 'zh-TW': '無法讀取這張圖片，若是 HEIC 請改轉 JPEG 或 PNG。', en: 'Could not decode this image. Try JPEG or PNG.' },
  size: { 'zh-TW': '圖片解析度過小或檔案過大（上限 50 MB）。', en: 'Image resolution is too small or file exceeds 50 MB.' },
  empty: { 'zh-TW': '圖片中找不到完整人物輪廓，請換一張背景較單純的全身照。', en: 'No person silhouette detected. Try a clearer full-body photo.' },
  area: { 'zh-TW': '人物面積過小或過大，請保持約 3–4 公尺全身入鏡。', en: 'Person area out of range. Keep full body framed from 3–4 m.' },
  tiny: { 'zh-TW': '人物太小，請靠近一點再拍。', en: 'Subject is too small in the frame.' },
  cropped: { 'zh-TW': '頭頂或腳底可能被裁切，建議保留上下留白。', en: 'Head or feet may be cropped. Leave margin top and bottom.' },
  duplicate: { 'zh-TW': '正面與側面似乎是同一張照片，請分別提供正面與 90° 側面。', en: 'Front and side appear identical. Provide both front and 90° side.' },
  swapped: { 'zh-TW': '正側面順序可能放反了，建議按「對調正側面」。', en: 'Front and side views may be swapped.' },
  two_front: { 'zh-TW': '兩張看起來都是正面照，側面請轉滿 90°。', en: 'Both photos look like front views. Turn 90° for the side view.' },
  two_side: { 'zh-TW': '兩張看起來都是側面照，正面請面向鏡頭。', en: 'Both photos look like side views. Face the camera for front.' },
  dark: { 'zh-TW': '畫面偏暗，建議補光後重拍。', en: 'Photo is too dark. Add light and retake.' },
  bright: { 'zh-TW': '畫面過亮曝光，請避開強光逆光。', en: 'Photo is overexposed. Avoid harsh backlight.' },
  flat: { 'zh-TW': '背景與衣物反差過低，請換有反差的背景。', en: 'Low contrast between subject and background.' },
  cancelled: { 'zh-TW': '已取消處理。', en: 'Operation cancelled.' },
  runtime: { 'zh-TW': '推論執行發生錯誤，請重試。', en: 'Inference runtime error. Please try again.' },
  worker: { 'zh-TW': '背景運算中斷，請重新操作。', en: 'Background worker stopped. Please retry.' },
};

export function errorMessage(code: string, lang: Lang): string {
  const entry = ERROR_MESSAGES[code] ?? ERROR_MESSAGES.runtime;
  return entry ? entry[lang] : lang === 'zh-TW' ? '推論執行發生錯誤，請重試。' : 'Inference error. Please retry.';
}

const FLAG_MESSAGES: Record<string, { 'zh-TW': string; en: string }> = {
  cropped: { 'zh-TW': '人物靠近上下邊緣，請確認頭頂與腳底完整入鏡。', en: 'Subject is close to top/bottom edge. Check head and feet.' },
  edges: { 'zh-TW': '人物靠近左右邊緣，建議保留留白。', en: 'Subject is close to left/right edges.' },
  arms: { 'zh-TW': '正面手臂貼近腰部，建議雙臂微張約 25–35°。', en: 'Front arms are close to waist. Hold arms out ~25–35°.' },
  raised: { 'zh-TW': '正面手臂舉得偏高，自然微張即可。', en: 'Arms appear raised too high.' },
  stance: { 'zh-TW': '雙腳站距偏寬或偏窄，自然與髖同寬即可。', en: 'Stance width looks unusual; stand hip-width apart.' },
  side_pose: { 'zh-TW': '側面站姿或轉身角度可能未滿 90°。', en: 'Side pose may not be turned a full 90°.' },
  side_gap: { 'zh-TW': '側面手臂或衣物輪廓有空隙，建議在剪影檢查確認。', en: 'Gap detected in side silhouette; verify in mask editor.' },
  tilt_up: { 'zh-TW': '鏡頭似乎偏仰拍，建議固定在腰部高度保持水平。', en: 'Camera appears tilted upward; keep phone level at waist height.' },
  tilt_down: { 'zh-TW': '鏡頭似乎偏俯拍，建議降低至腰部高度保持水平。', en: 'Camera appears tilted downward; lower phone to waist height.' },
  residual: { 'zh-TW': '輪廓殘差偏高，重要尺寸建議用皮尺複核。', en: 'Outline residual is elevated; double-check key dimensions.' },
};

export function flagMessage(code: string, lang: Lang): string | null {
  return FLAG_MESSAGES[code]?.[lang] ?? null;
}
