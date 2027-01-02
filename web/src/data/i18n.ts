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
  shareCardBtn: { 'zh-TW': '分享圖卡', en: 'Share card' },
  downloadCard: { 'zh-TW': '下載分享圖卡 (PNG)', en: 'Download share card (PNG)' },
  downloadCardShort: { 'zh-TW': '下載 PNG', en: 'Download PNG' },
  shareUnavailable: {
    'zh-TW': '此裝置暫不支援原生分享，請改用下載。',
    en: 'Native sharing is unavailable here. Use download instead.',
  },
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

/** Unified voice prompts & on-screen captions shared between rehearsal and live capture. */
export const VOICE_GUIDANCE = {
  face_front: {
    'zh-TW': '請面向鏡頭站好，雙手稍微張開。',
    en: 'Face the camera, arms slightly out.',
  },
  turn_side: {
    'zh-TW': '轉九十度，雙腳前後對齊，手臂放鬆，平視前方。',
    en: 'Turn ninety degrees. Align your feet, relax your arms, look ahead.',
  },
  side_pose: {
    'zh-TW': '雙腳前後對齊，手臂放鬆，平視前方。',
    en: 'Align your feet, relax your arms, look ahead.',
  },
  all_done: {
    'zh-TW': '兩張都拍好了，可以過來看照片囉。',
    en: 'Both photos are done. You can review them now.',
  },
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

export const ALL_SOLVER_WARNING_FLAGS = [
  'small',
  'cropped',
  'edges',
  'multiple',
  'arms',
  'raised',
  'stance',
  'side_pose',
  'side_gap',
  'order',
  'alignment',
  'shape',
  'unstable',
  'residual',
  'limit',
  'height',
  'weight',
  'conflict',
] as const;

const FLAG_MESSAGES: Record<string, { 'zh-TW': string; en: string }> = {
  // All 18 WASM solver warning flags (wasm/mesh.mjs)
  small: {
    'zh-TW': '人物偏小，請靠近一點，或選用解析度較高的原圖。',
    en: 'Subject looks small. Move closer or choose a higher-resolution original.',
  },
  cropped: {
    'zh-TW': '頭頂或腳底碰到邊緣。請退後半步，上下各留約一成空間。',
    en: 'Head or feet touch the frame edge. Step back and leave ~10% margin top and bottom.',
  },
  edges: {
    'zh-TW': '輪廓碰到畫面側邊。請在兩側留白，讓雙手與指尖完整入鏡。',
    en: 'Outline reaches the side edge. Leave margin on both sides so hands stay visible.',
  },
  multiple: {
    'zh-TW': '偵測到另一個大區塊，請確認只有一人，且剪影未連到背景。',
    en: 'Another large region was detected. Ensure only one person is in frame and masks are clean.',
  },
  arms: {
    'zh-TW': '腰側和手臂可能重疊。請將雙臂向外張開微離身體，讓腰側露出空隙。',
    en: 'Arms may overlap the waist. Hold arms slightly away from the torso to leave a clear gap.',
  },
  raised: {
    'zh-TW': '雙手舉得偏高，請放低至腰線以下，雙臂自然微張即可。',
    en: 'Hands appear raised too high. Lower them below the waist with arms slightly out.',
  },
  stance: {
    'zh-TW': '小腿之間看不到空隙，請讓雙腳自然分開約與髖同寬。',
    en: 'No clear gap between the legs. Stand naturally with feet hip-width apart.',
  },
  side_pose: {
    'zh-TW': '側面輪廓偏寬，請確認肩膀與髖部一起轉滿 90°。',
    en: 'Side outline looks broad. Ensure shoulders and hips turned a full 90° together.',
  },
  side_gap: {
    'zh-TW': '側面出現多重輪廓，請前後對齊雙腳、手臂自然垂放身側。',
    en: 'Multiple outlines detected in side view. Align feet and relax arms along your sides.',
  },
  order: {
    'zh-TW': '請核對正面與側面照片是否放反。',
    en: 'Check whether the front and side photos are reversed.',
  },
  alignment: {
    'zh-TW': '側面小腿輪廓偏寬，請確認雙腳未前後錯開且已轉滿 90°。',
    en: 'Lower legs look wide from the side. Check that feet align and the turn is a full 90°.',
  },
  shape: {
    'zh-TW': '輪廓與訓練資料差異較大，建議改穿合身衣物、確認正側面角度並於輪廓對照／遮罩編輯器複核剪影。',
    en: 'This outline differs from training data. Check fitted clothing, camera angle, and inspect masks in Overlay or Mask Editor.',
  },
  unstable: {
    'zh-TW': '校正模型的估計差距較大，建議先檢查正側面剪影是否有殘缺，或重新拍攝並以皮尺複核關鍵圍度。',
    en: 'Calibration models disagree. Inspect front/side silhouettes for gaps or retake the photos and verify key girths with a tape.',
  },
  residual: {
    'zh-TW': '3D 模型與照片軀幹輪廓差距偏大，請核對身高、姿勢與剪影。',
    en: 'Fitted mesh differs from torso outlines. Check height, posture, and silhouettes.',
  },
  limit: {
    'zh-TW': '估算結果接近模型可表達範圍，重要尺寸建議用皮尺複核。',
    en: 'Shape is near the model range limits. Double-check key dimensions with a tape.',
  },
  height: {
    'zh-TW': '這個身高在訓練資料中較少見，請確認輸入值與單位（cm）。',
    en: 'This height is uncommon in training data. Double-check the entered value and unit.',
  },
  weight: {
    'zh-TW': '這組身高與體重組合較少見，請核對輸入數值與單位（kg）。',
    en: 'This height and weight combination is uncommon. Verify entered values and units.',
  },
  conflict: {
    'zh-TW': '部分圍度與照片預測出現落差，建議檢查身高體重與剪影，必要時重新拍攝並用皮尺複核。',
    en: 'Some girths conflict with photo predictions. Check height/weight and masks, or retake photos and verify with a tape.',
  },
  // Photo framing, coverage, lighting, and combined camera tilt warnings
  head: {
    'zh-TW': '剪影可能少了頭頂。請在遮罩編輯器對照原圖補回，若原圖已裁切請重拍這張。',
    en: 'The crown of the head may be missing. Restore visible parts in Mask Editor or retake if cropped.',
  },
  feet: {
    'zh-TW': '剪影可能少了腳底。請確認腳跟與腳尖完整，若原圖已裁切請重拍這張。',
    en: 'Heels or toes may be missing. Restore in Mask Editor or retake if cropped.',
  },
  tilt_high: {
    'zh-TW': '輪廓可能受俯拍影響。若鏡頭由上往下拍，請降至腰部高度保持水平重拍。',
    en: 'Outline may be affected by downward tilt. Lower the camera to waist height and keep it level.',
  },
  tilt_low: {
    'zh-TW': '輪廓可能受仰拍影響。若鏡頭由下往上拍，請升至腰部高度保持水平重拍。',
    en: 'Outline may be affected by upward tilt. Raise the camera to waist height and keep it level.',
  },
  tilt_down: {
    'zh-TW': '輪廓可能受俯拍影響。若鏡頭由上往下拍，請降至腰部高度保持水平重拍。',
    en: 'Outline may be affected by downward tilt. Lower the camera to waist height and keep it level.',
  },
  tilt_up: {
    'zh-TW': '輪廓可能受仰拍影響。若鏡頭由下往上拍，請升至腰部高度保持水平重拍。',
    en: 'Outline may be affected by upward tilt. Raise the camera to waist height and keep it level.',
  },
  dark: {
    'zh-TW': '畫面偏暗，請確認鏡頭未受遮擋並均勻補光。',
    en: 'Frame is too dark. Ensure even lighting and retake.',
  },
  bright: {
    'zh-TW': '畫面過亮曝光，請避開直射鏡頭的強光。',
    en: 'Frame is too bright. Avoid direct backlight into the lens.',
  },
  flat: {
    'zh-TW': '背景與衣物反差過低，看不清輪廓，請換對比較明顯的背景。',
    en: 'Low contrast between clothes and background. Try a more contrasting backdrop.',
  },
  frontOnly: {
    'zh-TW': '這張看起來像側面照，請改用面向鏡頭的正面照。',
    en: 'This looks like a side view. Replace with a front-facing photo.',
  },
  sideOnly: {
    'zh-TW': '這張看起來像正面照，請改用轉滿 90° 的側面照。',
    en: 'This looks like a front view. Replace with a 90° side photo.',
  },
};

export function flagMessage(code: string, lang: Lang): string | null {
  const prefixed = /^(front|side)_(head|feet|dark|bright|flat)$/.exec(code);
  if (prefixed) {
    const slotLabel =
      prefixed[1] === 'front'
        ? lang === 'zh-TW'
          ? '正面'
          : 'Front'
        : lang === 'zh-TW'
          ? '側面'
          : 'Side';
    const base = FLAG_MESSAGES[prefixed[2]!]?.[lang];
    return base ? `${slotLabel} · ${base}` : null;
  }
  return FLAG_MESSAGES[code]?.[lang] ?? null;
}
