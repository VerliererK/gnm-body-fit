import { describe, expect, it } from 'vitest';
import {
  CAMERA_PRESETS,
  convertFromCm,
  EXPORT_ORDER,
  filterMeasurementsByTab,
  formatLength,
  MEASUREMENT_BY_ID,
  MEASUREMENTS,
} from './measurements';

describe('measurements catalog', () => {
  it('defines all 19 canonical GNM export measurements with valid camera presets', () => {
    expect(MEASUREMENTS).toHaveLength(19);
    for (const id of EXPORT_ORDER) {
      const def = MEASUREMENT_BY_ID[id];
      expect(def, `Missing definition for ${id}`).toBeDefined();
      expect(CAMERA_PRESETS[def!.defaultCameraPreset]).toBeDefined();
      expect(def!.label['zh-TW'].length).toBeGreaterThan(0);
      expect(def!.label.en.length).toBeGreaterThan(0);
    }
  });

  it('partitions Phase 1 tabs cleanly with core=4, upper=8, lower=6, all=19', () => {
    expect(filterMeasurementsByTab('core').map((m) => m.id)).toEqual([
      'chest',
      'natural_waist',
      'waist',
      'hip',
    ]);
    expect(filterMeasurementsByTab('upper')).toHaveLength(8);
    expect(filterMeasurementsByTab('lower')).toHaveLength(6);
    expect(filterMeasurementsByTab('all')).toHaveLength(19);
  });

  it('converts cm and inches accurately', () => {
    expect(convertFromCm(25.4, 'in')).toBeCloseTo(10, 6);
    expect(formatLength(78.3, 'cm')).toBe('78.3');
    expect(formatLength(78.3, 'in')).toBe('30.8');
  });
});
