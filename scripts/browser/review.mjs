// Port of gnm_coverage.py and the warning-only path of gnm_perspective.py.
// These functions never edit masks, features used for fitting or measurements.
const f32 = Math.fround;
const clamp = (x,low,high) => Math.max(low,Math.min(high,x));
const delta = values => values.slice(1).map((v,i)=>v-values[i]);
const mean = values => values.reduce((sum,x)=>sum+x,0)/values.length;
const span = values => Math.max(...values)-Math.min(...values);
const standardize = (x,mean,std,limit) => x.map((v,i)=>clamp((v-mean[i])/std[i],-limit,limit));
function dot(a,b) {
    let sum = 0;
    for (let i=0;i<a.length;i++) sum += a[i]*b[i];
    return sum;
}

export function unpack(bytes, config) {
    const values = new Float64Array(bytes.buffer,bytes.byteOffset,bytes.byteLength/8);
    const weights = {};
    for (const [key,parts] of Object.entries(config.layout)) {
        weights[key] = {};
        for (const [name,[start,count]] of Object.entries(parts)) {
            if (start < 0 || count < 1 || start+count > values.length) throw Error('Invalid review weights');
            weights[key][name] = values.subarray(start,start+count);
        }
    }
    return { weights, config };
}

function endFeatures(p, side) {
    const bounds = [0,1,3,6,10,14,19,24,29,34,39,45];
    const pool = x => bounds.slice(1).map((end,i)=>mean(x.slice(bounds[i],end)));
    const { width, centre, total } = p;
    const wide = pool(width);
    const shift = pool(side ? centre : p.span.map((v,i)=>v-total[i]));
    const x = [...pool(total),...wide,...delta(shift).map(Math.abs)];
    for (const [a,b] of [[0,4],[4,15],[10,26],[23,32],[32,47]]) {
        const strip = width.slice(a,b);
        x.push(span(strip),span(centre.slice(a,b)),Math.max(...strip),Math.min(...total.slice(a,b)));
    }
    x.push(...wide.slice(1).map((v,i)=>v/Math.max(0.02,wide[i])),span(centre.slice(0,17)));
    return x;
}

function endShape(p, key) {
    const x = [];
    for (const v of key === 'front_feet' ? [p.width,p.total] : [p.width]) {
        x.push(...v.slice(0,14), ...v.slice(14,40).filter((_,i)=>i%2===0),
            ...delta(v.slice(0,10)), ...delta(v.slice(0,15).filter((_,i)=>i%2===0)),
            ...v.slice(1,6).map(a=>f32(v[0]/Math.max(f32(0.02),a))));
    }
    return x;
}

function nearest(group, x) {
    let best = Infinity;
    for (let i=0;i<group.length;i+=x.length) {
        let sum=0;
        for (let j=0;j<x.length;j++) sum += (group[i+j]-x[j])**2;
        best = Math.min(sum,best);
    }
    return best;
}

function corroborated(p, rows, w, key, head, model, settings) {
    const h = p.height_px;
    const size = h*settings.edge_band;
    // Python round() breaks ties at the even integer.
    const band = Math.max(3,size % 2 === 0.5 ? Math.floor(size) : Math.round(size));
    const counts = [];
    for (let i=0;i<band;i++) {
        const y = p.top + (head ? i : h-1-i);
        let n=0;
        for (let j=y*w;j<(y+1)*w;j++) if (p.mask[j]) n++;
        counts.push(n);
    }
    const flat = counts[0]/h >= (head?0.065:0.04) && counts[0] >= 0.85*Math.max(...counts.slice(1));
    const longFoot = key==='side_feet' && Math.max(...p.width.slice(0,6)) > settings.long_foot;
    if (flat && !longFoot) return true;
    if (longFoot && !flat) return false;
    const x = standardize(endShape(rows,key),model.profile_mean,model.profile_std,4);
    return nearest(model.partial,x) < settings.thresholds[key]*(nearest(model.original,x)+0.001);
}

