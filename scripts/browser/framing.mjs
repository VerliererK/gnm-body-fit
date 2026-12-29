import { posture } from './pose.mjs';

// Guidance only. All distances here refer to the preview, never a body size.
export function framing(view, p, width, height, mirrored, pose) {
    const top = p.top / height, fill = p.height_px / height;
    const bottom = 1 - top - fill, center = p.left / width;
    const has = code => p.flags.includes(code);
    let issue;
    if (has('multiple')) issue = 'multiple';
    else if (fill > 0.94 || (top < 0.04 && bottom < 0.04)) issue = 'near';
    else if (top < 0.04) issue = 'headroom';
    else if (bottom < 0.04) issue = 'footroom';
    else if (has('cropped')) issue = 'cropped';
    else if (has('edges')) issue = 'edges';
    else if (fill < 0.60) issue = 'far';
    else if (Math.abs(center - 0.5) > 0.14)
        issue = (center < 0.5) === mirrored ? 'moveLeft' : 'moveRight';
    else if (p.direction && p.direction !== view) issue = view + 'Only';
    else if (has('raised')) issue = 'raised';
    else issue = (pose && posture(view,p,pose)) || p.flags.find(code=>code !== 'small') || null;

    // A torso centre and the maximum row width do not bound asymmetrical arms.
    // Use the cleaned foreground for the exact box in displayed coordinates.
    let left = width, right = 0;
    for (let y=p.top; y<p.top+p.height_px; y++) {
        const row = y*width;
        for (let x=0; x<left; x++) {
            if (p.mask[row+x]) { left=x; break; }
        }
        for (let x=width-1; x>=right; x--) {
            if (p.mask[row+x]) { right=x+1; break; }
        }
    }
    return {
        issue, direction:p.direction,
        x:(mirrored ? width-right : left)/width, y:top, w:(right-left)/width, h:fill,
        cx:mirrored ? 1-center : center,
        // Sample the outline at the shins, hips, waist and shoulders to catch turns.
        shape:[32,55,90,108,122,138,151,162].map(i=>p.span[i]),
    };
}

function moved(a,b) {
    return Math.abs(a.cx-b.cx)>0.035 || Math.abs(a.y-b.y)>0.025 ||
        Math.abs(a.h-b.h)>0.035 || Math.abs(a.w-b.w)>0.06 ||
        a.shape.filter((v,i)=>Math.abs(v-b.shape[i])>0.05).length>1;
}

// Explicitly armed by the shutter. A good first frame alone never starts the
// countdown. Require several samples, then keep checking through the final frame.
export class SteadyShot {
    constructor() { this.reset(); }
    reset() {
        this.anchor = this.deadline = null;
        this.frames = 0;
    }
    due(time) { return this.deadline !== null && time >= this.deadline; }
    update(sample,time) {
        if (!sample || sample.issue || !sample.direction) {
            this.reset();
            return null;
        }
        if (!this.anchor || moved(this.anchor,sample) || time-this.last > 2800 || time<=this.last) {
            this.reset();
            this.anchor = sample;
            this.first = time;
        }
        this.last = time;
        this.frames++;
        if (this.frames<3 || time-this.first<1000) return null;
        this.deadline ??= time+3000;
        return Math.max(0,Math.ceil((this.deadline-time)/1000));
    }
}

// Ask the decoder for the next presented frame. A timer alone can repeatedly
// sample a frozen video as if the person were holding a perfectly still pose.
export class PreviewClock {
    constructor(video, onStall) {
        this.video = video;
        this.stalled = onStall;
    }
    schedule(delay, inspect) {
        this.cancel();
        const video = this.video;
        this.delay = setTimeout(() => {
            this.guard = setTimeout(this.stalled, 1400);
            const deliver = () => {
                this.callback = null;
                clearTimeout(this.guard);
                inspect();
            };
            if (video.requestVideoFrameCallback) {
                this.callback = video.requestVideoFrameCallback(deliver);
            } else {
                // Older engines only provide a media clock. Require progress
                // and a decoded frame before allowing another pose check.
                const before = video.currentTime;
                const poll = () => {
                    if (!video.paused && video.readyState >= 2 && video.currentTime > before) deliver();
                    else this.delay = setTimeout(poll, 65);
                };
                poll();
            }
        }, delay);
    }
    cancel() {
        clearTimeout(this.delay);
        clearTimeout(this.guard);
        if (this.callback != null) this.video.cancelVideoFrameCallback(this.callback);
        this.callback = null;
    }
}
