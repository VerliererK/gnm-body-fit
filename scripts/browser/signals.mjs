// Local Web Audio cues and optional on-device speech. No microphone.
import { SpokenGuide } from './spoken.mjs';
export class Signals {
    constructor(button, enabled = false, voice = null) {
        this.guide = new SpokenGuide(voice);
        this.button = button;
        this.enabled = enabled;
        this.render();
        button.onclick = () => {
            this.enabled = !this.enabled;
            this.render();
            if (this.enabled) this.start();
            else this.guide.stop();
        };
    }
    render() {
        this.button.setAttribute('aria-pressed', String(this.enabled));
        this.onchange?.(this.enabled);
    }
    // Call from a click handler, including the Start button on mobile.
    async start(kind = 'tick') {
        if (!this.enabled || this.closed) return;
        try {
            this.context ??= new (window.AudioContext || window.webkitAudioContext)();
            await this.context.resume();
            this.play(kind);
        } catch {
            this.unavailable();
        }
    }
    unavailable() {
        if (this.closed) return;
        this.enabled = false;
        this.guide.stop();
        this.button.disabled = true;
        this.render();
    }
    play(kind = 'tick') {
        const ctx = this.context;
        if (!this.enabled || !ctx || ctx.state !== 'running') return;
        // Audio is optional. A lost audio device must not interrupt capture.
        try { this.beep(ctx, kind); }
        catch { this.unavailable(); }
    }
    beep(ctx, kind) {
        for (const offset of kind === 'turn' ? [0, 0.23] : [0]) {
            const tone = ctx.createOscillator(), gain = ctx.createGain();
            const t0 = ctx.currentTime + offset;
            const duration = kind === 'done' ? 0.54 : 0.14;
            tone.frequency.value = kind === 'tick' ? 760 : 1040;
            gain.gain.setValueAtTime(0, t0);
            gain.gain.linearRampToValueAtTime(0.17, t0+0.008);
            gain.gain.setValueAtTime(0.17, t0+duration*0.7);
            gain.gain.exponentialRampToValueAtTime(0.001, t0+duration);
            tone.connect(gain).connect(ctx.destination);
            tone.start(t0);
            tone.stop(t0+duration);
            this.last = tone;
        }
    }
    close(finish = false) {
        this.closed = true;
        this.guide.stop();
        const ctx = this.context;
        this.context = null;
        if (!ctx) return;
        const release = () => ctx.close().catch(()=>{});
        if (finish && this.last && ctx.state === 'running') {
            // The final cue can outlive the camera dialog by half a second.
            const fallback = setTimeout(release, 800);
            this.last.onended = () => { clearTimeout(fallback); release(); };
        } else release();
    }
}
