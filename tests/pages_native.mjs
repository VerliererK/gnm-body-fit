// Driven by gnm_browser_check.py --virtual-camera on loopback. Chromium reads
// an 8 fps public Y4M fixture through getUserMedia without replacing the API.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { basename } from 'node:path';
import { launchChromium } from './pages_support.mjs';

const [base,clip,mode,heightCm] = process.argv.slice(2);
const site = new URL(base);
assert.equal(site.hostname,'127.0.0.1');
assert.equal(basename(clip),'pair.y4m');
assert.ok(['portrait','distance','landscape','timed','comfi'].includes(mode));
const color = mode==='comfi', timed = mode==='timed' || color;
const browser = await launchChromium([
    '--use-fake-device-for-media-stream','--use-file-for-fake-video-capture='+clip,
]);
try {
    const viewport = mode==='landscape' || color ? {width:844,height:390} : {width:390,height:844};
    const context = await browser.newContext({viewport,isMobile:true,hasTouch:true,serviceWorkers:'block'});
    await context.grantPermissions(['camera'],{origin:site.origin});
    const page = await context.newPage(), errors = [];
    page.setDefaultTimeout(46000);
    page.on('pageerror',e=>errors.push(e.message));
    let pose = false, matte = false;
    await context.route('**/*',route=>{
        const req = route.request(), url = new URL(req.url());
        if (url.protocol==='blob:') return route.continue();
        if (req.method()!=='GET' || req.postData() || url.origin!==site.origin ||
            !url.pathname.startsWith(site.pathname) || url.search && url.search!=='?lang=zh-TW') {
            errors.push(req.method()+' '+url.pathname);
            return route.abort();
        }
        if (url.pathname.includes('/pose-') && url.pathname.endsWith('.onnx')) pose = true;
        if (url.pathname.includes('/matte-') && url.pathname.endsWith('.onnx')) matte = true;
        return route.continue();
    });
    const el = id=>page.locator('#'+id);
    const click = id=>el(id).click();
    await page.goto(base+'?lang=zh-TW');
    const cameras = await page.evaluate(async()=>(await navigator.mediaDevices.enumerateDevices())
        .filter(device=>device.kind==='videoinput').map(device=>device.label));
    assert.ok(cameras.length===1 && basename(cameras[0])==='pair.y4m','Expected only the virtual video input');
    await el('height').fill(heightCm);
    await click('pair-camera');
    if (timed) await click('pair-timed');
    await click('pair-start');
    await page.waitForFunction(()=>document.querySelector('#shoot')?.disabled===false);
    const video = await page.locator('video').evaluate(video=>{
        const stream = video.srcObject;
        if (stream.getAudioTracks().length || stream.getVideoTracks().length!==1)
            throw Error('Unexpected media tracks');
        const [track] = stream.getVideoTracks();
        window.trackState = ()=>track.readyState;
        const {width,height} = track.getSettings();
        return [width,height];
    });
    await click('shoot');
    await el('pair-confirm').waitFor();
    assert.equal(await page.evaluate(()=>window.trackState()),'ended');
    assert.equal(pose,!timed);
    assert.equal(matte,false);
    assert.equal(await page.locator('.pair-shot canvas').count(),2);
    const output = {video};
    // BodyM is white on black. The editor displays the retained pixels
    // in dark green on an off-white background at the original resolution.
    const signature = (target,editor) => target.evaluate(async (canvas,editor)=>{
        const {width,height} = canvas;
        const {data} = canvas.getContext('2d').getImageData(0,0,width,height);
        const mask = new Uint8Array(width*height);
        for (let i=0;i<mask.length;i++) mask[i] = Number(editor ? data[4*i]<128 : data[4*i]>=128);
        const digest = new Uint8Array(await crypto.subtle.digest('SHA-256',mask));
        const out = {size:[width,height],sha256:Array.from(digest,b=>b.toString(16).padStart(2,'0')).join('')};
        if (editor) {
            let s = '';
            for (let i=0;i<mask.length;i+=8192)
                s += String.fromCharCode(...mask.subarray(i,i+8192));
            out.mask = btoa(s);
        }
        return out;
    },editor);
    const views = ['front','side'];
    for (const view of views) {
        const shot = el('shot-'+view).locator('canvas');
        output[view] = color
            ? {png:await shot.evaluate(canvas=>canvas.toDataURL('image/png').split(',')[1])}
            : await signature(shot,false);
    }
    await click('pair-confirm');
    await page.waitForFunction(()=>document.querySelector('#build')?.disabled===false);
    assert.equal(matte,color);
    if (color) for (const view of views) {
        await page.locator('#card-'+view+' [data-action="edit"]').click();
        await page.locator('[data-mode="mask"]').click();
        Object.assign(output[view],await signature(el('painting'),true));
        await page.keyboard.press('Escape');
        await el('modal').waitFor({state:'hidden'});
    }
    await click('build');
    await el('results').waitFor();
    await el('measure-line').selectOption('arm_length');
    const arm=page.locator('svg[data-dimension=arm_length]');
    await arm.waitFor();
    assert.equal(await arm.locator('[data-anchor]').count(),3);
    const displayed=Number.parseFloat(await arm.locator('text').textContent());
    const pending = page.waitForEvent('download');
    await page.locator('[data-save="json"]').click();
    const report = JSON.parse(await readFile(await (await pending).path(),'utf8'));
    assert.equal(report.mesh.vertices,37105);
    assert.equal(report.mesh.triangles,74000);
    assert.ok(Math.abs(displayed-report.measurements_cm.arm_length)<.0501);
    assert.equal('lengths' in report,false);
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({...output,measurements_cm:report.measurements_cm}));
} finally {
    await browser.close();
}
