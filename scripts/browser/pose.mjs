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
    // Model-relative depth is used only to corroborate a large turn.
    function turn(i) {
        const k=i*3, v=world.data;
        return Math.atan2(Math.abs(v[k+2]-v[k+5]),Math.abs(v[k]-v[k+3]))*180/Math.PI;
    }
    const pose = {confidence:confidence.data[0],points,shoulders:turn(11),hips:turn(23)};
    return { mask, pose };
}

export function posture(view,p,pose) {
    const { points:m, shoulders, hips, confidence } = pose;
    const h=p.height_px;
    const clear = (...indices) => indices.every(i=>m[i].visible>0.6);
    const dx = i => Math.abs(m[i].x-m[i+1].x)/h;
    const dy = i => Math.abs(m[i].y-m[i+1].y)/h;
    const armAngle = i => Math.atan2(Math.abs(m[i].x-m[i+4].x),m[i+4].y-m[i].y)*180/Math.PI;

    if (confidence < 0.7 || !clear(11,12,23,24)) return 'uncertain';
    if (view==='front') {
        if (shoulders>16 && hips>14 || dx(11)<0.12 && dx(23)<0.08) return 'turnFront';
        if (Math.abs(m[11].y-m[12].y)>0.055*h && dy(23)>0.025) return 'lean';
        if (clear(11,12,15,16)) {
            const left = armAngle(11), right = armAngle(12);
            if (Math.max(left,right)>52) return 'raised';
            if (Math.min(left,right)<15) return 'openArms';
            if (Math.abs(left-right)>18) return 'evenArms';
        }
        if (clear(27,28)) {
            if (dx(27)>0.265) return 'wide';
            if (dx(27)<0.065) return 'stance';
            if (dy(27)>0.04) return 'step';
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
