// Transform the display only. Brush callbacks always receive source pixels.
export function paintView(target,controls) {
    const { zoomIn,zoomOut,reset,loupe,canPaint=()=>false,draw,finish,locked=()=>false } = controls;
    const viewport = target.parentElement;
    const w = target.width, h = target.height;
    const points = new Map();
    let width=1, height=1, x=0, y=0, scale=1, zoom=1, stroke, pinch;
    const clamp = (val,min,max) => Math.min(max,Math.max(min,val));
    const origin = (value,extent,limit) => extent<=limit ? (limit-extent)/2 : clamp(value,limit-extent,0);
    const centre = () => ({x:width/2,y:height/2});
    const image = p => ({ x:(p.x-x)/scale, y:(p.y-y)/scale });
    function position(desired,anchor=image(centre()),display=centre()) {
        zoom=clamp(desired,1,8);
        scale=zoom*Math.min(width/w,height/h);
        x=origin(display.x-anchor.x*scale,w*scale,width);
        y=origin(display.y-anchor.y*scale,h*scale,height);
        target.style.width=w*scale+'px';
        target.style.height=h*scale+'px';
        target.style.transform=`translate(${x}px,${y}px)`;
        zoomIn.disabled=zoom>=8;
        zoomOut.disabled=zoom<=1;
        reset.textContent=Number(zoom.toFixed(1))+'×';
    }
    function resize() {
        const focus = image(centre());
        width=viewport.clientWidth;
        height=viewport.clientHeight;
        if (width && height) position(zoom,focus);
    }
    function step(value) {
        if (!points.size && !locked()) position(value);
    }
    zoomIn.onclick = () => step(zoom*2);
    zoomOut.onclick = () => step(zoom/2);
    reset.onclick = () => step(1);
    viewport.onkeydown = event => {
        const movement = {ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
        if (movement && !points.size) {
            event.preventDefault();
            position(zoom,image({x:width/2+movement[0]*40,y:height/2+movement[1]*40}));
        }
    };
    const point = event => {
        const rect = viewport.getBoundingClientRect();
        return {x:event.clientX-rect.left,y:event.clientY-rect.top};
    };
    function pair() {
        const [a,b] = points.values();
        return { mid:{x:(a.x+b.x)/2,y:(a.y+b.y)/2}, span:Math.max(1,Math.hypot(b.x-a.x,b.y-a.y)) };
    }
    function magnify(pos,p,diameter) {
        // Keep the magnified detail away from the user's finger.
        const size=loupe.width;
        const span=Math.max(diameter*1.8,size/(6*scale));
        const ctx=loupe.getContext('2d');
        ctx.fillStyle='#e7eeea';
        ctx.fillRect(0,0,size,size);
        ctx.imageSmoothingEnabled=false;
        ctx.drawImage(target,p.x-span/2,p.y-span/2,span,span,0,0,size,size);
        ctx.beginPath();
        ctx.arc(size/2,size/2,Math.max(2,diameter*size/span/2),0,Math.PI*2);
        ctx.lineWidth=6;
        ctx.strokeStyle='#15382d';
        ctx.stroke();
        ctx.lineWidth=3;
        ctx.strokeStyle='white';
        ctx.stroke();
        loupe.classList.toggle('right',pos.x<width/2);
        loupe.hidden=false;
    }
    function paint(pos) {
        const p=image(pos);
        const diameter=draw(stroke,p);
        stroke=p;
        magnify(pos,p,diameter);
    }
    viewport.onpointerdown = event => {
        if (locked() || event.button!==0 || points.size>=2) return;
        const pos=point(event);
        viewport.setPointerCapture(event.pointerId);
        points.set(event.pointerId,pos);
        if (points.size===2) {
            // The first finger may have started a brush stroke. A pinch
            // restores that tentative change and keeps the redo stack.
            if (stroke) finish(false);
            stroke=null;
            if (loupe) loupe.hidden=true;
            const { mid,span }=pair();
            pinch={ anchor:image(mid),span,zoom };
        } else if (canPaint()) {
            const p=image(pos);
            if (p.x<0 || p.y<0 || p.x>=w || p.y>=h) return;
            stroke=p;
            paint(pos);
        }
    };
    viewport.onpointermove = event => {
        const previous=points.get(event.pointerId);
        if (!previous) return;
        const pos=point(event);
        points.set(event.pointerId,pos);
        if (pinch) {
            const { mid,span }=pair();
            position(pinch.zoom*span/pinch.span,pinch.anchor,mid);
        } else if (stroke) paint(pos);
        else position(zoom,image(previous),pos);
    };
    function end(event) {
        if (!points.has(event.pointerId)) return;
        if (stroke) {
            if (event.type==='pointerup') paint(point(event));
            finish(event.type==='pointerup');
        }
        points.delete(event.pointerId);
        pinch=stroke=null;
        if (loupe) loupe.hidden=true;
    }
    viewport.onpointerup=viewport.onpointercancel=viewport.onlostpointercapture=end;
    const observer=new ResizeObserver(resize);
    resize();
    observer.observe(viewport);
    return {
        get active() { return points.size>0; },
        // Normalised source coordinates. Fit a suggested area while
        // keeping the image inside the same zoom and pan bounds as touch.
        focus(cx,cy,sw,sh) {
            if (points.size || locked()) return;
            const fit=Math.min(width/w,height/h);
            const next=Math.min(width/(sw*w),height/(sh*h))/fit;
            position(next,{x:cx*w,y:cy*h});
        },
        dispose() {
            observer.disconnect();
            points.clear();
            if (loupe) loupe.width=loupe.height=1;
        },
    };
}
