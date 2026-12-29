// Keep a binary mask throughout the edit. One bit per pixel makes each of
// the 12 undo steps at most 405,000 bytes for an 1800 × 1800 photo.
function pack(pixels) {
    const bytes = new Uint8Array(Math.ceil(pixels.length/8));
    for (let i=0;i<pixels.length;i++) if (pixels[i]) bytes[i>>3] |= 1<<(i&7);
    return bytes;
}

export function identical(a,b) {
    if (a.length!==b.length) return false;
    for (let i=0;i<a.length;i++) if (a[i]!==b[i]) return false;
    return true;
}

export class MaskHistory {
    constructor(pixels,width,height) {
        if (pixels.length!==width*height) throw RangeError('Invalid mask dimensions');
        this.width = width;
        this.height = height;
        this.bits = pack(pixels);
        this.before = null;
        this.past = [];
        this.future = [];
    }
    get canUndo() { return this.past.length>0; }
    get canRedo() { return this.future.length>0; }
    pixel(i) { return (this.bits[i>>3] >> (i&7)) & 1; }
    pixels() {
        const result = new Uint8Array(this.width*this.height);
        for (let i=0;i<result.length;i++) result[i] = this.pixel(i);
        return result;
    }
    // Rasterize a round brush swept along the segment. Work at the source
    // resolution so zoom and display pixel ratio cannot change the edit.
    draw(from,to,diameter,keep) {
        const ax = Math.floor(from.x), ay = Math.floor(from.y);
        const bx = Math.floor(to.x), by = Math.floor(to.y);
        const dx = bx-ax, dy = by-ay, length2 = dx*dx+dy*dy;
        const radius = Math.max(1,diameter)/2;
        const left = Math.max(0,Math.ceil(Math.min(ax,bx)-radius));
        const top = Math.max(0,Math.ceil(Math.min(ay,by)-radius));
        const right = Math.min(this.width-1,Math.floor(Math.max(ax,bx)+radius));
        const bottom = Math.min(this.height-1,Math.floor(Math.max(ay,by)+radius));
        let changed = false;
        for (let y=top;y<=bottom;y++) for (let x=left;x<=right;x++) {
            const fraction = length2 ? Math.max(0,Math.min(1,((x-ax)*dx+(y-ay)*dy)/length2)) : 0;
            const u = x-ax-fraction*dx, v = y-ay-fraction*dy;
            if (u*u+v*v>radius*radius) continue;
            const i = y*this.width+x;
            if (this.pixel(i)===Number(keep)) continue;
            if (!this.before) this.before = this.bits.slice();
            this.bits[i>>3] ^= 1<<(i&7);
            changed = true;
        }
        return changed ? {left,top,width:right-left+1,height:bottom-top+1} : null;
    }
    finish(commit=true) {
        if (!this.before) return;
        if (commit) {
            this.past.push(this.before);
            if (this.past.length>12) this.past.shift();
            this.future.length=0;
        } else this.bits=this.before;
        this.before=null;
    }
    replace(pixels) {
        const next=pack(pixels);
        if (identical(this.bits,next)) return;
        this.before=this.bits;
        this.bits=next;
        this.finish();
    }
    undo() {
        if (!this.canUndo) return;
        this.future.push(this.bits);
        this.bits=this.past.pop();
    }
    redo() {
        if (!this.canRedo) return;
        this.past.push(this.bits);
        this.bits=this.future.pop();
    }
}
