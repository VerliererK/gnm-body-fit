export type BodyZone = 'whole' | 'head_neck' | 'torso' | 'arms' | 'legs';
export type MeasurementType = 'girth' | 'length' | 'height' | 'width' | 'depth' | 'arc';
export type PackId = 'core' | 'apparel' | 'tailor' | 'athletic';
export type Phase1Tab = 'core' | 'upper' | 'lower' | 'all';
export type Unit = 'cm' | 'in';
export type Lang = 'zh-TW' | 'en';

export type CameraPresetId =
  | 'full_angle'
  | 'full_front'
  | 'neck_head'
  | 'shoulder_front'
  | 'torso_3q'
  | 'torso_side'
  | 'torso_back'
  | 'arm_left'
  | 'wrist_left'
  | 'leg_upper'
  | 'leg_lower';

export interface CameraPreset {
  yaw: number;
  pitch: number;
  targetY: number; // normalized [0..1] along body height
  zoom: number;
}

export interface MeasurementDefinition {
  id: string;
  zone: BodyZone;
  phase1Group: 'core' | 'upper' | 'lower' | 'whole';
  type: MeasurementType;
  label: { 'zh-TW': string; en: string };
  shortContext: { 'zh-TW': string; en: string };
  description: { 'zh-TW': string; en: string };
  aliases: string[];
  packs: PackId[];
  sortOrder: number;
  defaultCameraPreset: CameraPresetId;
  overlaySupported?: boolean;
  unitPrecision: { cm: number; in: number };
  isoCode?: string;
}

export const CAMERA_PRESETS: Record<CameraPresetId, CameraPreset> = {
  full_angle: { yaw: 0.38, pitch: 0.06, targetY: 0.5, zoom: 1.0 },
  full_front: { yaw: 0.0, pitch: 0.0, targetY: 0.5, zoom: 1.0 },
  neck_head: { yaw: 0.28, pitch: 0.08, targetY: 0.85, zoom: 2.1 },
  shoulder_front: { yaw: 0.0, pitch: 0.03, targetY: 0.74, zoom: 1.45 },
  torso_3q: { yaw: 0.36, pitch: 0.04, targetY: 0.56, zoom: 1.22 },
  torso_side: { yaw: -Math.PI / 2, pitch: 0.0, targetY: 0.56, zoom: 1.25 },
  torso_back: { yaw: Math.PI, pitch: 0.03, targetY: 0.62, zoom: 1.45 },
  arm_left: { yaw: 0.45, pitch: 0.04, targetY: 0.64, zoom: 1.65 },
  wrist_left: { yaw: 0.42, pitch: 0.06, targetY: 0.5, zoom: 2.25 },
  leg_upper: { yaw: 0.3, pitch: 0.04, targetY: 0.38, zoom: 1.65 },
  leg_lower: { yaw: 0.3, pitch: 0.05, targetY: 0.19, zoom: 1.95 },
};

