// Generate deliberately poor exposures from a public example, on device.
// The brightness warning must never change valid mask pixels or block a fit.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { cameraStream, chromiumArgs } from './pages_support.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base = process.argv[2] || 'http://127.0.0.1:8766/';
const site = new URL(base);
assert.ok(['127.0.0.1','localhost','verliererk.github.io'].includes(site.hostname));
const browser = await chromium.launch(chromiumArgs());
try {
    const page = await browser.newPage({viewport:{width:375,height:812},isMobile:true,hasTouch:true,serviceWorkers:'block'});
    const errors = [], models = [];
    await page.addInitScript(cameraStream);
    page.setDefaultTimeout(45000);
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',request=>{
        const url = new URL(request.url());
        if (url.protocol==='blob:') return;
        if (url.origin!==site.origin || request.method()!=='GET' || request.postData() ||
                !url.pathname.startsWith(site.pathname) || url.href.includes('local-light'))
            errors.push(request.url());
        if (/\.(bin|onnx|wasm)$/.test(url.pathname)) models.push(url.pathname);
    });
    const el = id=>page.locator('#'+id);
    const click = id=>el(id).click();
    const assessment = view=>page.locator('#card-'+view+' .assessment');
    const select = async (view,kind)=>{
        const png = await page.evaluate(async ({view,kind})=>{
            const image = new Image();
            image.src = 'bodym-'+view+'.png';
            await image.decode();
            const c = document.createElement('canvas');
            c.width = image.width;
            c.height = image.height;
            const ctx = c.getContext('2d');
            ctx.drawImage(image,0,0);
            const pixels = ctx.getImageData(0,0,c.width,c.height);
            const {data} = pixels;
            const shade = {black:0,white:255,gray:128,alpha:0}[kind];
            for (let i=0;i<data.length;i+=4) {
                const inside = data[i]>127;
                const gray = shade ?? (inside ? kind==='dim' ? 24 : 1 : 0);
                data[i]=data[i+1]=data[i+2]=gray;
                if (kind==='alpha') data[i+3] = inside?255:0;
            }
            ctx.putImageData(pixels,0,0);
            return c.toDataURL().split(',')[1];
        },{view,kind});
        await el('file-'+view).setInputFiles({
            name:'local-light.png',mimeType:'image/png',buffer:Buffer.from(png,'base64'),
        });
        await el('busy').waitFor({state:'hidden'});
    };
    await page.goto(base+'?lang=zh-TW');
    await el('height').fill('174');
    for (const [kind,text] of [['black','太暗'],['white','太亮'],['gray','看不清輪廓']]) {
        await select('front',kind);
        await el('feedback').waitFor();
        assert.ok((await el('feedback').textContent()).includes(text));
    }
    const cover = value=>page.evaluate(v=>{ window.fixture.cover=v; },value);
    const shoot = async ()=>{
        await page.waitForFunction(()=>document.getElementById('shoot')?.disabled===false);
        await el('timer').selectOption('0');
        await click('shoot');
        await el('accept').waitFor();
    };
    await cover('#080808');
    await page.locator('#card-front [data-action=camera]').click();
    await shoot();
    assert.match(await el('camera-feedback').textContent(),/太暗/);
    assert.equal(await el('accept').isEnabled(),true);
    if (process.env.PAGES_SCREENSHOTS)
        await page.screenshot({path:process.env.PAGES_SCREENSHOTS+'/single-dark.png'});
    await cover(null);
    await click('retake');
    await shoot();
    assert.doesNotMatch(await el('camera-feedback').textContent(),/太暗|太亮|看不清/);
    await page.keyboard.press('Escape');
    assert.ok(await page.evaluate(()=>window.fixture.tracks.every(t=>t.readyState==='ended')));
    assert.deepEqual(models,[]);
    await select('front','binary');
    await select('side','alpha');
    for (const view of ['front','side']) {
        await assessment(view).waitFor();
        assert.doesNotMatch(await assessment(view).textContent(),/太暗|太亮|看不清/);
    }
    assert.equal(models.some(url=>url.endsWith('.onnx')),false);
    await select('front','gray');
    await el('feedback').waitFor();
    assert.match(await el('feedback').textContent(),/看不清輪廓/);
    assert.equal(await el('build').isEnabled(),true);
    await select('front','dim');
    assert.match(await assessment('front').textContent(),/太暗/);
    assert.equal(await el('build').isEnabled(),true);
    await click('swap');
    await el('busy').waitFor({state:'hidden'});
    assert.match(await assessment('side').textContent(),/太暗/);
    assert.doesNotMatch(await assessment('front').textContent(),/太暗/);
    await click('swap');
    await el('busy').waitFor({state:'hidden'});
    assert.match(await assessment('front').textContent(),/太暗/);
    await page.locator('#card-front [data-action=compare]').click();
    assert.match(await el('pose-warning').textContent(),/太暗/);
    await page.keyboard.press('Escape');
    await click('language');
    assert.match(await assessment('front').textContent(),/too dark/);
    await click('build');
    await el('results').waitFor();
    assert.match(await el('warnings').textContent(),/Front · .*too dark/);
    const pending = page.waitForEvent('download');
    await page.locator('[data-save=json]').click();
    const report = JSON.parse(await readFile(await (await pending).path(),'utf8'));
    assert.ok(report.diagnostics.capture_advice.includes('front_dark'));
    assert.equal(Object.keys(report.measurements_cm).length,19);
    assert.equal(report.inputs.front,'ppmattingv2');
    assert.equal(report.inputs.side,'alpha');
    await click('back');
    await click('clear');
    await click('confirm-clear');
    for (const view of ['front','side']) {
        assert.equal(await assessment(view).isVisible(),false);
        assert.equal(await assessment(view).locator('[role=status]').textContent(),'');
    }
    assert.equal(await el('build').isEnabled(),false);
    assert.deepEqual(errors,[]);
    console.log('Lighting passed blocked lens, glare, blank photos without models, retake, 0/1 masks, alpha, swap, fit, export and clear.');
} finally {
    await browser.close();
}
