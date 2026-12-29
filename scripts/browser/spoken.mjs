// Speak fixed posture prompts with an explicitly selected on-device voice.
// Never use the default voice. Browsers may select a network voice by default.
export function localVoice(english, synth = globalThis.speechSynthesis) {
    try {
        const voices = synth?.getVoices().filter(v => v.localService === true) || [];
        const preferred = english ? [/^en-(us|gb)$/i, /^en($|-)/i] :
            [/^(zh|cmn)(-hant)?-tw$/i, /^(zh|cmn)(-hans)?(-cn)?$/i, /^(zh|cmn)-hant$/i];
        for (const pattern of preferred) {
            const voice = voices.find(v => pattern.test(v.lang.replaceAll('_','-')));
            if (voice) return voice;
        }
    } catch { /* A restricted speech service leaves visual and tone cues intact. */ }
    return null;
}

// Phone cameras can alternate between two plausible poses. Speak only a
// persistent correction, and never queue stale feedback during a countdown.
export class SpokenGuide {
    constructor(voice) {
        this.voice = voice;
        this.lastTime = -Infinity;
    }
    stop() {
        this.since = this.candidate = null;
        if (!this.utterance) return;
        this.utterance = null;
        try { globalThis.speechSynthesis.cancel(); } catch { /* optional */ }
    }
    announce(text, time = performance.now()) {
        if (!this.voice) return;
        this.stop();
        try {
            const synth = globalThis.speechSynthesis;
            const selected = this.voice;
            const voice = synth.getVoices().find(v => v.localService === true
                && v.voiceURI === selected.voiceURI && v.name === selected.name && v.lang === selected.lang);
            if (!voice) return;
            const utterance = new SpeechSynthesisUtterance(text);
            utterance.voice = voice;
            utterance.lang = voice.lang;
            utterance.onend = utterance.onerror = () => {
                if (this.utterance === utterance) this.utterance = null;
            };
            this.utterance = utterance;
            this.lastText = text;
            this.lastTime = time;
            synth.speak(utterance);
        } catch {
            this.utterance = null;
            this.voice = null;
        }
    }
    update(text, time = performance.now()) {
        if (!this.voice) return;
        if (!text) { this.stop(); return; }
        if (text !== this.candidate) {
            this.candidate = text;
            this.since = time;
            return;
        }
        const cooldown = text === this.lastText ? 8500 : 3200;
        if (time-this.since >= 850 && time-this.lastTime >= cooldown)
            this.announce(text,time);
    }
}
