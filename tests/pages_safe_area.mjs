// Chromium can emulate the CSS insets of a standalone app. No device,
// camera permission or browser installation is needed for this layout test.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { cameraStream, chromiumArgs } from './pages_support.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base = process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['127.0.0.1','localhost','verliererk.github.io'].includes(new URL(base).hostname));
const browser = await chromium.launch(chromiumArgs());
try {
    const page = await browser.newPage({hasTouch:true,isMobile:true,serviceWorkers:'block'});
    const client = await page.context().newCDPSession(page);
    const errors = [];
    page.on('pageerror',e=>errors.push(e.message));
    await page.addInitScript(cameraStream);
    const click = selector => page.locator(selector).click();
    const close = async () => {
        await page.keyboard.press('Escape');
        await page.locator('#modal').waitFor({state:'hidden'});
    };
    // Include a cutout on only one side, then rotate the same open dialog.
    const phones = [
        [393,852,59,0,34,0], [852,393,0,59,21,59],
        [375,812,44,0,34,0], [812,375,0,44,21,44],
        [360,800,32,0,30,0], [800,360,0,0,30,32], [800,360,0,32,30,0],
        [320,568,20,0,12,0], [640,360,0,32,24,32],
    ];
    async function check(stage,selectors) {
        for (const [width,height,top,right,bottom,left] of phones) {
            const insets = {top,right,bottom,left};
            await page.setViewportSize({width,height});
            await client.send('Emulation.setSafeAreaInsetsOverride',{insets});
            const failures = await page.evaluate(async ({stage,selectors,top,right,bottom,left})=>{
                if (stage==='home') window.scrollTo(0,0);
                await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
                const problems = [];
                const inside = r=>r.left>=left-1 && r.top>=top-1 &&
                    r.right<=innerWidth-right+1 && r.bottom<=innerHeight-bottom+1;
                const dialog = document.querySelector('dialog[open]');
                if (dialog && !inside(dialog.getBoundingClientRect())) problems.push('dialog');
                const container = dialog ? document.getElementById('modal-body') : document.documentElement;
                if (container.scrollWidth>container.clientWidth+1) problems.push('horizontal scroll');
                for (const selector of selectors) {
                    const control = document.querySelector(selector);
                    if (!control?.getClientRects().length) { problems.push('missing '+selector); continue; }
                    const r = control.getBoundingClientRect();
                    const hit = y=>control.contains(document.elementFromPoint(r.x+r.width/2,y));
                    if (!inside(r) || !hit(r.top+3) || !hit(r.bottom-3)) problems.push(selector);
                }
                return problems;
            },{stage,selectors,...insets});
            assert.deepEqual(failures,[],stage+' '+width+' × '+height+' '+JSON.stringify(insets));
        }
    }
    const header = ['#modal-title','.modal-head .close'];
    for (const lang of ['zh-TW','en']) {
        await page.goto(base+'?lang='+lang);
        await page.locator('#height').fill('174');
        await page.locator('#height').blur();
        await check('home',['.brand','#privacy','#language','#clear','#sample-more']);
        await click('#guide');
        await check('guide',[...header,'#guide-practice','#guide-next']);
        await click('#guide-practice');
        await click('#practice-pause');
        await check('practice',[...header,'#practice-audio','#practice-pause','#practice-back']);
        await close();
        await click('#pair-camera');
        await check('setup',[...header,'#pair-single','#pair-start']);
        await click('#pair-start');
        await page.waitForFunction(()=>document.querySelector('#shoot')?.disabled===false);
        await check('camera',[...header,'#level-toggle','#shoot','#audio','#flip','#live','#file-instead']);
        await close();
        await page.waitForFunction(()=>window.fixture.tracks.every(track=>track.readyState==='ended'));
        // The side toolbar has an extra button. A blocked camera keeps a
        // multi-line correction visible instead of starting a countdown.
        await page.evaluate(()=>{ window.fixture.cover='#888'; });
        await click('#card-side [data-action=camera]');
        await page.waitForFunction(()=>document.querySelector('#shoot')?.disabled===false);
        await check('side',[...header,'#outline','#turn','#flip','#live','#timer','#shoot','#audio','#file-instead']);
        await page.locator('#timer').selectOption('auto');
        await click('#shoot');
        await page.locator('#camera-feedback strong').waitFor();
        await check('steady',[...header,'#camera-feedback','#shoot','#audio']);
        assert.equal(await page.locator('#countdown').isVisible(),false);
        await click('#shoot');
        await page.locator('#timer').selectOption('0');
        await click('#shoot');
        await page.locator('#accept').waitFor();
        assert.match(await page.locator('#camera-feedback').textContent(),/看不清輪廓|No clear outline/);
        await check('review',[...header,'#camera-feedback','#retake','#accept','#file-instead']);
        await close();
        await page.evaluate(()=>{ window.fixture.cover=null; });
        assert.ok(await page.evaluate(()=>window.fixture.tracks.every(track=>track.readyState==='ended')));
        await page.locator('#file-front').setInputFiles({
            name:'fixture.png',mimeType:'image/png',
            buffer:await readFile(new URL('../examples/bodym/front.png',import.meta.url)),
        });
        await click('#card-front [data-action=compare]');
        await check('pose',[...header,'#pose-edit','#pose-retake']);
        await click('#pose-edit');
        await check('editor',[...header,'#done-mask','#original-mask','#zoom']);
        await close();
    }
    assert.deepEqual(errors,[]);
    console.log('Safe areas passed 9 layouts in both languages, including side controls, live guidance and review.');
} finally {
    await browser.close();
}
