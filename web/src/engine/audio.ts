import type { Lang } from '../data/measurements';
import type { AudioCueKey } from './types';

/**
 * Natural offline Taiwanese Mandarin (zh-TW-HsiaoChenNeural) & English (en-US-AvaNeural)
 * voice cue player + warm Web Audio chimes. 100% static local files, zero runtime API calls.
 */
export class VoiceAndCuePlayer {
  private ctx: AudioContext | null = null;
  private currentAudio: HTMLAudioElement | null = null;
  private audioCache = new Map<string, string>();
  private lastCue = '';
  private lastSpokenAt = 0;

  private ensureContext(): AudioContext | null {
    try {
      if (!this.ctx) {
        const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        if (!AudioCtx) return null;
        this.ctx = new AudioCtx();
      }
      if (this.ctx.state === 'suspended') {
        void this.ctx.resume();
      }
      return this.ctx;
    } catch {
      return null;
    }
  }

  /** Warm, musical marimba-like Web Audio chimes (replaces harsh raw sine beeps). */
  playChime(kind: 'tick' | 'turn' | 'done' | 'shutter'): void {
    const ctx = this.ensureContext();
    if (!ctx) return;

    const now = ctx.currentTime;
    const notes: Array<{ freq: number; delay: number; dur: number; gain: number }> =
      kind === 'tick'
        ? [{ freq: 587.33, delay: 0, dur: 0.14, gain: 0.14 }] // D5 soft click
        : kind === 'shutter'
          ? [
              { freq: 880, delay: 0, dur: 0.09, gain: 0.16 },
              { freq: 1174.66, delay: 0.05, dur: 0.16, gain: 0.12 },
            ]
          : kind === 'turn'
            ? [
                { freq: 587.33, delay: 0, dur: 0.16, gain: 0.15 },
                { freq: 783.99, delay: 0.16, dur: 0.24, gain: 0.17 }, // D5 -> G5 inviting rise
              ]
            : [
                { freq: 523.25, delay: 0, dur: 0.18, gain: 0.14 },
                { freq: 659.25, delay: 0.11, dur: 0.22, gain: 0.15 },
                { freq: 783.99, delay: 0.22, dur: 0.42, gain: 0.16 }, // C5-E5-G5 warm resolution
              ];

    for (const note of notes) {
      try {
        const osc = ctx.createOscillator();
        const overtone = ctx.createOscillator();
        const gain = ctx.createGain();
        const overGain = ctx.createGain();

        osc.type = 'sine';
        osc.frequency.value = note.freq;
        overtone.type = 'triangle';
        overtone.frequency.value = note.freq * 2;

        const t0 = now + note.delay;
        gain.gain.setValueAtTime(0.0001, t0);
        gain.gain.linearRampToValueAtTime(note.gain, t0 + 0.012);
        gain.gain.exponentialRampToValueAtTime(0.0001, t0 + note.dur);

        overGain.gain.setValueAtTime(0.0001, t0);
        overGain.gain.linearRampToValueAtTime(note.gain * 0.18, t0 + 0.008);
        overGain.gain.exponentialRampToValueAtTime(0.0001, t0 + note.dur * 0.55);

        osc.connect(gain).connect(ctx.destination);
        overtone.connect(overGain).connect(ctx.destination);

        osc.start(t0);
        overtone.start(t0);
        osc.stop(t0 + note.dur + 0.02);
        overtone.stop(t0 + note.dur + 0.02);
      } catch {
        // Optional audio must never interrupt capture
      }
    }
  }

  /** Play pre-generated natural Taiwanese Mandarin (zh-TW) or English offline MP3 clip. */
  async speak(cue: AudioCueKey, lang: Lang, force = false): Promise<void> {
    const now = performance.now();
    const cooldown = cue === this.lastCue ? 6500 : 1800;
    if (!force && now - this.lastSpokenAt < cooldown) return;

    this.stopSpeech();
    this.lastCue = cue;
    this.lastSpokenAt = now;

    const url = new URL(`./audio/${lang}/${cue}.mp3`, window.location.href).href;
    const key = `${lang}:${cue}`;
    if (!this.audioCache.has(key)) {
      this.audioCache.set(key, url);
    }

    try {
      const audio = new Audio(this.audioCache.get(key)!);
      audio.preload = 'auto';
      this.currentAudio = audio;
      await audio.play();
    } catch {
      // Autoplay restriction or missing clip: chime still provides clear feedback
    }
  }

  stopSpeech(): void {
    if (this.currentAudio) {
      try {
        this.currentAudio.pause();
        this.currentAudio.currentTime = 0;
      } catch {
        // ignore
      }
      this.currentAudio = null;
    }
  }

  dispose(): void {
    this.stopSpeech();
    if (this.ctx) {
      void this.ctx.close().catch(() => {});
      this.ctx = null;
    }
  }
}

export const cuePlayer = new VoiceAndCuePlayer();
