import type { Lang } from '../data/measurements';
import type { AudioCueKey } from './types';

function decodeAudioBuffer(ctx: AudioContext, raw: ArrayBuffer): Promise<AudioBuffer> {
  // Support both promise-based and legacy WebKit callback-based decodeAudioData.
  return new Promise<AudioBuffer>((resolve, reject) => {
    let settled = false;
    const onSuccess = (buf: AudioBuffer) => {
      if (settled) return;
      settled = true;
      resolve(buf);
    };
    const onError = (err: unknown) => {
      if (settled) return;
      settled = true;
      reject(err instanceof Error ? err : new Error('decodeAudioData failed'));
    };
    try {
      const maybePromise = ctx.decodeAudioData(raw.slice(0), onSuccess, onError);
      if (maybePromise && typeof maybePromise.then === 'function') {
        maybePromise.then(onSuccess, onError);
      }
    } catch (err) {
      onError(err);
    }
  });
}

/**
 * Natural offline Taiwanese Mandarin (zh-TW-HsiaoChenNeural) & English (en-US-AvaNeural)
 * voice cue player + warm Web Audio chimes.
 *
 * Uses a single gesture-unlocked AudioContext + decoded AudioBuffers so iOS Safari and
 * iOS standalone PWAs can reliably play voice cues inside timers without triggering
 * per-element autoplay rejections (`new Audio()` inside `setInterval`).
 */
export class VoiceAndCuePlayer {
  private ctx: AudioContext | null = null;
  private masterGain: GainNode | null = null;
  private muted = false;
  private rawCache = new Map<string, ArrayBuffer>();
  private bufferCache = new Map<string, AudioBuffer>();
  private decodePromises = new Map<string, Promise<AudioBuffer | null>>();
  private currentSource: AudioBufferSourceNode | null = null;
  private fallbackAudio: HTMLAudioElement | null = null;
  private needsContextReset = false;
  private lifecycleBound = false;
  private speechToken = 0;
  private speaking = false;
  private lastCue = '';
  private lastSpokenAt = 0;

  private resumeOnForeground(): void {
    this.configureAudioSession(true);
    if (this.ctx && (this.ctx.state as string) !== 'running' && this.ctx.state !== 'closed') {
      void this.ctx.resume().catch(() => {});
    }
  }

  private handleVisibilityChange = (): void => {
    if (document.hidden) {
      this.needsContextReset = true;
      return;
    }
    this.resumeOnForeground();
  };

  private handlePageShow = (): void => {
    this.resumeOnForeground();
  };

  private bindLifecycle(): void {
    if (this.lifecycleBound || typeof document === 'undefined' || typeof window === 'undefined') {
      return;
    }
    document.addEventListener('visibilitychange', this.handleVisibilityChange);
    window.addEventListener('pageshow', this.handlePageShow);
    this.lifecycleBound = true;
  }

  private unbindLifecycle(): void {
    if (!this.lifecycleBound || typeof document === 'undefined' || typeof window === 'undefined') {
      return;
    }
    document.removeEventListener('visibilitychange', this.handleVisibilityChange);
    window.removeEventListener('pageshow', this.handlePageShow);
    this.lifecycleBound = false;
  }

  private configureAudioSession(forceReassert = false): void {
    try {
      const nav = navigator as Navigator & { audioSession?: { type: string } };
      if (!nav.audioSession) return;
      if (forceReassert && nav.audioSession.type === 'playback') {
        nav.audioSession.type = 'auto';
      }
      nav.audioSession.type = 'playback';
    } catch {
      // Ignore on browsers without W3C AudioSession API
    }
  }

  private isContextStale(ctx: AudioContext): boolean {
    const state = ctx.state as string;
    return state === 'closed' || state === 'interrupted';
  }

  private resetContext(): void {
    this.stopSpeech();
    this.bufferCache.clear();
    this.decodePromises.clear();
    if (this.masterGain) {
      try {
        this.masterGain.disconnect();
      } catch {
        // ignore
      }
      this.masterGain = null;
    }
    if (this.ctx) {
      const stale = this.ctx;
      this.ctx = null;
      try {
        stale.onstatechange = null;
      } catch {
        // ignore
      }
      if (stale.state !== 'closed') {
        void stale.close().catch(() => {});
      }
    }
    this.needsContextReset = false;
  }

