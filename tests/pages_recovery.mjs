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
    let failure = 'network', matte = 0;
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
            matte++;
            if (failure === 'network') return route.abort();
            if (failure === 'corrupt') return route.fulfill({body:'incomplete'});
        }
        if (url.pathname.includes('/pose-') && failure === 'pose') return route.abort();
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
    await el('height').fill('177');
    await choose('front');
    await el('retry-photo').waitFor();
    assert.match(await el('modal-body').textContent(),/下載中斷/);
    assert.equal(await el('file-front').inputValue(),'');
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    failure = 'corrupt';
    await click('retry-photo');
    await el('retry-photo').waitFor();
    assert.match(await el('modal-body').textContent(),/不完整/);
    failure = null;
    await click('retry-photo');
    await page.locator('#card-front .assessment').waitFor();
    assert.equal(matte,3);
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
    assert.equal(matte,3);
    await click('clear');
    await click('confirm-clear');
    assert.equal(await page.evaluate(async()=>{
        const {assets} = await import('./assets.mjs');
        const name = (await caches.keys()).find(key=>key.endsWith(':models'));
        return (await caches.open(name)).delete(assets.matte.url);
    }),true);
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
    assert.deepEqual(errors,[]);
    console.log('Camera recovery passed missing pose model, manual fallback, ended track, reconnect and background cancel.');
} finally {
    await browser.close();
}