function endpoints(p,w,view,{weights,config}) {
    const settings = config.coverage;
    const issues = [];
    if (p.height_px < settings.min_height_px || p.flags.includes('cropped')) return issues;
    for (const end of ['head','feet']) {
        const key = view+'_'+end, model=weights[key];
        const rows = {};
        for (const field of ['width','span','total','centre']) {
            rows[field] = Array.from(p[field],f32);
            if (end==='head') rows[field].reverse();
        }
        const terms = endFeatures(rows,view==='side');
        const z = standardize(terms,model.mean,model.std,5);
        const features = [...z,...z.map(v=>Math.max(v,0)),...z.map(v=>Math.max(v-1,0)),
            ...z.map(v=>Math.min(v+1,0)),1];
        if (dot(features,model.weights) > settings.margin &&
                corroborated(p,rows,w,key,end==='head',model,settings)) issues.push(end);
    }
    return issues;
}

// scipy.ndimage.gaussian_filter1d(sigma=1.4), reflected endpoints.
const kernel = Array.from({length:13},(_,i)=>Math.exp(-0.5*((i-6)/1.4)**2));
const norm = kernel.reduce((sum,v)=>sum+v,0);
function smooth(signal) {
    return Array.from(signal,(_,row)=>{
        let sum=0;
        for (let i=0;i<kernel.length;i++) {
            let j=row+i-6;
            if (j<0) j=-1-j;
            if (j>=signal.length) j=2*signal.length-1-j;
            sum+=kernel[i]*f32(signal[j]);
        }
        return f32(sum/norm);
    });
}

function cameraFeatures(p,side,bands) {
    const width = smooth(p.width), occupied=smooth(p.total);
    const area = occupied.map(v=>f32(clamp(v,0.02,0.6)));
    const signals = [area,side?occupied:smooth(p.span),width];
    const lower=f32(mean(area.slice(10,68))), upper=f32(mean(area.slice(98,156)));
    const scale=Math.max(f32(0.022),f32((upper+lower)*0.5));
    const core = area.slice(5,172).filter((_,i)=>i%5===0);
    const x = [...core,...core.map(v=>f32(Math.log(v))), ...width.slice(3,189).filter((_,i)=>i%5===0)];
    for (const [a,b] of bands) x.push(f32(f32(mean(area.slice(a,b)))/scale));
    x.push(lower,upper,f32(upper/Math.max(f32(0.022),lower)));
    for (const values of signals) {
        for (const reduce of [mean,x=>Math.max(...x),x=>Math.min(...x)]) {
            for (const [a,b] of bands) x.push(f32(reduce(values.slice(a,b))));
        }
    }
    return x;
}

function cameraScore(p,view,{weights,config}) {
    if (p.height_px < config.min_px || config.excluded.some(k=>p.flags.includes(k))) return null;
    const {mean,std,basis,offset,coef}=weights[view];
    const x = cameraFeatures(p,view==='side',config.bands);
    const z = standardize(x,mean,std,3.7);
    const coords = new Float64Array(18);
    for (let i=0;i<z.length;i++)
        for (let j=0;j<coords.length;j++) coords[j]+=z[i]*basis[i*coords.length+j];
    const design = [5,...z];
    const factor = Math.sqrt(0.24/z.length);
    for (let i=0;i<coords.length;i++)
        for (let j=i;j<coords.length;j++) design.push(coords[i]*coords[j]*factor);
    // Only the direction score is used. No perspective warp is applied.
    let score = offset[0];
    for (let i=0;i<design.length;i++) score += design[i]*coef[2*i];
    return score;
}

export function inspect(p,width,view,model) {
    return { coverage:endpoints(p,width,view,model), tilt:cameraScore(p,view,model) };
}

export function tiltWarning(a,b,settings) {
    if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
    const avg = (a+b)/2;
    const high = avg>=settings.high || Math.max(a,b)>=settings.singleHigh;
    const low = avg<=settings.low || Math.min(a,b)<=settings.singleLow;
    return high===low ? null : high ? 'high' : 'low';
}
