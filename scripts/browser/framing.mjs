import { posture } from './pose.mjs';

// Guidance only. All distances here refer to the preview, never a body size.
export function framing(view, p, width, height, mirrored, pose) {
    const top = p.top / height, fill = p.height_px / height;
    const bottom = 1 - top - fill, center = p.left / width;
    const has = code => p.flags.includes(code);
    const recentre = (center < 0.5) === mirrored ? 'moveLeft' : 'moveRight';
    let issue;
    if (has('multiple')) issue = 'multiple';
    else if (fill > 0.94 || (top < 0.04 && bottom < 0.04)) issue = 'near';
    else if (top < 0.04) issue = 'headroom';
    else if (bottom < 0.04) issue = 'footroom';
    else if (has('cropped')) issue = 'cropped';
    else if (has('edges')) {
        // A centred person can touch both edges with raised hands. Moving
        // sideways would only clip the other hand. Use the torso position
        // rather than the centre of a box truncated by the frame.
        if (Math.abs(center-0.5)>0.08) issue = recentre;
        else if (view==='front' && has('raised')) issue = 'raised';
        else issue = 'sideRoom';
    }
    // Raising both arms makes the subject wider. Asking for a closer
    // shot first can put the hands outside a portrait frame.
    else if (fill < .60 && view==='front' && has('raised')) issue = 'raised';
    else if (fill < 0.60) issue = 'far';
    else if (Math.abs(center - 0.5) > 0.14) issue = recentre;
    else if (p.direction && p.direction !== view) issue = view + 'Only';
    else if (has('raised')) issue = 'raised';
    else issue = (pose && posture(view,p,pose,width)) || p.flags.find(code=>code !== 'small') || null;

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
        issue, direction:p.direction, aspect:width/height,
        x:(mirrored ? width-right : left)/width, y:top, w:(right-left)/width, h:fill,
        cx:mirrored ? 1-center : center,
        lower:p.total?.slice(34,71),
        // Sample the outline at the shins, hips, waist and shoulders to catch turns.
        shape:[32,55,90,108,122,138,151,162].map(i=>p.span[i]),
    };
}

// During a paired shot, compare the two normalised frames only when the
// camera aspect ratio is unchanged. Leave room for hair, shoes and turning
// around one foot. These cues indicate an apparent shift, never a distance.
export function station(front,sample) {
    if (!front || !sample || sample.direction!=='side' ||
        Math.abs(front.aspect-sample.aspect)>.025) return null;
    // On a small side view the ankle landmarks may separate even with
    // aligned feet. Correct a visible change of position first, then
    // recheck the stance. Framing and orientation warnings still take priority.
    if (sample.issue && !['step','side_gap','far'].includes(sample.issue)) return null;
    const relative=sample.h/front.h;
    if (relative<.88) return 'returnNear';
    if (relative>1.12) return 'returnFar';
    if (Math.abs(front.cx-sample.cx)*front.aspect>front.h*.10)
        return front.cx<sample.cx ? 'returnLeft' : 'returnRight';
    if (sample.issue) return null;
    // Same lower-leg comparison as gnm_capture_check.check_alignment:
    // the 20th percentile of 37 rows lies 20% from index 7 to index 8.
    if (front.lower?.length===37 && sample.lower?.length===37) {
        const excess=Array.from(sample.lower,(width,i)=>2*width-front.lower[i]).sort((a,b)=>a-b);
        if (.8*excess[7]+.2*excess[8]>.05) return 'alignment';
    }
    return null;
}

function moved(a,b) {
    return Math.abs(a.cx-b.cx)>0.035 || Math.abs(a.y-b.y)>0.025 ||
        Math.abs(a.h-b.h)>0.035 || Math.abs(a.w-b.w)>0.06 ||
        a.shape.filter((v,i)=>Math.abs(v-b.shape[i])>0.05).length>1;
}

// A standard portrait lens may show a distant person in just a third of
// the frame. Keep the camera and the person in place. Choose a single
// centred crop, only when the uncropped view has enough original pixels.
export class DistanceCrop {
    reset() { this.anchor=null; }
    update(sample,confidence,videoHeight,time) {
        const {x,y,w,h,cx}=sample;
        const eligible=sample.issue==='far' && confidence>=.9 && h>=.30 &&
            h*videoHeight>=280 && sample.direction!=='side';
        if (!eligible) { this.reset(); return null; }
        // Keep margins around the whole foreground, including outstretched
        // fingers. Use the same factor on both axes to preserve proportions.
        const horizontal=Math.max(.5-x,x+w-.5);
        const vertical=Math.max(.5-y,y+h-.5);
        const limit=Math.min(2.4,.77/h,.42/horizontal,.42/vertical);
        const scale=Math.floor(limit*20)/20;
        if (Math.abs(cx-.5)*sample.aspect>.075*h || scale*h<.63) {
            this.reset();
            if (Math.abs(cx-.5)*sample.aspect>.05*h)
                return {issue:cx<.5?'moveRight':'moveLeft'};
            // Moving closer would also enlarge the part already too near
            // an edge. Address that obstruction before asking for a step.
            if (vertical>h*2/3) return {issue:'centreHeight'};
            return null;
        }
        if (!this.anchor || moved(this.anchor,sample) || time<=this.last || time-this.last>1400) {
            this.anchor=sample;
            this.first=time;
            this.frames=0;
        }
        this.last=time;
        this.frames++;
        if (this.frames<3 || time-this.first<1000) return {issue:'framing'};
        this.reset();
        return {scale};
    }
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
