// Static pose probes for gnm_pose_check.py. Exercise the application's own
// ONNX Runtime, WebAssembly profile, orientation and paired framing decisions.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { json } from 'node:stream/consumers';
import { chromiumArgs } from './pages_support.mjs';

const url=process.argv[2];
assert.equal(new URL(url).hostname,'127.0.0.1');
const {chromium}=createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const input=await json(process.stdin);
const browser=await chromium.launch(chromiumArgs());
try {
    const page=await browser.newPage({serviceWorkers:'block'});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(url);
    const rows=await page.evaluate(async frames=>{
        const {frame,previewJobs}=await import('./jobs.mjs');
        const {DistanceCrop,framing,station}=await import('./framing.mjs');
        const jobs=previewJobs();
        const output=[];
        let reference,frontZoom;
        try {
            for (const {seed,view,case:name,image,crop} of frames) {
                const bytes=Uint8Array.from(atob(image),c=>c.charCodeAt(0));
                const source=await createImageBitmap(new Blob([bytes],{type:'image/png'}));
                const front=view==='front';
                const initial=front && name==='guided';
                if (initial) { reference=null; frontZoom=1; }
                let zoom=front?1:frontZoom;
                let cue,sample,confidence,original;
                async function inspect(shutter=false) {
                    const canvas=shutter ? frame(frame(source,1800,zoom),640) : frame(source,640,zoom);
                    const {p,pose,width,height}=await jobs.analyze(view,canvas,()=>{});
                    sample=framing(view,p,width,height,true,pose);
                    confidence=pose.confidence;
                    const position=front?null:station(reference,sample);
                    return position || sample.issue || (!p.direction ? 'uncertain' : null);
                }
                try {
                    cue=await inspect();
                    original=cue;
                    if (crop && front) {
                        // Static input only. Hold this sample for the three
                        // observations needed to choose a crop, then rerun
                        // the real pose network on the cropped pixels.
                        const selector=new DistanceCrop();
                        let result;
                        for (const t of [0,500,1000])
                            result=selector.update(sample,confidence,source.height,t);
                        if (result?.scale) {
                            zoom=result.scale;
                            cue=await inspect();
                        } else if (result?.issue) cue=result.issue;
                    }
                    if (crop && !cue) cue=await inspect(true);
                    if (initial) { reference=sample; frontZoom=zoom; }
                } catch (error) {
                    if (!['empty','tiny','torso','area','missing','dark','bright','flat'].includes(error.code)) throw error;
                    cue=error.code;
                }
                output.push({seed,view,case:name,cue,original,zoom,direction:sample?.direction,fill:sample?.h});
                source.close();
            }
        } finally {
            jobs.stop();
        }
        return output;
    },input);
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({browser:browser.version(),rows}));
} finally {
    await browser.close();
}
