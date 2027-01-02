export type ThemeMode = 'light' | 'dark';
export type ViewSlot = 'front' | 'side';
export type ScreenId = 'landing' | 'capture' | 'explorer';

export interface TorsoRow {
  height_cm: number;
  girth_cm: number;
  width_cm: number;
  depth_cm: number;
  path_xz_m: [number, number][];
}

export interface LengthGuide {
  points: [number, number, number][];
  cm: number;
}

export interface ProjectedTape {
  near: [number, number][];
  far: [number, number][];
}

export interface ProjectionView {
  boundary: [number, number][][];
  camera: {
    axis: number;
    distance: number;
    height: number;
    scale: [number, number];
    centre: [number, number];
  };
  image_rect: [number, number, number, number];
  lines: Record<string, ProjectedTape>;
}

export interface ProjectionData {
  width: number;
  height: number;
  views: [ProjectionView, ProjectionView];
}

export interface MaskProfile {
  mask: Uint8Array;
  height_px: number;
  top: number;
  left: number;
  facing: number;
  flags: string[];
  direction: 'front' | 'side' | null;
  review?: {
    coverage?: string[];
    tilt?: number;
  };
}

export interface ViewPhotoEntry {
  canvas: HTMLCanvasElement;
  mask: Uint8Array;
  original: Uint8Array;
  source: 'ppmattingv2' | 'alpha' | 'mask';
  lighting?: string;
  edited?: boolean;
  profile: MaskProfile;
}

export interface BodyModelData {
  id: string;
  sample: 'bodym' | 'comfi' | null;
  inputs: {
    height_cm: number;
    weight_kg: number | null;
    front: string;
    side: string;
  };
  glbBuffer: ArrayBuffer;
  vertices?: Float32Array;
  faces?: Uint16Array;
  /** 115-dim GNM parameters (ready for Phase 2 parameter-only history!) */
  parameters?: Float64Array;
  values_cm: Record<string, number>;
  section_heights_cm: Record<string, number>;
  paths: Record<string, [number, number, number][]>;
  lengths: Record<string, LengthGuide>;
  torso: TorsoRow[];
  torsoEdgesBase64: string;
  bounds_cm: [number, number];
  projection: ProjectionData | null;
  sourceViews?: {
    front: ViewPhotoEntry;
    side: ViewPhotoEntry;
  };
  demoMaskUrls?: {
    front: string;
    side: string;
  };
  diagnostics: {
    iterations?: number;
    median_width_residual_mm?: (number | null)[];
    flags: string[];
    capture_advice?: string[];
    edited_views?: ViewSlot[];
    calibrated?: boolean;
  };
}

export interface JobProgress {
  step: string;
  bytes?: number;
  total?: number;
}

export type AudioCueKey =
  | 'face_front'
  | 'hold_steady'
  | 'count_3'
  | 'count_2'
  | 'count_1'
  | 'turn_side'
  | 'side_pose'
  | 'all_done'
  | 'arms_out'
  | 'step_back'
  | 'center_body';
