// Check reduced capability paths without changing a browser installation.
// Suppress just the in-app SIMD probe, in both the page and the workers.
// The scalar WASM binary and both of the public masks are genuine assets.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { chromiumArgs, sampleCheck } from './pages_support.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base=process.argv[2] || 'http://127.0.0.1:8766/';
const site=new URL(base);
assert.ok(['127.0.0.1','localhost','verliererk.github.io'].includes(site.hostname));
const browser=await chromium.launch(chromiumArgs(['--disable-webgl']));
const fixture=async (source,view)=>({
    name:'local-picture.png',mimeType:'image/png',
    buffer:await readFile(new URL('../examples/'+source+'/'+view+'.png',import.meta.url)),
});
const errors=[];
async function open(mode) {
    const context=await browser.newContext({
        viewport:{width:360,height:640},isMobile:true,hasTouch:true,serviceWorkers:'block',
    });
    const page=await context.newPage();
    page.setDefaultTimeout(55000);
    page.on('pageerror',e=>errors.push(e.message));
    const models=[];
    await context.route('**/*',async route=>{
        const req=route.request(),url=new URL(req.url());
        if (url.protocol==='blob:') return route.continue();
        if (req.method()!=='GET'||url.origin!==site.origin||!url.pathname.startsWith(site.pathname)||req.postData()) {
            errors.push(req.method()+' '+url.pathname);
            return route.abort();
        }
        if (/\.(onnx|bin|wasm)$/.test(url.pathname)) models.push(url.pathname.split('/').at(-1));
        if (mode==='scalar' && url.pathname.endsWith('/support.mjs')) {
            const response=await route.fetch();
            assert.ok(response.ok());
            return route.fulfill({response,body:'WebAssembly.validate=()=>false;\n'+await response.text()});
        }
        return route.continue();
    });
    await page.addInitScript(mode=>{
        if (mode==='unsupported') Object.defineProperty(window,'WebAssembly',{value:undefined});
        if (mode==='absent') Object.defineProperty(navigator,'mediaDevices',{value:undefined});
        if (mode==='denied') {
            window.prompts=0;
            Object.defineProperty(navigator,'mediaDevices',{value:{
                async getUserMedia() {
                    window.prompts++;
                    throw new DOMException('Camera permission denied','NotAllowedError');
                },
            }});
        }
    },mode);
    await page.goto(base+'?lang=zh-TW');
    const el=id=>page.locator('#'+id);
    const click=id=>el(id).click();
    const card=(view,action)=>page.locator('#card-'+view+' [data-action='+action+']');
    await el('card-front').waitFor();
    return {page,el,click,card,models,close:()=>context.close()};
}
try {
    {
        const {page,el,click,card,models,close}=await open('scalar');
        assert.match(await el('limited').innerText(),/WebAssembly SIMD/);
        assert.equal(await el('sample-more').isVisible(),false);
        assert.equal(await el('pair-camera').isVisible(),false);
        assert.equal(await card('front','camera').isVisible(),false);
        await el('file-front').setInputFiles(await fixture('comfi','front'));
        await el('feedback').waitFor();
        assert.match(await el('feedback').innerText(),/WebAssembly SIMD/);
        assert.deepEqual(models,[]);
        const {needed,parts}=await page.evaluate(async()=>{
            const {missingAssets}=await import('./resources.mjs');
            const {bundles}=await import('./assets.mjs');
            return {needed:await missingAssets(await caches.open('fixture'),null,new Set()),parts:bundles.body.parts};
        });
        assert.ok(parts.length>1);
        assert.deepEqual(needed,[...parts,'calibration','review','scalar']);
        await click('sample');
        await el('results').waitFor();
        await sampleCheck(page,[89.0,78.0,97.1]);
        assert.ok(models.some(name=>name.startsWith('gnm_scalar-')));
        assert.ok(!models.some(name=>/\.onnx$|^ort-|^gnm_mesh-/.test(name)));
        const pixels=()=>el('model').evaluate(c=>{
            if (c.getContext('webgl')!==null) throw Error('Expected software rendering');
            const rgba=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
            let area=0, moment=0;
            for(let i=3;i<rgba.length;i+=4) if (rgba[i]) {
                area++;
                moment+=i*rgba[i-2];
            }
            return {area,moment};
        });
        const front=await pixels();
        assert.ok(front.area>1000);
        await click('language');
        await page.locator('[data-view=side]').click();
        await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>resolve())));
        assert.notDeepEqual(await pixels(),front);
        await el('measure-line').selectOption('height');
        const height=page.locator('[data-dimension=height]');
        await height.waitFor();
        assert.equal(await height.locator('text').textContent(),'174.0 cm');
        assert.equal(await height.locator('[data-anchor]').count(),2);
        await page.locator('#ruler summary').click();
        await height.waitFor({state:'detached'});
        await el('ruler-target').fill('105.1');
        await click('ruler-set');
        await click('outline-mode');
        assert.match(await el('overlay-reading').innerText(),/105\.1 cm/);
        await click('back');
        assert.match(await el('limited').innerText(),/transparent cutouts/);
        await click('sample');
        assert.equal(await page.locator('[data-example=comfi]').isVisible(),false);
        await page.keyboard.press('Escape');
        await close();
        console.log('Scalar fitting, skipped photo downloads, software rotation, height, ruler and overlay passed.');
    }
    {
        const {page,el,click,card,close}=await open('absent');
        assert.match(await el('limited').innerText(),/相機 App/);
        assert.equal(await el('pair-camera').isVisible(),false);
        await click('guide');
        await click('guide-practice');
        await el('practice').waitFor();
        await click('practice-back');
        await page.keyboard.press('Escape');
        await card('front','details').click();
        assert.equal(await el('demo-shot').isVisible(),false);
        await page.keyboard.press('Escape');
        await el('file-front').setInputFiles(await fixture('comfi','front'));
        await card('front','compare').click();
        assert.match(await el('pose-retake').innerText(),/選照片/);
        const pending=page.waitForEvent('filechooser');
        await click('pose-retake');
        const dialog=await pending;
        assert.equal(await dialog.element().getAttribute('id'),'file-front');
        await dialog.setFiles(await fixture('bodym','front'));
        await page.waitForFunction(()=>document.querySelector('#card-front .photo-copy').textContent.includes('黑白剪影'));
        await close();
        console.log('Without the camera API, file selection, matting and mask replacement passed.');
    }
    {
        const {page,el,click,card,close}=await open('denied');
        await click('pair-camera');
        assert.equal(await page.evaluate(()=>window.prompts),0);
        await click('pair-start');
        await el('camera-error').waitFor();
        assert.equal(await page.evaluate(()=>window.prompts),1);
        assert.match(await el('camera-error').innerText(),/相機權限/);
        const pending=page.waitForEvent('filechooser');
        await click('pick-front');
        await (await pending).setFiles(await fixture('bodym','front'));
        await card('front','compare').waitFor();
        assert.equal(await page.evaluate(()=>window.prompts),1);
        await close();
        console.log('Denied paired capture can switch directly to a front image with no further prompt.');
    }
    {
        const {el,click,models,close}=await open('unsupported');
        assert.equal(await el('unsupported').isVisible(),true);
        assert.equal(await el('sample').isDisabled(),true);
        assert.equal(await el('offline').isVisible(),false);
        await click('guide');
        await click('guide-practice');
        await el('practice').waitFor();
        assert.deepEqual(models,[]);
        await close();
    }
    assert.deepEqual(errors,[]);
} finally {
    await browser.close();
}
