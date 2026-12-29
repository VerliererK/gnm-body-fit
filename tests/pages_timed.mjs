// Test the explicit two-shot timer with fresh frames and real time.
// A failed pose model must never be a reason to start this mode automatically.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { cameraStream, chromiumArgs, monitorTones } from './pages_support.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const base=process.argv[2] || 'http://127.0.0.1:8766/';
assert.ok(['localhost','127.0.0.1','verliererk.github.io'].includes(new URL(base).hostname));
const browser=await chromium.launch(chromiumArgs());
try {
    const page=await browser.newPage({isMobile:true,hasTouch:true,serviceWorkers:'block',viewport:{width:390,height:844}});
    page.setDefaultTimeout(19000);
    await page.addInitScript(cameraStream);
    await page.addInitScript(monitorTones);
    const errors=[];
    let accepted=false;
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',req=>{
        const url=new URL(req.url());
        if (req.method()!=='GET' || url.pathname.includes('/pose-') && url.pathname.endsWith('.onnx') ||
                !accepted && /\.(onnx|wasm|bin)$/.test(url.pathname)) errors.push(req.url());
    });
    const el=id=>page.locator('#'+id);
    const click=id=>el(id).click();
    const visible=id=>el(id).isVisible();
    const ready=()=>page.waitForFunction(()=>document.getElementById('shoot')?.disabled===false);
    const tracked=()=>page.evaluate(()=>window.fixture.tracks.map(track=>track.readyState));
    const snap=async name=>{
        if (process.env.PAGES_SCREENSHOTS)
            await page.screenshot({path:process.env.PAGES_SCREENSHOTS+'/timed-'+name+'.png'});
    };
    const change=next=>page.evaluate(next=>{ Object.assign(window.fixture,next); },next);
    const turn=()=>page.waitForFunction(()=>document.getElementById('modal-title')?.textContent.startsWith('2 / 2'));
    await page.goto(base+'?lang=zh-TW');
    await change({sample:'bodym'});
    await el('height').fill('174');
    await click('pair-camera');
    assert.equal(await el('pair-steady').getAttribute('aria-pressed'),'true');
    await snap('default');
    await click('pair-timed');
    assert.equal(await visible('pair-crop'),false);
    assert.match(await el('pair-how').textContent(),/10 秒.*8 秒.*不檢查/);
    await snap('setup');
    await click('pair-practice');
    await click('practice-back');
    assert.equal(await el('pair-timed').getAttribute('aria-pressed'),'true');
    await click('pair-steady');
    assert.equal(await el('pair-crop').isChecked(),true);
    await click('pair-timed');
    assert.deepEqual(await tracked(),[]);
    await click('pair-start');
    await ready();
    assert.equal(await visible('live'),false);
    assert.equal(await visible('countdown'),false);
    assert.match(await el('shoot').innerText(),/開始定時/);
    await snap('ready');
    await click('shoot');
    assert.equal(await el('countdown').textContent(),'10');
    await click('shoot');
    assert.equal(await visible('countdown'),false);
    assert.deepEqual(await tracked(),['live']);

    // A frozen stream cancels the sequence. Retry requires a fresh click.
    await click('shoot');
    await change({frozen:true});
    await el('reconnect').waitFor();
    assert.match(await el('camera-error').textContent(),/定時拍已停止/);
    assert.deepEqual(await tracked(),['ended']);
    await change({frozen:false});
    await click('reconnect');
    await ready();
    assert.equal(await visible('countdown'),false);
    await page.evaluate(()=>{window.tones=[];});
    const start=Date.now();
    await click('shoot');
    await snap('front');
    await turn();
    const turned=Date.now();
    assert.ok(turned-start>=9900);
    assert.match(await el('camera-feedback').textContent(),/原地轉 90°/);
    assert.equal(await el('countdown').textContent(),'8');
    assert.deepEqual(await tracked(),['ended','live']);
    await change({view:'side',cover:'#fff'});
    await page.waitForFunction(()=>document.getElementById('countdown')?.textContent==='5');
    assert.match(await el('camera-feedback').textContent(),/保持側身/);
    await snap('side');
    await el('pair-confirm').waitFor();
    assert.ok(Date.now()-turned>=7700);
    assert.deepEqual(await tracked(),['ended','ended']);
    assert.deepEqual(await page.evaluate(()=>window.tones.map(t=>t[2])),[140,140,140,140,140,140,140,140,140,540]);
    for (const view of ['front','side']) {
        const size=await el('shot-'+view).locator('canvas').evaluate(c=>[c.width,c.height]);
        assert.deepEqual(size,[720,1080]);
    }
    assert.match(await el('pair-reason').textContent(),/建議重拍側面.*太亮/);
    assert.equal(await page.locator('[data-repeat].suggested').getAttribute('data-repeat'),'side');
    await snap('bright');
    await click('shot-side');
    await click('shot-repeat');
    await ready();
    assert.equal(await el('timer').inputValue(),'10');
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.pair-shot canvas').count(),2);
    assert.match(await el('pair-reason').textContent(),/建議重拍側面.*太亮/);
    await change({cover:null});
    await page.locator('[data-repeat=side]').click();
    await ready();
    await el('timer').selectOption('0');
    await click('shoot');
    await el('accept').waitFor();
    assert.doesNotMatch(await el('camera-feedback').textContent(),/太亮/);
    await click('accept');
    await el('pair-confirm').waitFor();
    assert.equal(await visible('pair-reason'),false);
    assert.equal(await page.locator('[data-repeat].suggested').count(),0);
    assert.deepEqual(errors,[]);
    accepted=true;
    await click('pair-confirm');
    await page.waitForFunction(()=>document.getElementById('build').disabled===false);
    await click('build');
    await el('results').waitFor();
    assert.equal(await page.locator('#primary strong').count(),3);
    console.log('Timed pair passed real 10 + 8 seconds, tones, no pose download, retry, inspection, retake and fitting.');

    await click('clear');
    await click('confirm-clear');
    await click('language');
    await page.setViewportSize({width:568,height:320});
    await change({view:'front',cover:'#000'});
    await click('pair-camera');
    assert.equal(await el('pair-steady').getAttribute('aria-pressed'),'true');
    await click('pair-timed');
    await snap('landscape');
    await click('pair-audio');
    await click('pair-start');
    await ready();
    assert.match(await el('live-note').textContent(),/No pose checks/);
    await snap('landscape-preview');
    await click('shoot');
    await page.locator('video').evaluate(el=>el.dispatchEvent(new Event('resize')));
    await el('reconnect').waitFor();
    assert.match(await el('camera-error').textContent(),/timer stopped/);
    assert.ok((await tracked()).every(state=>state==='ended'));
    await click('reconnect');
    await ready();
    assert.equal(await visible('countdown'),false);
    await page.evaluate(()=>{window.tones=[];});
    await click('shoot');
    await snap('landscape-front');
    await turn();
    await snap('landscape-side');
    await page.evaluate(()=>{
        Object.defineProperty(document,'hidden',{configurable:true,value:true});
        document.dispatchEvent(new Event('visibilitychange'));
        delete document.hidden;
    });
    await el('pair-confirm').waitFor();
    assert.equal(await page.locator('.pair-shot canvas').count(),1);
    assert.match(await el('pair-reason').textContent(),/Camera stopped.*Retake front.*too dark/);
    assert.doesNotMatch(await el('pair-reason').textContent(),/Retry camera/);
    assert.match(await page.locator('.pair-content > p').first().textContent(),/Take photo/);
    assert.ok(await page.locator('.review-pair').evaluate(pair=>{
        const area = pair.closest('.pair-scroll').getBoundingClientRect();
        return [...pair.querySelectorAll('button')].every(button=>{
            const {top,bottom} = button.getBoundingClientRect();
            return top>=area.top && bottom<=area.bottom;
        });
    }));
    await snap('dark-interrupt');
    assert.equal(await el('shot-front').locator('canvas').count(),1);
    assert.equal(await page.locator('#cards canvas:visible').count(),0);
    assert.deepEqual(await page.evaluate(()=>window.tones),[]);
    assert.ok((await tracked()).every(state=>state==='ended'));
    await page.keyboard.press('Escape');
    assert.equal(await visible('modal'),false);
    assert.deepEqual(errors,[]);
    console.log('Timed pair passed English landscape, mute, interruption, partial recovery and discard.');
} finally {
    await browser.close();
}
