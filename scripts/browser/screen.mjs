// Keep a hands-free countdown visible while the user is away from the phone.
// The browser can decline or release the lock at any time. Neither blocks capture.
export class CaptureScreen {
    constructor() { this.generation=0; }
    async hold() {
        if (this.active) return;
        this.active=true;
        const ticket=++this.generation;
        try {
            const lock=await navigator.wakeLock?.request('screen');
            if (!lock) return;
            if (!this.active || ticket!==this.generation) {
                await lock.release();
                return;
            }
            this.lock=lock;
        } catch { /* Low power mode or an unsupported browser. */ }
    }
    release() {
        this.active=false;
        this.generation++;
        const lock=this.lock;
        this.lock=null;
        if (lock && !lock.released) lock.release().catch(()=>{});
    }
}
