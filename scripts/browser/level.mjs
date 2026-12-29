// DeviceOrientation uses intrinsic Z-X′-Y″ angles in degrees. Project world up
// onto the display axes without reading the compass heading. Turning the phone
// over or using the opposite camera changes signs, not the magnitude of tilt.
export function inclinations(beta, gamma, rotation = 0) {
    if (!Number.isFinite(beta) || Math.abs(beta)>180 || !Number.isFinite(gamma) || Math.abs(gamma)>90)
        return null;
    const rad = Math.PI/180;
    const x = Math.abs(Math.cos(beta*rad) * Math.sin(gamma*rad));
    const y = Math.abs(Math.sin(beta*rad));
    const z = Math.abs(Math.cos(beta*rad) * Math.cos(gamma*rad));
    const landscape = Math.abs(rotation)%180 === 90;
    const pitch = Math.atan2(z, Math.hypot(x,y))/rad;
    const roll = (landscape ? Math.atan2(y,x) : Math.atan2(x,y))/rad;
    // Roll is ill-defined for a flat phone. Stand it upright first.
    const tolerance = 3 + 1e-9;
    const issue = pitch>tolerance ? 'pitch' : roll>tolerance ? 'roll' : 'level';
    return {pitch,roll,issue};
}

export class LevelMeter {
    constructor(button, readout, labels) {
        this.button = button;
        this.readout = readout;
        this.labels = labels;
        this.generation = 0;
        this.handle = event => {
            const angle = screen.orientation?.angle ?? window.orientation ?? (innerWidth>innerHeight ? 90 : 0);
            const result = inclinations(event.beta,event.gamma,angle);
            if (!result || !this.on) return;
            clearTimeout(this.timeout);
            this.show(result.issue,result);
        };
        button.onclick = () => this.on ? this.stop() : this.start();
    }
    available(enabled) {
        if (!enabled) this.stop();
        this.button.hidden = !enabled || !window.DeviceOrientationEvent || !navigator.maxTouchPoints;
    }
    show(kind, reading = {}) {
        const title = this.readout.querySelector('span');
        const value = this.readout.querySelector('b');
        if (title.textContent !== this.labels[kind]) title.textContent = this.labels[kind];
        const amount = reading[kind];
        const text = Number.isFinite(amount) ? '≈ '+Math.round(amount)+'°' : '';
        if (value.textContent !== text) value.textContent = text;
        this.readout.classList.toggle('ready',kind==='level');
        this.readout.hidden = false;
    }
    async start() {
        const id = ++this.generation;
        this.on = true;
        this.button.setAttribute('aria-pressed','true');
        this.show('waiting');
        try {
            const api = window.DeviceOrientationEvent;
            // Safari requires this call in a user gesture. No listener or
            // request is made simply by opening the camera.
            if (api.requestPermission && await api.requestPermission() !== 'granted')
                throw Error('denied');
        } catch {
            if (id === this.generation) this.show('unavailable');
            return;
        }
        if (id !== this.generation) return;
        window.addEventListener('deviceorientation',this.handle);
        this.timeout = setTimeout(() => {
            window.removeEventListener('deviceorientation',this.handle);
            this.show('unavailable');
        }, 2800);
    }
    stop() {
        this.generation++;
        this.on = false;
        window.removeEventListener('deviceorientation',this.handle);
        clearTimeout(this.timeout);
        this.button.setAttribute('aria-pressed','false');
        this.readout.hidden = true;
    }
    dispose() {
        this.available(false);
        this.button.onclick = null;
    }
}
