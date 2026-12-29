// Serve outputs/samples/pages over loopback or pass the public Pages URL.
// Use an already installed Chromium. Exercise public examples only.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { chromiumArgs, sampleCheck } from './pages_support.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base = process.argv[2] || 'http://127.0.0.1:8766/';
const origin = new URL(base);
assert.ok(['localhost', '127.0.0.1', 'verliererk.github.io'].includes(origin.hostname));
assert.ok(base.endsWith('/'));
const browser = await chromium.launch(chromiumArgs());
try {
    const context = await browser.newContext({ viewport:{width:390,height:844}, acceptDownloads:true });
    const page = await context.newPage();
    const errors = [], requests = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', m=>{ if (m.type()==='error' && !m.text().includes('favicon')) errors.push(m.text().slice(0,260)); });
    context.on('request', request => {
        if (!/^https?:/.test(request.url())) return;
        const url = new URL(request.url());
        requests.push(url.pathname);
        if (url.origin !== origin.origin || !url.pathname.startsWith(origin.pathname) ||
                request.method() !== 'GET' || request.postData() || url.search && url.search !== '?lang=en') {
            errors.push('Unexpected request ' + request.method() + ' ' + url.pathname);
        }
    });
    page.setDefaultTimeout(120000);
    const el = id => page.locator('#'+id);
    const click = async id => el(id).click();
    const visible = (id,state = 'visible') => el(id).waitFor({state});
    const noOverflow = async () => assert.deepEqual(await page.evaluate(() =>
        [document.documentElement.scrollWidth,document.documentElement.clientWidth]),[390,390]);
    const download = async format => {
        const pending = page.waitForEvent('download');
        await page.locator('[data-save="'+format+'"]').click();
        return readFile(await (await pending).path());
    };
    await page.goto(base);
    await visible('card-side');
    await page.waitForFunction(()=>!!navigator.serviceWorker?.controller);
    await noOverflow();
    assert.equal(await el('build').isDisabled(),true);
    assert.equal(requests.some(url => /\.(wasm|bin|onnx)$/.test(url)),false);
    const diagrams = async re => {
        assert.equal(await page.locator('.mini-guide .examples-row figure').count(),3);
        assert.equal(await page.locator('.mini-guide [data-icon="check"]').count(),1);
        assert.equal(await page.locator('.mini-guide [data-icon="close"]').count(),2);
        assert.match(await page.locator('.mini-guide').textContent(),re);
    };
    await click('guide');
    await diagrams(/齊腰水平/);
    await click('guide-next');
    await diagrams(/手臂微張/);
    assert.ok((await el('modal-body').textContent()).includes('25–35°'));
    await click('guide-next');
    assert.ok((await el('modal-body').textContent()).includes('90°'));
    await diagrams(/腳跟對齊/);
    await click('guide-next');
    await click('sample');
    await visible('results');
    await noOverflow();
    assert.equal(requests.some(url => url.endsWith('.onnx')),false);
    const expected = [89.0,78.0,97.1];
    await sampleCheck(page,expected);
    await page.locator('[data-select="waist"]').click();
    await page.locator('#ruler summary').click();
    await el('ruler-target').fill('105.0');
    await click('ruler-set');
    assert.equal(await el('ruler-level').textContent(),'105.0 cm');
    assert.ok(Number.parseFloat(await el('ruler-girth').textContent()) > 60);
    // Reopen the panel, then type before the native "toggle" task fires.
    await page.evaluate(async () => {
        document.querySelector('#ruler summary').click();
        await Promise.resolve();
        document.querySelector('#ruler summary').click();
        await Promise.resolve();
        const input = document.getElementById('ruler-target');
        input.value = '104.9';
        input.dispatchEvent(new Event('input',{bubbles:true}));
    });
    await click('ruler-set');
    assert.equal(await el('ruler-level').textContent(),'104.9 cm');
    await click('outline-mode');
    await visible('comparison');
    assert.match(await el('overlay-reading').textContent(),/104\.9 cm/);
    assert.equal(await el('overlay-photo').isVisible(),false);
    await click('overlay-zoom');
    await el('ruler-target').fill('101.3');
    await click('ruler-set');
    assert.match(await el('overlay-reading').textContent(),/101\.3 cm/);
    await page.locator('[data-tape=natural_waist]').click();
    assert.match(await el('overlay-reading').textContent(),/最細腰圍/);
    assert.equal(await el('overlay').isVisible(),true);
    await click('mesh-mode');
    assert.equal(await el('comparison').evaluate(c=>c.width),1);
    await click('language');
    assert.equal(await page.locator('html').getAttribute('lang'),'en');
    await sampleCheck(page,expected);
    await el('measure-line').selectOption('height');
    await page.locator('[data-dimension=height]').waitFor();
    const report = JSON.parse(await download('json'));
    assert.equal(Object.keys(report.measurements_cm).length,19);
    assert.equal(Object.keys(report.section_heights_cm).length,11);
    assert.equal('lengths' in report,false);
    assert.equal(report.inputs.height_cm,174);
    assert.equal(report.inputs.weight_kg,56.7);
    assert.deepEqual(report.diagnostics.capture_advice,['tilt_low']);
    assert.equal(report.diagnostics.flags.includes('tilt_low'),false);
    assert.equal((await download('csv')).toString().trim().split('\n').length,20);
    const glb = await download('glb');
    assert.equal(glb.readUInt32LE(0),0x46546c67);
    assert.equal(glb.readUInt32LE(8),glb.length);
    const header = JSON.parse(glb.toString('utf8',20,20+glb.readUInt32LE(12)));
    assert.equal(header.accessors[0].count,37105);
    assert.equal(header.accessors[2].count,74000*3);
    assert.equal(header.meshes[0].primitives.length,1);
    assert.equal(header.accessors.length,3);
    assert.equal(header.accessors[0].min[1],0);
    assert.ok(Math.abs(header.accessors[0].max[1]-1.74)<1e-6);
    const obj = (await download('obj')).toString();
    assert.equal(obj.match(/^v /gm).length,37105);
    assert.equal(obj.match(/^f /gm).length,74000);
    await click('back');
    await click('swap');
    await page.locator('#pair-notice.danger').waitFor();
    assert.match(await el('pair-notice').textContent(),/reversed/i);
    assert.equal(await el('build').isDisabled(),true);
    await click('swap');
    await page.waitForFunction(()=>document.getElementById('pair-notice').textContent.includes('pointing up'));
    assert.equal(await el('build').isDisabled(),false);
    await page.locator('#card-front [data-action="edit"]').click();
    await page.locator('[data-tool="erase"]').click();
    await el('painting').click();
    await click('undo');
    await click('done-mask');
    await visible('modal','hidden');
    await el('weight').fill('');
    await click('build');
    await visible('results');
    const heightOnly = JSON.parse(await download('json'));
    assert.equal(heightOnly.inputs.weight_kg,null);
    assert.notEqual(heightOnly.measurements_cm.chest,report.measurements_cm.chest);
    await click('back');
    const front = new URL('../examples/bodym/front.png',import.meta.url);
    const choose = async slot => el('file-'+slot).setInputFiles({
        name:'private-name-must-never-leave-device.png', mimeType:'image/png', buffer:await readFile(front),
    });
    await choose('front');
    await visible('sample-banner','hidden');
    assert.equal(await el('height').inputValue(),'');
    assert.equal(await el('weight').inputValue(),'');
    assert.equal(await el('build').isDisabled(),true);
    await choose('side');
    await visible('pair-notice');
    assert.match(await el('pair-notice').textContent(),/silhouettes match/i);
    assert.equal(await el('build').isDisabled(),true);
    await click('clear');
    await click('confirm-clear');
    await visible('clear','hidden');
    assert.equal(await el('primary').textContent(),'');
    assert.equal(await el('ruler-target').inputValue(),'');
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    assert.equal(await el('file-front').inputValue(),'');
    await click('sample-more');
    await page.locator('[data-example="comfi"]').click();
    await visible('results');
    await sampleCheck(page,[97.8,78.3,97.0]);
    assert.ok(!requests.some(path=>path.includes('/pose-') && path.endsWith('.onnx')));
    assert.match(await el('warnings').textContent(),/leg/i);
    await click('outline-mode');
    assert.match(await el('overlay-reading').textContent(),/78\.3 cm .*105\.9 cm/);
    const sampleBitmap = () => el('comparison').evaluate(canvas=>{
        const data=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
        let green=0,orange=0,sum=0;
        for (let i=0;i<data.length;i+=4) {
            if (data[i]===0 && data[i+1]===120 && data[i+2]===98) green++;
            if (data[i]===206 && data[i+1]===87 && data[i+2]===11) orange++;
            sum+=data[i];
        }
        return {green,orange,sum};
    });
    const plain = await sampleBitmap();
    assert.ok(plain.green>100 && plain.orange>100);
    await click('overlay-photo');
    assert.notEqual((await sampleBitmap()).sum,plain.sum);
    await click('overlay-zoom');
    await click('mesh-mode');
    await click('outline-mode');
    assert.equal(await el('overlay-photo').getAttribute('aria-pressed'),'false');
    await click('mesh-mode');
    await click('offline');
    await visible('offline-state');
    await page.waitForFunction(()=>!document.querySelector('#prepare')?.disabled || document.querySelector('#prepare')?.hidden);
    if (await el('prepare').isVisible()) await click('prepare');
    await page.waitForFunction(()=>document.querySelector('#offline-state')?.textContent.includes('Ready'));
    const cached = await page.evaluate(async () => {
        const keys = await caches.keys(), urls = [];
        for (const key of keys.filter(k=>k.startsWith('gnm-body-fit:'))) {
            const store=await caches.open(key);
            urls.push(...(await store.keys()).map(request=>request.url));
        }
        return urls;
    });
    assert.ok(cached.some(url=>url.endsWith('.onnx')));
    assert.ok(cached.every(url=>!url.includes('private-name') && !url.includes('?')));
    assert.ok(requests.every(url=>!url.includes('private-name')));
    assert.deepEqual(await page.evaluate(async () => [
        Object.keys(localStorage), Object.keys(sessionStorage),
        indexedDB.databases ? (await indexedDB.databases()).map(d=>d.name) : [],
    ]),[[],[],[]]);
    await page.keyboard.press('Escape');
    await context.setOffline(true);
    await page.reload();
    await visible('card-front');
    assert.equal(await el('height').inputValue(),'');
    await click('sample-more');
    await page.locator('[data-example="comfi"]').click();
    await visible('results');
    await sampleCheck(page,[97.8,78.3,97.0]);
    await noOverflow();
    assert.deepEqual(errors,[]);
    console.log('Browser passed: models, photos, ruler, four exports, edits, invalid pairs, privacy, offline photo fit.');
} finally {
    await browser.close();
}
