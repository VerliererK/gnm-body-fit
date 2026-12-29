// MediaPipe Pose (OpenCV Zoo 2023-03). Live camera guidance only.
// The fixed camera overlay provides an upright, centred region. The network
// makes no reliable estimate of exact joint angles or camera calibration.
const size = 256;

// Preserve vertical scale and aspect ratio. In landscape the user sees both
// side margins, but the tracker reads only the central square. Never save it.
export function previewInput(source) {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = size;
    const width = Math.round(size*source.width/source.height);
    const ctx = canvas.getContext('2d',{alpha:false,willReadFrequently:true});
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(source,Math.floor((size-width)/2),0,width,size);
    return {image:ctx.getImageData(0,0,size,size),width,height:size};
}

export function poseInput({data}) {
    const input = new Float32Array(size*size*3);
    for (let i=0, j=0;i<data.length;i+=4) {
        input[j++] = data[i]/255;
        input[j++] = data[i+1]/255;
        input[j++] = data[i+2]/255;
    }
    return { input, dims:[1,size,size,3] };
}

export function readPose(answers,width) {
    const { Identity:raw, Identity_1:confidence, Identity_2:maskLogits, Identity_4:world } = answers;
    const offset = Math.floor((size-width)/2);
    const mask = new Uint8Array(width*size);
    for (let y=0;y<size;y++) {
        for (let x=Math.max(0,-offset);x<Math.min(width,size-offset);x++)
            mask[y*width+x] = Number(maskLogits.data[y*size+x+offset]>0);
    }
    const points = [];
    // Discard face, hands and feet landmarks. No point set leaves the worker
    // except shoulders, elbows, wrists, hips, knees and ankles used on screen.
    for (const i of [11,12,13,14,15,16,23,24,25,26,27,28]) {
        const k = i*5;
        const visibility = Math.min(raw.data[k+3],raw.data[k+4]);
        points[i] = {
            x:raw.data[k]-offset, y:raw.data[k+1],
            visible:1/(1+Math.exp(-visibility)),
        };
    }
    // Positive means the left side of the image appears closer, before
    // any selfie mirroring. Keep just the direction and relative angle.
    function depth(i) {
        const k=i*3, v=world.data;
        const dz=v[k+2]-v[k+5];
        const angle=Math.atan2(Math.abs(dz),Math.abs(v[k]-v[k+3]))*180/Math.PI;
        return angle*Math.sign(dz)*Math.sign(points[i].x-points[i+1].x || 1);
    }
    const upper=depth(11), lower=depth(23);
    const pose = {confidence:confidence.data[0],points,shoulders:Math.abs(upper),hips:Math.abs(lower),
        nearer:upper*lower>0 ? Math.sign(upper) : 0};
    return { mask, pose };
}

// Compare floor contact only when both feet are distinct and the hip and
// shoulder depth estimates agree. A small roll of the phone slopes shoulder
// and foot lines the same way. A turn tends to slope them in opposite ways.
function staggered(p,pose,width) {
    const {points:m,shoulders,hips,nearer} = pose;
    if (!nearer || !width || p.direction!=='front' || Math.min(shoulders,hips)<1 ||
        shoulders+hips<4 || m[27].visible<.85 || m[28].visible<.85) return false;
    const h=p.height_px;
    const slope=(m[11].y-m[12].y)*Math.sign(m[11].x-m[12].x);
    if (nearer*slope<=.001*h) return false;
    const mid=Math.round(p.left), gap=Math.ceil(h*.025);
    let left, right;
    for (let y=p.top+h-1;y>=p.top+h*.91;y--) {
        const row=p.mask.subarray(y*width,(y+1)*width);
        const first=row.indexOf(1), last=row.lastIndexOf(1);
        if (first>=0 && first<mid-gap) left??=y;
        if (last>mid+gap) right??=y;
        if (left!==undefined && right!==undefined) return (left-right)*nearer>=.009*h;
    }
    return false;
}

function armAngle(shoulder,wrist) {
    return Math.atan2(Math.abs(shoulder.x-wrist.x),wrist.y-shoulder.y)*180/Math.PI;
}

