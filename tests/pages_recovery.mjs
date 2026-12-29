// Interrupt individual public downloads in an isolated browser context.
// Only bundled public photos are used and no real camera or permission is needed.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { cameraStream, chromiumArgs } from './pages_support.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base = process.argv[2] || 'http://127.0.0.1:8766/';
const site = new URL(base);
assert.ok(['localhost','127.0.0.1','verliererk.github.io'].includes(site.hostname));
const browser = await chromium.launch(chromiumArgs());
try {
    const context = await browser.newContext({viewport:{width:360,height:640},isMobile:true,hasTouch:true,serviceWorkers:'block'});
    const page = await context.newPage();
    const errors = [];
    let failure = 'network', release;
    const delayed = new Promise(resolve=>{ release=resolve; });
    const matte = [];
    page.on('pageerror',e=>errors.push(e.message));
    page.setDefaultTimeout(40000);
    await page.addInitScript(cameraStream);
    await context.route('**/*',async route=>{
        const request = route.request();
        const url = new URL(request.url());
        if (url.protocol === 'blob:') return route.continue();
        if (url.origin !== site.origin || !url.pathname.startsWith(site.pathname) || request.method() !== 'GET'
            || request.postData() || /private-name/.test(url.href)) {
            errors.push(request.method()+' '+url.pathname);
            return route.abort();
        }
        if (url.pathname.includes('/matte-')) {
            matte.push(url.pathname.split('/').at(-1));
            if (url.pathname.endsWith(interrupt)) {
                if (failure === 'network') return route.abort();
                if (failure === 'corrupt') return route.fulfill({body:'incomplete'});
            }
        }
        if (url.pathname.includes('/pose-') && failure === 'pose') return route.abort();
        if (url.pathname.includes('/pose-') && failure === 'slow') await delayed;
        return route.continue();
    });
    const el = id => page.locator('#'+id);
    const click = id => el(id).click();
    const ready = () => page.waitForFunction(()=>document.getElementById('shoot')?.disabled===false);
    const stopped = () => page.waitForFunction(()=>window.fixture.tracks.every(t=>t.readyState==='ended'));
    const image = await readFile(new URL('../examples/comfi/front.png',import.meta.url));
    const choose = view => el('file-'+view).setInputFiles({
        name:'private-name.png', mimeType:'image/png', buffer:image,
    });
    await page.goto(base+'?lang=zh-TW');
    const parts = await page.evaluate(async()=>{
        const {assets,bundles} = await import('./assets.mjs');
        return bundles.matte.parts.map(key=>assets[key].url);
    });
    const interrupt = parts.at(-1);
    const cached = () => page.evaluate(async()=>{
        const name=(await caches.keys()).find(key=>key.endsWith(':models'));
        const files=await (await caches.open(name)).keys();
        return files.map(request=>request.url.split('/').at(-1));
    });
    await el('height').fill('177');
    await choose('front');
    await el('retry-photo').waitFor();
    assert.match(await el('modal-body').textContent(),/下載中斷/);
    assert.equal(await el('file-front').inputValue(),'');
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    const saved=(await cached()).filter(url=>parts.includes(url));
    assert.ok(saved.length>=2 && !saved.includes(interrupt));
    failure = 'corrupt';
    await click('retry-photo');
    await el('retry-photo').waitFor();
    assert.match(await el('modal-body').textContent(),/不完整/);
    failure = null;
    await click('retry-photo');
    await page.locator('#card-front .assessment').waitFor();
    for (const url of saved) assert.equal(matte.filter(key=>key===url).length,1);
    assert.equal(matte.filter(key=>key===interrupt).length,3);
    assert.deepEqual((await cached()).filter(url=>parts.includes(url)).sort(),[...parts].sort());
    const downloads=matte.length;
    assert.equal(await el('height').inputValue(),'177');
    assert.equal(await page.locator('#cards canvas:visible').count(),1);
    await click('clear');
    await click('confirm-clear');
    failure = 'network';
    // The earlier successful retry saved a verified public model. A later
    // network outage must not affect this hit. Evict just that fixture to
    // exercise the missing-download path again in the disposable profile.
    await choose('side');
    await page.locator('#card-side .assessment').waitFor();
    assert.equal(matte.length,downloads);
    await click('clear');
    await click('confirm-clear');
    assert.equal(await page.evaluate(async url=>{
        const name = (await caches.keys()).find(key=>key.endsWith(':models'));
        return (await caches.open(name)).delete(url);
    },interrupt),true);
    await choose('side');
    await el('retry-photo').waitFor();
    await page.keyboard.press('Escape');
    await el('modal').waitFor({state:'hidden'});
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    assert.equal(await el('file-side').inputValue(),'');
    console.log('Photo recovery passed failed network, incomplete model, retry without re-selection and discard.');
    failure = 'pose';
    await click('pair-camera');
    await click('pair-start');
    await ready();
    await click('shoot');
    await el('pair-reason').waitFor();
    await stopped();
    assert.match(await el('pair-reason').textContent(),/即時提醒/);
    await click('pair-single');
    await ready();
    await el('timer').selectOption('auto');
    await click('shoot');
    await page.waitForFunction(()=>document.getElementById('camera-feedback')?.textContent.includes('即時提醒暫時無法使用'));
    assert.equal(await el('timer').inputValue(),'10');
    assert.equal(await el('timer').isEnabled(),true);
    assert.equal(await el('countdown').isVisible(),false);
    assert.equal(await el('accept').isVisible(),false);
    await page.evaluate(()=>window.fixture.tracks.at(-1).dispatchEvent(new Event('ended')));
    await stopped();
    await el('reconnect').waitFor();
    await click('reconnect');
    await ready();
    await click('shoot');
    await el('countdown').waitFor();
    await page.evaluate(()=>{
        Object.defineProperty(document,'hidden',{value:true,configurable:true});
        document.dispatchEvent(new Event('visibilitychange'));
    });
    await stopped();
    await el('reconnect').waitFor();
    assert.equal(await el('countdown').isVisible(),false);
    assert.equal(await el('accept').isVisible(),false);
    await page.evaluate(()=>{ delete document.hidden; });
    await page.keyboard.press('Escape');
    console.log('Camera recovery passed missing pose model, manual fallback, ended track, reconnect and background cancel.');

    // Start sideways, then move into position while the network is
    // blocked. The first posture tip must use the new view, never a stale one.
    failure='slow';
    await page.evaluate(()=>{Object.assign(window.fixture,{sample:'bodym',view:'side'});});
    await click('pair-camera');
    await click('pair-start');
    await ready();
    const request=page.waitForRequest(req=>/\/pose-[0-9a-f]+\.onnx$/.test(req.url()));
    await el('camera-feedback').evaluate(node=>{
        window.tips=[];
        new MutationObserver(()=>window.tips.push(node.textContent)).observe(node,{childList:true});
    });
    await click('shoot');
    await request;
    await page.evaluate(()=>{window.fixture.view='front';});
    await page.waitForTimeout(450);
    assert.equal(await el('countdown').isVisible(),false);
    release();
    await el('countdown').waitFor();
    const tips=await page.evaluate(()=>window.tips.join(' '));
    assert.doesNotMatch(tips,/像側面/);
    assert.match(tips,/保持姿勢/);
    await page.keyboard.press('Escape');
    await stopped();
    assert.deepEqual(errors,[]);
    console.log('Live tips wait for a fresh frame after the pose download.');
} finally {
    await browser.close();
}