  private getOutputNode(ctx: AudioContext): AudioNode {
    if (typeof ctx.createGain === 'function') {
      if (!this.masterGain) {
        const gain = ctx.createGain();
        gain.gain.value = this.muted ? 0 : 1;
        gain.connect(ctx.destination);
        this.masterGain = gain;
      }
      return this.masterGain;
    }
    return ctx.destination;
  }

  setMuted(muted: boolean): void {
    this.muted = muted;
    if (this.masterGain) {
      try {
        const now = this.ctx?.currentTime ?? 0;
        if (typeof this.masterGain.gain.setValueAtTime === 'function') {
          this.masterGain.gain.setValueAtTime(muted ? 0 : 1, now);
        } else {
          this.masterGain.gain.value = muted ? 0 : 1;
        }
      } catch {
        // ignore
      }
    }
    if (this.fallbackAudio) {
      try {
        this.fallbackAudio.muted = muted;
      } catch {
        // ignore
      }
    }
  }

  private ensureContext(forceReset = false): AudioContext | null {
    this.bindLifecycle();
    try {
      const shouldReset = Boolean(this.ctx && (forceReset || this.isContextStale(this.ctx)));
      if (shouldReset) {
        this.resetContext();
        this.configureAudioSession(true);
      } else {
        this.configureAudioSession(false);
      }
      if (!this.ctx) {
        const AudioCtx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
        if (!AudioCtx) return null;
        const created = new AudioCtx();
        created.onstatechange = () => {
          const state = created.state as string;
          if (state === 'interrupted' || state === 'closed') {
            this.needsContextReset = true;
          }
        };
        this.ctx = created;
      }
      if ((this.ctx.state as string) !== 'running') {
        void this.ctx.resume().catch(() => {});
      }
      return this.ctx;
    } catch {
      return null;
    }
  }

  private getCueUrl(cue: AudioCueKey, lang: Lang): string {
    return new URL(`./audio/${lang}/${cue}.mp3`, window.location.href).href;
  }

  /**
   * Call synchronously inside a user tap/click handler to unlock iOS Safari / PWA audio
   * playback for subsequent timer-driven chimes and voice cues, and warm up local clips.
   */
  unlock(lang?: Lang, preloadCues?: readonly AudioCueKey[]): void {
    const ctx = this.ensureContext(this.needsContextReset);
    if (ctx) {
      try {
        // Play a 1-sample silent buffer inside the gesture to unlock iOS WebKit audio output.
        if (typeof ctx.createBuffer === 'function' && typeof ctx.createBufferSource === 'function') {
          const silent = ctx.createBuffer(1, 1, ctx.sampleRate || 22050);
          const src = ctx.createBufferSource();
          src.buffer = silent;
          src.connect(ctx.destination);
          src.start(0);
        }
      } catch {
        // Never interrupt UI flow on audio unlock failure
      }
    }

    if (!this.fallbackAudio && typeof Audio !== 'undefined') {
      try {
        const el = new Audio();
        el.preload = 'auto';
        el.muted = this.muted;
        this.fallbackAudio = el;
      } catch {
        // ignore
      }
    }

    if (lang && preloadCues?.length) {
      void this.preload(preloadCues, lang);
    }
  }

  /** Fetch and decode offline MP3 cues into AudioBuffers ahead of timer ticks. */
  async preload(cues: readonly AudioCueKey[], lang: Lang): Promise<void> {
    const ctx = this.ensureContext();
    if (!ctx || typeof ctx.decodeAudioData !== 'function') return;
    await Promise.allSettled(cues.map((cue) => this.loadBuffer(cue, lang, ctx)));
  }