export const MEASUREMENTS: readonly MeasurementDefinition[] = [
  {
    id: 'chest',
    zone: 'torso',
    phase1Group: 'core',
    type: 'girth',
    label: { 'zh-TW': '胸圍', en: 'Chest' },
    shortContext: { 'zh-TW': '胸部最寬處水平圍度', en: 'Fullest horizontal chest girth' },
    description: {
      'zh-TW': '通過胸廓最寬處的水平拉緊皮尺圍度，排除雙臂。',
      en: 'Taut horizontal tape around the fullest chest level, arms excluded.',
    },
    aliases: ['胸', '上胸', '三圍', 'chest', 'bust'],
    packs: ['core', 'apparel', 'tailor', 'athletic'],
    sortOrder: 10,
    defaultCameraPreset: 'torso_3q',
    overlaySupported: true,
    unitPrecision: { cm: 1, in: 1 },
    isoCode: 'ISO 8559-1 §5.3.6',
  },
  {
    id: 'natural_waist',
    zone: 'torso',
    phase1Group: 'core',
    type: 'girth',
    label: { 'zh-TW': '最細腰圍', en: 'Natural waist' },
    shortContext: { 'zh-TW': '腰部最窄處', en: 'Narrowest torso crease' },
    description: {
      'zh-TW': '在軀幹搜尋範圍內量得的最細水平圍度，不含雙臂。',
      en: 'Smallest horizontal torso circumference within the waist band.',
    },
    aliases: ['自然腰', '細腰', '高腰', '腰', 'natural waist', 'waist'],
    packs: ['core', 'apparel', 'tailor', 'athletic'],
    sortOrder: 20,
    defaultCameraPreset: 'torso_3q',
    overlaySupported: true,
    unitPrecision: { cm: 1, in: 1 },
    isoCode: 'ISO 8559-1 §5.3.10',
  },
  {
    id: 'waist',
    zone: 'torso',
    phase1Group: 'core',
    type: 'girth',
    label: { 'zh-TW': '參考腰圍', en: 'Waist' },
    shortContext: { 'zh-TW': 'BodyM 基準高度腰圍', en: 'Reference waist level' },
    description: {
      'zh-TW': '對齊 BodyM 參考高度的水平腰圍，適合對照成衣腰頭。',
      en: 'Horizontal waist circumference at the BodyM reference elevation.',
    },
    aliases: ['腰圍', '中腰', '三圍', '腰', 'waist'],
    packs: ['core', 'apparel', 'tailor', 'athletic'],
    sortOrder: 30,
    defaultCameraPreset: 'torso_3q',
    overlaySupported: true,
    unitPrecision: { cm: 1, in: 1 },
    isoCode: 'ISO 8559-1 §5.3.11',
  },
  {
    id: 'hip',
    zone: 'torso',
    phase1Group: 'core',
    type: 'girth',
    label: { 'zh-TW': '臀圍', en: 'Hips' },
    shortContext: { 'zh-TW': '臀部最豐滿處', en: 'Fullest seat circumference' },
    description: {
      'zh-TW': '通過臀部最寬處的水平拉緊皮尺圍度。',
      en: 'Taut horizontal tape at the fullest hip level.',
    },
    aliases: ['屁股', '骨盆', '三圍', '臀', 'hip', 'hips'],
    packs: ['core', 'apparel', 'tailor', 'athletic'],
    sortOrder: 40,
    defaultCameraPreset: 'torso_3q',
    overlaySupported: true,
    unitPrecision: { cm: 1, in: 1 },
    isoCode: 'ISO 8559-1 §5.3.13',
  },
  {
    id: 'height',
    zone: 'whole',
    phase1Group: 'whole',
    type: 'height',
    label: { 'zh-TW': '身高', en: 'Height' },
    shortContext: { 'zh-TW': '腳底至頭頂垂直高', en: 'Floor to crown' },
    description: {
      'zh-TW': '從腳底最低點到頭頂的垂直高度，依輸入值鎖定。',
      en: 'Vertical stature from soles to crown, matched to your input.',
    },
    aliases: ['身長', '高', 'height', 'stature'],
    packs: ['core', 'apparel', 'tailor'],
    sortOrder: 5,
    defaultCameraPreset: 'full_front',
    unitPrecision: { cm: 1, in: 1 },
    isoCode: 'ISO 7250-1 §4.1.2',
  },
  {
    id: 'neck',
    zone: 'head_neck',
    phase1Group: 'upper',
    type: 'girth',
    label: { 'zh-TW': '頸圍', en: 'Neck' },
    shortContext: { 'zh-TW': '襯衫領圍基準', en: 'Collar base girth' },
    description: {
      'zh-TW': '環繞頸部基底的封閉皮尺圍度。',
      en: 'Circumference around the base of the neck.',
    },
    aliases: ['領圍', '脖子', 'neck', 'collar'],
    packs: ['apparel', 'tailor', 'athletic'],
    sortOrder: 50,
    defaultCameraPreset: 'neck_head',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'shoulder_width',
    zone: 'torso',
    phase1Group: 'upper',
    type: 'width',
    label: { 'zh-TW': '肩關節寬', en: 'Shoulder breadth' },
    shortContext: { 'zh-TW': '左右肩關節中心距', en: 'Between shoulder joints' },
    description: {
      'zh-TW': '左右肩關節中心的空間直線距離，從正面檢視最清楚。',
      en: 'Straight-line distance between left and right shoulder joint centres.',
    },
    aliases: ['肩寬', '肩膀', 'shoulder', 'breadth'],
    packs: ['apparel', 'tailor'],
    sortOrder: 60,
    defaultCameraPreset: 'shoulder_front',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'arm_length',
    zone: 'arms',
    phase1Group: 'upper',
    type: 'length',
    label: { 'zh-TW': '手臂長', en: 'Arm length' },
    shortContext: { 'zh-TW': '肩→肘→腕兩段加總', en: 'Shoulder to elbow to wrist' },
    description: {
      'zh-TW': '左肩至左手肘與左手肘至左手腕兩段關節中心距離之和。',
      en: 'Sum of upper arm and forearm joint-centre lengths along the left arm.',
    },
    aliases: ['袖長', '臂長', '手長', 'sleeve', 'arm'],
    packs: ['apparel', 'tailor'],
    sortOrder: 70,
    defaultCameraPreset: 'arm_left',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'upper_arm_length',
    zone: 'arms',
    phase1Group: 'upper',
    type: 'length',
    label: { 'zh-TW': '上臂長', en: 'Upper arm length' },
    shortContext: { 'zh-TW': '左肩至左手肘', en: 'Shoulder to elbow' },
    description: {
      'zh-TW': '左肩關節中心至左手肘關節中心的直線距離。',
      en: 'Distance between left shoulder and elbow joint centres.',
    },
    aliases: ['大臂長', '上臂', 'upper arm'],
    packs: ['tailor'],
    sortOrder: 80,
    defaultCameraPreset: 'arm_left',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'forearm_length',
    zone: 'arms',
    phase1Group: 'upper',
    type: 'length',
    label: { 'zh-TW': '前臂長', en: 'Forearm length' },
    shortContext: { 'zh-TW': '左手肘至左手腕', en: 'Elbow to wrist' },
    description: {
      'zh-TW': '左手肘關節中心至左手腕關節中心的直線距離。',
      en: 'Distance between left elbow and wrist joint centres.',
    },
    aliases: ['小臂長', '前臂', 'forearm length'],
    packs: ['tailor'],
    sortOrder: 90,
    defaultCameraPreset: 'arm_left',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'bicep',
    zone: 'arms',
    phase1Group: 'upper',
    type: 'girth',
    label: { 'zh-TW': '上臂圍', en: 'Bicep' },
    shortContext: { 'zh-TW': '垂直於上臂軸線', en: 'Perpendicular upper arm girth' },
    description: {
      'zh-TW': '垂直於左上臂軸線的拉緊皮尺圍度。',
      en: 'Cross-sectional circumference perpendicular to the left upper arm.',
    },
    aliases: ['二頭', '大臂圍', '手臂粗', 'bicep'],
    packs: ['apparel', 'tailor', 'athletic'],
    sortOrder: 100,
    defaultCameraPreset: 'arm_left',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'forearm',
    zone: 'arms',
    phase1Group: 'upper',
    type: 'girth',
    label: { 'zh-TW': '前臂圍', en: 'Forearm' },
    shortContext: { 'zh-TW': '小臂最豐滿處', en: 'Forearm girth' },
    description: {
      'zh-TW': '垂直於左前臂軸線的拉緊皮尺圍度。',
      en: 'Cross-sectional circumference perpendicular to the left forearm.',
    },
    aliases: ['小臂圍', 'forearm'],
    packs: ['tailor', 'athletic'],
    sortOrder: 110,
    defaultCameraPreset: 'arm_left',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'wrist',
    zone: 'arms',
    phase1Group: 'upper',
    type: 'girth',
    label: { 'zh-TW': '手腕圍', en: 'Wrist' },
    shortContext: { 'zh-TW': '袖口／錶帶參考', en: 'Wrist cuff girth' },
    description: {
      'zh-TW': '左手腕關節處的垂直截面圍度。',
      en: 'Circumference around the left wrist joint.',
    },
    aliases: ['腕圍', '袖口', '錶帶', 'wrist'],
    packs: ['tailor', 'athletic'],
    sortOrder: 120,
    defaultCameraPreset: 'wrist_left',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'crotch_height',
    zone: 'legs',
    phase1Group: 'lower',
    type: 'height',
    label: { 'zh-TW': '胯高', en: 'Crotch height' },
    shortContext: { 'zh-TW': '地面至胯下垂直高', en: 'Floor to crotch (inseam ref)' },
    description: {
      'zh-TW': '從腳底最低點量到胯下最低點的垂直高度，近似褲內長上限。',
      en: 'Vertical height from floor to crotch, useful as an inseam reference.',
    },
    aliases: ['褲長', '內長', '腿內長', 'inseam', 'crotch'],
    packs: ['apparel', 'tailor'],
    sortOrder: 130,
    defaultCameraPreset: 'full_front',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'thigh',
    zone: 'legs',
    phase1Group: 'lower',
    type: 'girth',
    label: { 'zh-TW': '大腿圍', en: 'Thigh' },
    shortContext: { 'zh-TW': '大腿中上段圍度', en: 'Upper thigh girth' },
    description: {
      'zh-TW': '左大腿中上段垂直於腿軸的皮尺圍度。',
      en: 'Circumference perpendicular to the left upper thigh.',
    },
    aliases: ['腿圍', '大腿粗', 'thigh'],
    packs: ['apparel', 'tailor', 'athletic'],
    sortOrder: 140,
    defaultCameraPreset: 'leg_upper',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'thigh_length',
    zone: 'legs',
    phase1Group: 'lower',
    type: 'length',
    label: { 'zh-TW': '大腿長', en: 'Thigh length' },
    shortContext: { 'zh-TW': '左髖至左膝關節', en: 'Hip to knee' },
    description: {
      'zh-TW': '左髖關節中心至左膝關節中心的直線距離。',
      en: 'Distance between left hip and knee joint centres.',
    },
    aliases: ['股骨長', 'thigh length'],
    packs: ['tailor'],
    sortOrder: 150,
    defaultCameraPreset: 'leg_upper',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'calf',
    zone: 'legs',
    phase1Group: 'lower',
    type: 'girth',
    label: { 'zh-TW': '小腿圍', en: 'Calf' },
    shortContext: { 'zh-TW': '小腿肚最寬處', en: 'Fullest calf girth' },
    description: {
      'zh-TW': '左小腿肚最豐滿處的皮尺圍度。',
      en: 'Circumference around the fullest part of the left calf.',
    },
    aliases: ['小腿肚', '靴筒', 'calf'],
    packs: ['apparel', 'tailor', 'athletic'],
    sortOrder: 160,
    defaultCameraPreset: 'leg_lower',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'shin_length',
    zone: 'legs',
    phase1Group: 'lower',
    type: 'length',
    label: { 'zh-TW': '小腿長', en: 'Shin length' },
    shortContext: { 'zh-TW': '左膝至左腳踝', en: 'Knee to ankle' },
    description: {
      'zh-TW': '左膝關節中心至左腳踝關節中心的直線距離。',
      en: 'Distance between left knee and ankle joint centres.',
    },
    aliases: ['脛骨長', 'shin length'],
    packs: ['tailor'],
    sortOrder: 170,
    defaultCameraPreset: 'leg_lower',
    unitPrecision: { cm: 1, in: 1 },
  },
  {
    id: 'ankle',
    zone: 'legs',
    phase1Group: 'lower',
    type: 'girth',
    label: { 'zh-TW': '腳踝圍', en: 'Ankle' },
    shortContext: { 'zh-TW': '褲腳口參考', en: 'Ankle girth' },
    description: {
      'zh-TW': '左腳踝最細處的皮尺圍度。',
      en: 'Circumference at the narrowest part of the left ankle.',
    },
    aliases: ['踝圍', '褲腳', 'ankle'],
    packs: ['tailor', 'athletic'],
    sortOrder: 180,
    defaultCameraPreset: 'leg_lower',
    unitPrecision: { cm: 1, in: 1 },
  },
];

export const MEASUREMENT_BY_ID: Readonly<Record<string, MeasurementDefinition>> = Object.fromEntries(
  MEASUREMENTS.map((m) => [m.id, m]),
);

export const EXPORT_ORDER = [
  'height',
  'chest',
  'waist',
  'hip',
  'natural_waist',
  'shoulder_width',
  'crotch_height',
  'arm_length',
  'thigh',
  'calf',
  'bicep',
  'forearm',
  'wrist',
  'ankle',
  'neck',
  'upper_arm_length',
  'forearm_length',
  'thigh_length',
  'shin_length',
] as const;

export function filterMeasurementsByTab(tab: Phase1Tab): MeasurementDefinition[] {
  if (tab === 'all') {
    return [...MEASUREMENTS].sort((a, b) => a.sortOrder - b.sortOrder);
  }
  return MEASUREMENTS.filter((m) => m.phase1Group === tab).sort((a, b) => a.sortOrder - b.sortOrder);
}

export function convertFromCm(cm: number, unit: Unit): number {
  return unit === 'in' ? cm / 2.54 : cm;
}

export function formatLength(cm: number, unit: Unit, precision = 1): string {
  return convertFromCm(cm, unit).toFixed(precision);
}
