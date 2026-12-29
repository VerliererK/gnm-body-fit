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
        const {decode,previewJobs}=await import('./jobs.mjs');
        const {framing,station}=await import('./framing.mjs');
        const jobs=previewJobs();
        const output=[];
        let reference;
        try {
            for (const {seed,view,case:name,image} of frames) {
                const bytes=Uint8Array.from(atob(image),c=>c.charCodeAt(0));
                const canvas=await decode(new Blob([bytes],{type:'image/png'}));
                let cue, sample, facing;
                if (view==='front' && name==='guided') reference=null;
                try {
                    const {p,pose,width,height}=await jobs.analyze(view,canvas,()=>{});
                    sample=framing(view,p,width,height,true,pose);
                    facing=p.direction;
                    cue=station(reference,sample) || sample.issue || (!facing ? 'uncertain' : null);
                    if (view==='front' && name==='guided') reference=sample;
                } catch (error) {
                    if (!['empty','tiny','torso','area','missing'].includes(error.code)) throw error;
                    cue=error.code;
                }
                output.push({seed,view,case:name,cue,direction:facing,fill:sample?.h});
                canvas.width=canvas.height=1;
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