export function posture(view,p,pose,width) {
    const { points:m, shoulders, hips, confidence } = pose;
    const h=p.height_px;
    const clear = (...indices) => indices.every(i=>m[i].visible>0.6);
    const dx = i => Math.abs(m[i].x-m[i+1].x)/h;
    const dy = i => Math.abs(m[i].y-m[i+1].y)/h;

    if (confidence < 0.7 || !clear(11,12,23,24)) return 'uncertain';
    if (view==='front') {
        // The two relative depths must corroborate each other. A single
        // narrow span can also mean a tracker missed a visible limb.
        if (shoulders>10 && hips>14 || dx(11)<0.12 && dx(23)<0.08 && p.direction!=='front') return 'turnFront';
        if (Math.abs(m[11].y-m[12].y)>0.055*h && dy(23)>0.025) return 'lean';
        if (clear(11,12,15,16)) {
            const left = armAngle(m[11],m[15]), right = armAngle(m[12],m[16]);
            if (Math.max(left,right)>52) return 'raised';
            // When wrists collapse into the torso estimate despite clearly
            // separated arms, defer to the silhouette instead of chasing them.
            const wideMask=p.direction==='front' && p.span[100]-dx(15)>.2;
            if (!wideMask && Math.min(left,right)<15) return 'openArms';
            if (!wideMask && Math.abs(left-right)>18) return 'evenArms';
        }
        if (clear(27,28)) {
            if (dx(27)>0.265 || p.span[21]>.305 && p.span[4]>.36) return 'wide';
            if (dx(27)<0.075 && p.span[21]<0.15) return 'stance';
            if (dy(27)>0.04) return 'step';
            if (staggered(p,pose,width)) return 'square';
        }
    } else {
        if (dx(11)>0.055 || dx(23)>0.045 || shoulders<60 && hips<62) return 'turnSide';
        if (clear(27,28) && (dx(27)>0.055 || dy(27)>0.045 ||
                dx(27)>0.03 && dy(27)>0.02 || dy(25)>0.028 && dy(27)>0.025)) return 'step';
        // The far arm is frequently occluded. Only judge a clearly visible
        // near wrist, allowing small bends and differences in proportions.
        const near = m[15].visible > m[16].visible ? 11 : 12;
        if (m[near+4].visible>0.85 && m[near+2].visible>0.85 &&
            Math.abs(m[near+4].x-m[near+12].x)>0.12*h) return 'sideArms';
    }
    return null;
}

// Only show an adjustment that has a clear direction in the image plane.
// Positions are display coordinates. Screen-left always means screen-left,
// including when a front camera mirrors the preview.
export function limbCues({points,confidence},issue,mirrored,width,height) {
    const arms = ['arms','openArms','raised'].includes(issue);
    if (confidence<.85 || (!arms && issue!=='stance' && issue!=='wide')) return [];
    const first = arms ? 15 : 27;
    const x = point => mirrored ? width-point.x : point.x;
    const a = points[first], b = points[first+1];
    if (a.visible<.75 || b.visible<.75 || Math.abs(a.x-b.x)<2) return [];
    if (arms && (points[11].x-points[12].x)*(a.x-b.x)<=0) return [];
    const cues = [];
    for (const [i,point,other] of [[first,a,b],[first+1,b,a]]) {
        const side = Math.sign(x(point)-x(other));
        if (arms) {
            const shoulder = points[i-4];
            if (shoulder.visible<.75) continue;
            const angle = armAngle(shoulder,point);
            // Do not keep asking the already open or lowered arm to move.
            if (issue==='raised' ? angle<45 : angle>=25) continue;
        }
        const down = issue==='raised';
        const px = x(point), py = point.y;
        const room = down ? height-py : side>0 ? width-px : px;
        const length = Math.min(height*.09,room-9);
        if (length<12 || px<9 || px>width-9 || py<9 || py>height-9) continue;
        const inward = issue==='wide';
        cues.push({
            x:down ? px : px+side*(5+(inward ? length : 0)),
            y:down ? py+5 : py,
            dx:down ? 0 : side*(inward ? -length : length),
            dy:down ? length : 0,
        });
    }
    return cues;
}