  private async loadBuffer(
    cue: AudioCueKey,
    lang: Lang,
    ctx: AudioContext,
  ): Promise<AudioBuffer | null> {
    const key = `${lang}:${cue}`;
    const cached = this.bufferCache.get(key);
    if (cached) return cached;

    const pending = this.decodePromises.get(key);
    if (pending) return pending;

    const url = this.getCueUrl(cue, lang);
    const task = (async (): Promise<AudioBuffer | null> => {
      try {
        let raw = this.rawCache.get(key);
        if (!raw) {
          const resp = await fetch(url, { credentials: 'omit', referrerPolicy: 'no-referrer' });
          if (!resp.ok) return null;
          raw = await resp.arrayBuffer();
          if (!raw.byteLength) return null;
          this.rawCache.set(key, raw);
        }
        const decoded = await decodeAudioBuffer(ctx, raw);
        if (this.ctx === ctx) {
          this.bufferCache.set(key, decoded);
        }
        return decoded;
      } catch {
        return null;
      } finally {
        if (this.ctx === ctx) {
          this.decodePromises.delete(key);
        }
      }
    })();

    this.decodePromises.set(key, task);
    return task;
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

        const output = this.getOutputNode(ctx);
        osc.connect(gain).connect(output);
        overtone.connect(overGain).connect(output);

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
  async speak(cue: AudioCueKey, lang: Lang, force = false): Promise<boolean> {
    const now = performance.now();
    const cooldown = cue === this.lastCue ? 6500 : 1800;
    if (!force && now - this.lastSpokenAt < cooldown) return false;

    this.stopSpeech();
    const token = this.speechToken;
    this.lastCue = cue;
    this.lastSpokenAt = now;

    // Preferred path: decoded Web Audio buffer through the gesture-unlocked AudioContext.
    const ctx = this.ensureContext();
    if (
      ctx &&
      typeof ctx.decodeAudioData === 'function' &&
      typeof ctx.createBufferSource === 'function'
    ) {
      try {
        if ((ctx.state as string) !== 'running') {
          await ctx.resume().catch(() => {});
        }
        if (token !== this.speechToken) return false;

        const buffer = await this.loadBuffer(cue, lang, ctx);
        if (token !== this.speechToken) return false;

        if (buffer && this.ctx === ctx) {
          if ((ctx.state as string) !== 'running') {
            await ctx.resume().catch(() => {});
          }
          if (token !== this.speechToken) return false;

          if (this.ctx === ctx && (ctx.state as string) === 'running') {
            const src = ctx.createBufferSource();
            src.buffer = buffer;
            src.connect(this.getOutputNode(ctx));
            this.currentSource = src;
            this.speaking = true;
            src.onended = () => {
              if (this.currentSource === src) {
                this.currentSource = null;
                this.speaking = false;
              }
            };
            src.start(0);
            return true;
          }
        }
      } catch {
        // Fall through to single reusable HTMLAudioElement fallback
      }
    }

    // Fallback path: reuse ONE single HTMLAudioElement instead of creating `new Audio()` in timers.
    if (typeof Audio === 'undefined') return false;
    try {
      if (!this.fallbackAudio) {
        const el = new Audio();
        el.preload = 'auto';
        el.muted = this.muted;
        this.fallbackAudio = el;
      }
      if (token !== this.speechToken) return false;

      const el = this.fallbackAudio;
      el.muted = this.muted;
      el.src = this.getCueUrl(cue, lang);
      try {
        el.currentTime = 0;
      } catch {
        // ignore if media not yet seekable
      }
      this.speaking = true;
      el.onended = () => {
        if (token === this.speechToken) this.speaking = false;
      };
      el.onerror = () => {
        if (token === this.speechToken) this.speaking = false;
      };
      await el.play();
      if (token !== this.speechToken) {
        try {
          el.pause();
          el.currentTime = 0;
        } catch {
          // ignore
        }
        return false;
      }
      return true;
    } catch {
      if (token === this.speechToken) this.speaking = false;
      // Autoplay restriction or missing clip: chime & visual countdown still provide clear feedback
      return false;
    }
  }

  isSpeaking(): boolean {
    return this.speaking;
  }

  stopSpeech(): void {
    this.speechToken += 1;
    this.speaking = false;
    if (this.currentSource) {
      try {
        this.currentSource.onended = null;
        this.currentSource.stop();
        this.currentSource.disconnect();
      } catch {
        // ignore
      }
      this.currentSource = null;
    }
    if (this.fallbackAudio) {
      try {
        this.fallbackAudio.onended = null;
        this.fallbackAudio.onerror = null;
        this.fallbackAudio.pause();
        this.fallbackAudio.currentTime = 0;
      } catch {
        // ignore
      }
    }
  }

  dispose(): void {
    this.unbindLifecycle();
    this.resetContext();
    this.rawCache.clear();
    this.fallbackAudio = null;
    this.muted = false;
  }
}

export const CAMERA_AUDIO_CUES: readonly AudioCueKey[] = [
  'face_front',
  'turn_side',
  'side_pose',
  'count_3',
  'count_2',
  'count_1',
  'all_done',
];

export const cuePlayer = new VoiceAndCuePlayer();
